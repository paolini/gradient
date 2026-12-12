"""Esperimento: abbinamento dei fogli anonimi scansionati agli studenti della tabella.

Da ogni foglio si ritagliano cognome, nome e matricola scritti a mano (sheet_fields.py) e si
interrogano con TrOCR in due modi:

- lettura libera (beam search; per la matricola soltanto cifre), da mostrare in revisione;
- elenco chiuso: per i valori della tabella più vicini alla lettura libera (--shortlist, per
  distanza di edit; 0 per tutti) si calcola la log-verosimiglianza che il modello assegna a
  quella stringa data l'immagine. I valori esclusi valgono come «altro». Un candidato «altro», con la verosimiglianza della
  lettura libera meno OTHER_PENALTY, rappresenta un valore che non è nella tabella (matricola
  sbagliata o mancante nella tabella). Si normalizza in una probabilità per campo.

Il punteggio di uno studente è la somma, sui campi, del logaritmo della probabilità del suo
valore, ma non meno di «altro» meno --mismatch: un valore assente dalla tabella, scritto male o
fuori dalla shortlist costa una penalità fissa, senza premiare chi non corrisponde a nulla. Il
foglio si abbina al migliore se supera il secondo di almeno --margin e nessun altro foglio ha
lo stesso migliore, altrimenti va in revisione.

    uv run python read_sheets.py scan.pdf students.json out/ [--truth truth.json]

students.json è la risposta GraphQL di studentRows (matricola, lastName, firstName); truth.json,
facoltativo, associa all'indice di pagina l'indice dello studente giusto, per la valutazione.
Nessun dato degli studenti va nel repository: input e risultati stanno fuori.
"""
import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from transformers import TrOCRProcessor, VisionEncoderDecoderModel

from sheet_fields import pages, sheet_fields

OTHER_PENALTY = 4.0
FIELDS = ("last_name", "first_name", "matricola")

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("pdf")
parser.add_argument("students", type=Path)
parser.add_argument("out", type=Path)
parser.add_argument("--truth", type=Path)
parser.add_argument("--model", default="microsoft/trocr-base-handwritten")
parser.add_argument("--margin", type=float, default=5.0, help="scarto minimo in log-verosimiglianza dal secondo")
parser.add_argument("--fields", default=",".join(FIELDS), help="campi usati nell'abbinamento")
parser.add_argument("--with-other", dest="within_list", action="store_false",
                    help="normalizza includendo «altro» (prima versione, peggiore); per default sui soli valori valutati")
parser.add_argument("--mismatch", type=float, default=8.0, help="penalità di un campo che non corrisponde")
parser.add_argument("--shortlist", type=int, default=20, help="candidati valutati per campo; 0 per tutti")
parser.add_argument("--pages", help="pagine da rileggere (da 1, separate da virgole), aggiornando la cache")
parser.add_argument("--threads", type=int, default=4)
args = parser.parse_args()
torch.set_num_threads(args.threads)
args.out.mkdir(parents=True, exist_ok=True)
used_fields = args.fields.split(",")

students = json.loads(args.students.read_text())["data"]["studentRows"]
processor = TrOCRProcessor.from_pretrained(args.model)
model = VisionEncoderDecoderModel.from_pretrained(args.model).eval()
tokenizer = processor.tokenizer
start_id, eos_id = model.generation_config.decoder_start_token_id, tokenizer.eos_token_id
digit_tokens = [t for t in range(len(tokenizer)) if tokenizer.decode([t]).strip().isdigit()] + [eos_id]


ACCENTS = str.maketrans("ÀÈÉÌÒÙàèéìòù", "AEEIOUaeeiou")


def variants(text: str) -> list[str]:
    """Il modello distingue maiuscole e minuscole: si prova la stringa tutta maiuscola e con le
    iniziali maiuscole, e vale la migliore. Le vocali accentate si scrivono spesso con
    l'apostrofo (NICOLO') o senza accento: si provano anche queste forme."""
    forms = {text}
    if text != text.translate(ACCENTS):
        forms |= {text.translate(ACCENTS),
                  "".join(c.translate(ACCENTS) + "'" if c.translate(ACCENTS) != c else c for c in text)}
    return sorted({case for form in forms for case in (form.upper(), form.title())})


def normalize(field: str, text: str) -> str:
    keep = str.isdigit if field == "matricola" else str.isalpha
    return "".join(char for char in text.upper() if keep(char))


def distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def candidates(field: str) -> list[str]:
    key = {"last_name": "lastName", "first_name": "firstName", "matricola": "matricola"}[field]
    return sorted({s[key] for s in students if s[key]})


def log_likelihoods(encoded: torch.Tensor, texts: list[str], batch: int = 128) -> np.ndarray:
    """Log-verosimiglianza di ogni testo (token più fine) data l'immagine già codificata."""
    sequences = [tokenizer(text, add_special_tokens=False).input_ids + [eos_id] for text in texts]
    result = np.empty(len(texts))
    for first in range(0, len(sequences), batch):
        chunk = sequences[first:first + batch]
        length = max(map(len, chunk))
        targets = torch.full((len(chunk), length), -1, dtype=torch.long)
        inputs = torch.full((len(chunk), length), tokenizer.pad_token_id, dtype=torch.long)
        for row, ids in enumerate(chunk):
            targets[row, :len(ids)] = torch.tensor(ids)
            inputs[row, :len(ids)] = torch.tensor([start_id] + ids[:-1])
        with torch.no_grad():
            logits = model.decoder(input_ids=inputs, attention_mask=(targets >= 0).long(),
                                   encoder_hidden_states=encoded.expand(len(chunk), -1, -1)).logits
        logp = torch.log_softmax(logits, dim=-1).gather(2, targets.clamp(min=0).unsqueeze(-1)).squeeze(-1)
        result[first:first + len(chunk)] = (logp * (targets >= 0)).sum(1).numpy()
    return result


