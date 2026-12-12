"""Servizio facoltativo di Gradient: lettura di campi scritti a mano con TrOCR.

Non accede al database e non conosce studenti o compiti: riceve le immagini dei campi già
ritagliate dal backend (PNG, nero su bianco) con l'elenco dei valori possibili e restituisce, per
ogni campo, la lettura libera e la log-probabilità dei valori più vicini a questa (shortlist),
normalizzata sui soli valori valutati. L'abbinamento allo studente avviene nel backend
(gradient/handwriting.py). Metodo e risultati: experiments/ocr/README.md.

Il modello si carica dalla cache locale di Hugging Face (scaricato nella build dell'immagine,
nessun download a runtime) alla prima richiesta e si libera dopo OCR_IDLE_SECONDS senza richieste
(10 minuti): il servizio si usa poche volte e sul server la memoria è condivisa. Le richieste si
elaborano una alla volta."""
import base64
import ctypes
import gc
import hmac
import io
import logging
import math
import os
import threading
import time
from contextlib import asynccontextmanager

import torch
from fastapi import Depends, FastAPI, HTTPException, Request
from PIL import Image
from pydantic import BaseModel, Field

MODEL = os.environ.get("OCR_MODEL", "microsoft/trocr-base-handwritten")
TOKEN = os.environ.get("OCR_TOKEN", "")
THREADS = int(os.environ.get("OCR_THREADS", "4"))
IDLE_SECONDS = float(os.environ.get("OCR_IDLE_SECONDS", "600"))
SHORTLIST = 20
MAX_CANDIDATES = 5000
MAX_IMAGE_BYTES = 2 * 1024 * 1024
ACCENTS = str.maketrans("ÀÈÉÌÒÙàèéìòù", "AEEIOUaeeiou")

logger = logging.getLogger("gradient.ocr")
state: dict = {}
lock = threading.Lock()
last_used = time.monotonic()


def load():
    """Carica il modello se non è in memoria; da chiamare con il lock."""
    if state:
        return
    from transformers import TrOCRProcessor, VisionEncoderDecoderModel

    started = time.monotonic()
    processor = TrOCRProcessor.from_pretrained(MODEL)
    model = VisionEncoderDecoderModel.from_pretrained(MODEL).eval()
    tokenizer = processor.tokenizer
    state.update(
        processor=processor, model=model, tokenizer=tokenizer,
        start=model.generation_config.decoder_start_token_id, eos=tokenizer.eos_token_id,
        digits=[t for t in range(len(tokenizer)) if tokenizer.decode([t]).strip().isdigit()] + [tokenizer.eos_token_id],
    )
    logger.info("Modello caricato in %.1f s", time.monotonic() - started)


def unload():
    """Libera il modello e restituisce la memoria al sistema; da chiamare con il lock."""
    if not state:
        return
    state.clear()
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass
    logger.info("Modello liberato dopo %d s senza richieste", IDLE_SECONDS)


def release_when_idle():
    while True:
        time.sleep(min(30.0, IDLE_SECONDS))
        if state and time.monotonic() - last_used > IDLE_SECONDS and lock.acquire(blocking=False):
            try:
                if time.monotonic() - last_used > IDLE_SECONDS:
                    unload()
            finally:
                lock.release()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO)
    torch.set_num_threads(THREADS)
    threading.Thread(target=release_when_idle, daemon=True, name="release-when-idle").start()
    yield
    with lock:
        unload()