def read_field(field: str, ink: np.ndarray) -> dict:
    image = Image.fromarray(((1 - ink) * 255).astype(np.uint8)).convert("RGB")
    pixels = processor(images=image, return_tensors="pt").pixel_values
    options = {"prefix_allowed_tokens_fn": lambda batch, ids: digit_tokens} if field == "matricola" else {}
    with torch.no_grad():
        encoded = model.encoder(pixel_values=pixels).last_hidden_state
        output = model.generate(pixels, max_new_tokens=24, num_beams=4, **options)
    text = processor.batch_decode(output, skip_special_tokens=True)[0].strip()
    free = float(log_likelihoods(encoded, [text])[0])
    values = candidates(field)
    if args.shortlist:
        read = normalize(field, text).translate(ACCENTS)
        values = sorted(values, key=lambda value: distance(read, normalize(field, value).translate(ACCENTS)))[:args.shortlist]
    expanded = [(value, variant) for value in values for variant in (variants(value) if field != "matricola" else [value])]
    scores = log_likelihoods(encoded, [variant for _, variant in expanded])
    best: dict[str, float] = {}
    for (value, _), score in zip(expanded, scores):
        best[value] = max(best.get(value, -math.inf), float(score))
    # Probabilità normalizzata sui valori della tabella più «altro».
    other = free - OTHER_PENALTY
    top = max(max(best.values()), other)
    total = math.exp(other - top) + sum(math.exp(s - top) for s in best.values())
    logp = {value: s - top - math.log(total) for value, s in best.items()}
    return {"text": text, "other": other - top - math.log(total), "logp": logp}


def student_score(reading: dict, student: dict) -> float:
    keys = {"last_name": "lastName", "first_name": "firstName", "matricola": "matricola"}
    total = 0.0
    for field in used_fields:
        value = student[keys[field]]
        field_reading = reading[field]
        logp = field_reading["logp"]
        if args.within_list:
            top = max(logp.values())
            norm = top + math.log(sum(math.exp(v - top) for v in logp.values()))
            logp = {key: v - norm for key, v in logp.items()}
            floor = -args.mismatch
        else:
            floor = field_reading["other"] - args.mismatch
        total += max(logp.get(value, floor), floor) if value else floor
    return total


cache = args.out / "readings.json"
readings: list[dict] = json.loads(cache.read_text()) if cache.exists() else []
if readings and args.pages:
    wanted = {int(page) - 1 for page in args.pages.split(",")}
    for index, ink in enumerate(pages(args.pdf)):
        if index in wanted:
            crops = sheet_fields(ink)
            readings[index] = {field: read_field(field, crops[field]) for field in FIELDS}
    cache.write_text(json.dumps(readings))
if not readings:
    started = time.time()
    for index, ink in enumerate(pages(args.pdf)):
        crops = sheet_fields(ink)
        readings.append({field: read_field(field, crops[field]) for field in FIELDS})
        print(f"pagina {index + 1} ({time.time() - started:.0f} s): " + " | ".join(readings[-1][f]["text"] for f in FIELDS), flush=True)
    print(f"{(time.time() - started) / len(readings):.1f} s per foglio")
    cache.write_text(json.dumps(readings))

ranked = []
for reading in readings:
    scores = np.array([student_score(reading, s) for s in students])
    order = np.argsort(-scores)
    ranked.append((int(order[0]), float(scores[order[0]] - scores[order[1]])))
best_counts: dict[int, int] = {}
for best, _ in ranked:
    best_counts[best] = best_counts.get(best, 0) + 1

truth = {int(k): v for k, v in json.loads(args.truth.read_text()).items()} if args.truth else {}
accepted = wrong = review = top1 = 0
lines = []
for page, (best, margin) in enumerate(ranked):
    ok = margin >= args.margin and best_counts[best] == 1
    # Con verità null lo studente non è nella tabella: è giusto soltanto mandarlo in revisione.
    absent = page in truth and truth[page] is None
    correct = not ok if absent else truth.get(page) == best
    top1 += truth.get(page) == best
    if ok:
        accepted += 1
        wrong += not correct
    else:
        review += 1
    flag = "abbinato" if ok else "revisione"
    check = "" if not truth else (" giusto" if correct else " SBAGLIATO") + (" (assente dalla tabella)" if absent else "")
    lines.append(f"{page + 1:3d} {flag:9s} scarto {margin:6.1f}{check}")
(args.out / "matches.txt").write_text("\n".join(lines) + "\n")
print(f"campi {used_fields}, scarto minimo {args.margin}")
print(f"fogli {len(ranked)}: abbinati {accepted} (sbagliati {wrong}), in revisione {review}")
if truth:
    present = sum(1 for value in truth.values() if value is not None)
    print(f"migliore candidato giusto: {top1}/{present} studenti presenti nella tabella")
    for field in FIELDS:
        exact = sum(1 for page, r in enumerate(readings)
                    if truth[page] is not None and (s := students[truth[page]])[{"last_name": "lastName", "first_name": "firstName", "matricola": "matricola"}[field]]
                    and normalize(field, r[field]["text"]) == normalize(field, s[{"last_name": "lastName", "first_name": "firstName", "matricola": "matricola"}[field]]))
        print(f"  lettura libera esatta, {field}: {exact}/{present}")