app = FastAPI(title="Gradient OCR", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def authorize(request: Request):
    """Con OCR_TOKEN impostato si richiede lo stesso valore come token Bearer."""
    if not TOKEN:
        return
    header = request.headers.get("authorization", "")
    if not hmac.compare_digest(header.encode(), f"Bearer {TOKEN}".encode()):
        raise HTTPException(401, "Token non valido.")


class FieldRequest(BaseModel):
    name: str = Field(max_length=32)
    image: str = Field(description="PNG in base64, inchiostro nero su fondo bianco.")
    digits: bool = Field(default=False, description="Soltanto cifre (matricola).")
    candidates: list[str] = Field(default_factory=list, max_length=MAX_CANDIDATES)


class ReadRequest(BaseModel):
    fields: list[FieldRequest] = Field(max_length=8)
    shortlist: int = Field(default=SHORTLIST, ge=1, le=200)


class FieldResult(BaseModel):
    name: str
    text: str
    scores: dict[str, float] = Field(description="Log-probabilità dei valori valutati, normalizzata su di essi.")


class ReadResponse(BaseModel):
    fields: list[FieldResult]


def normalize(text: str, digits: bool) -> str:
    keep = str.isdigit if digits else str.isalpha
    return "".join(char for char in text.upper().translate(ACCENTS) if keep(char))


def distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def variants(text: str, digits: bool) -> list[str]:
    """Forme della stessa stringa da valutare (vale la migliore): tutta maiuscola e con le
    iniziali maiuscole; le vocali accentate anche senza accento e con l'apostrofo (NICOLO')."""
    if digits:
        return [text]
    forms = {text}
    plain = text.translate(ACCENTS)
    if plain != text:
        forms |= {plain, "".join(c.translate(ACCENTS) + "'" if c.translate(ACCENTS) != c else c for c in text)}
    return sorted({case for form in forms for case in (form.upper(), form.title())})


def log_likelihoods(encoded: torch.Tensor, texts: list[str], batch: int = 64) -> list[float]:
    """Log-verosimiglianza di ogni testo (token più fine) data l'immagine già codificata.

    Le proiezioni dell'immagine nell'attenzione incrociata sono le stesse per tutti i testi: si
    calcolano una volta, con il token iniziale, e la cache si estende al lotto come vista, senza
    copiarla (ripetendola si copierebbero gigabyte a ogni lotto, quattro volte più lento)."""
    tokenizer, model = state["tokenizer"], state["model"]
    sequences = [tokenizer(text, add_special_tokens=False).input_ids + [state["eos"]] for text in texts]
    result: list[float] = []
    for first in range(0, len(sequences), batch):
        chunk = sequences[first:first + batch]
        size, length = len(chunk), max(map(len, chunk))
        targets = torch.full((size, length), -1, dtype=torch.long)
        inputs = torch.full((size, length), tokenizer.pad_token_id, dtype=torch.long)
        for row, ids in enumerate(chunk):
            targets[row, :len(ids)] = torch.tensor(ids)
            inputs[row, :len(ids)] = torch.tensor([state["start"]] + ids[:-1])
        head = model.decoder(input_ids=inputs[:1, :1], encoder_hidden_states=encoded, use_cache=True)
        cache = head.past_key_values
        for layer in cache.cross_attention_cache.layers:
            layer.keys, layer.values = layer.keys.expand(size, -1, -1, -1), layer.values.expand(size, -1, -1, -1)
        for layer in cache.self_attention_cache.layers:
            layer.keys = layer.keys.expand(size, -1, -1, -1).contiguous()
            layer.values = layer.values.expand(size, -1, -1, -1).contiguous()
        logits = head.logits.expand(size, -1, -1)
        if length > 1:
            rest = model.decoder(input_ids=inputs[:, 1:], attention_mask=(targets >= 0).long(),
                                 encoder_hidden_states=encoded.expand(size, -1, -1), past_key_values=cache, use_cache=True).logits
            logits = torch.cat([logits, rest], dim=1)
        logp = torch.log_softmax(logits, dim=-1).gather(2, targets.clamp(min=0).unsqueeze(-1)).squeeze(-1)
        result.extend((logp * (targets >= 0)).sum(1).tolist())
    return result


def read_field(field: FieldRequest, shortlist: int) -> FieldResult:
    processor, model = state["processor"], state["model"]
    try:
        data = base64.b64decode(field.image, validate=True)
        if len(data) > MAX_IMAGE_BYTES:
            raise ValueError
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        raise HTTPException(422, f"Immagine del campo {field.name} non valida.")
    pixels = processor(images=image, return_tensors="pt").pixel_values
    options = {"prefix_allowed_tokens_fn": lambda batch, ids: state["digits"]} if field.digits else {}
    with torch.no_grad():
        encoded = model.encoder(pixel_values=pixels).last_hidden_state
        output = model.generate(pixels, max_new_tokens=24, num_beams=4, **options)
        text = processor.batch_decode(output, skip_special_tokens=True)[0].strip()
        read = normalize(text, field.digits)
        values = sorted({value for value in field.candidates if value},
                        key=lambda value: (distance(read, normalize(value, field.digits)), value))[:shortlist]
        expanded = [(value, form) for value in values for form in variants(value, field.digits)]
        scores = log_likelihoods(encoded, [form for _, form in expanded]) if expanded else []
    best: dict[str, float] = {}
    for (value, _), score in zip(expanded, scores):
        best[value] = max(best.get(value, -math.inf), score)
    if best:
        top = max(best.values())
        total = top + math.log(sum(math.exp(score - top) for score in best.values()))
        best = {value: round(score - total, 3) for value, score in best.items()}
    return FieldResult(name=field.name, text=text, scores=best)


@app.get("/healthz")
def healthz():
    # Il servizio è pronto anche senza modello in memoria: si carica alla prima richiesta.
    return {"status": "ok", "model": MODEL, "loaded": bool(state)}


@app.post("/read", dependencies=[Depends(authorize)])
def read(request: ReadRequest) -> ReadResponse:
    # Funzione sincrona: FastAPI la esegue in un thread; il lock serializza l'uso del modello.
    global last_used
    with lock:
        load()
        try:
            return ReadResponse(fields=[read_field(field, request.shortlist) for field in request.fields])
        finally:
            last_used = time.monotonic()
