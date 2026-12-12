"""Cognome, nome e matricola scritti a mano sui fogli dei codici anonimi.

Il backend ritaglia i tre campi dall'intestazione del foglio già registrato (omr.Page) e li manda
al servizio facoltativo di riconoscimento (ocr/app.py, configurato con OCR_URL), che per ogni campo
restituisce la lettura libera e la log-probabilità dei valori della tabella più vicini. Qui si
abbinano i fogli agli studenti della tabella collegata al compito; metodo e risultati su fogli
reali in experiments/ocr/README.md.

Il punteggio di uno studente è la somma, sui tre campi, della log-probabilità del suo valore, mai
meno di -MISMATCH: un valore assente dalla tabella, scritto male o fuori dalla shortlist costa una
penalità fissa. Il foglio si abbina automaticamente al migliore se supera il secondo di almeno
MARGIN e nessun altro foglio della scansione indica lo stesso studente con un punteggio vicino
(entro MARGIN); altrimenti va in revisione."""
import io
from dataclasses import dataclass

import numpy as np

from gradient.omr import Page

# Posizioni dei campi nel modello A4 (exam_template.typ, funzione field), in mm dall'angolo in alto
# a sinistra: (x0, x1) di ciascun campo e fascia verticale comune, dall'etichetta alla linea.
FIELDS_MM = {"last_name": (13.0, 77.0), "first_name": (79.5, 143.0), "matricola": (145.5, 177.0)}
BAND_MM = (25.0, 35.0)
LINE_MM = (32.0, 34.8)
PX_PER_MM = 12
# Risoluzione delle pagine da cui si ritagliano i campi (la lettura ottica usa omr.DPI).
FIELDS_DPI = 300
HEADER_PX_PER_MM = 6

MISMATCH = 8.0
MARGIN = 5.0


def _resample(page: Page, x0: float, x1: float, y0: float, y1: float, px_per_mm: float) -> np.ndarray:
    xs, ys = np.arange(x0, x1, 1 / px_per_mm), np.arange(y0, y1, 1 / px_per_mm)
    grid_x, grid_y = np.meshgrid(xs, ys)
    u, v, w = page.transform @ np.stack([grid_x.ravel(), grid_y.ravel(), np.ones(grid_x.size)])
    cols = np.clip((u / w).round().astype(int), 0, page.ink.shape[1] - 1)
    rows = np.clip((v / w).round().astype(int), 0, page.ink.shape[0] - 1)
    return page.ink[rows, cols].reshape(grid_x.shape)


def _clean(field: np.ndarray) -> np.ndarray:
    """Toglie linea stampata ed etichetta, poi ritaglia attorno all'inchiostro."""
    field = field.copy()
    dark = field > 0.2
    # Linea: cercata soltanto vicino alla posizione stampata, dove le righe sono nere per buona
    # parte della larghezza; restano le colonne in cui l'inchiostro la attraversa.
    top, bottom = (round((mm - BAND_MM[0]) * PX_PER_MM) for mm in LINE_MM)
    rows = top + np.flatnonzero(dark[top:bottom].mean(axis=1) > 0.35)
    if rows.size:
        first, last = max(0, rows[0] - 2), min(field.shape[0], rows[-1] + 3)
        above = dark[max(0, first - 3):first].any(axis=0)
        below = dark[last:last + 3].any(axis=0)
        field[first:last, ~(above & below)] = 0
    # Etichetta stampata in alto a sinistra.
    field[: round(2.6 * PX_PER_MM), : round(14 * PX_PER_MM)] = 0
    field[field < 0.25] = 0
    ink_rows = np.flatnonzero((field > 0.4).sum(axis=1) >= 3)
    ink_cols = np.flatnonzero((field > 0.4).sum(axis=0) >= 2)
    if ink_rows.size == 0 or ink_cols.size == 0:
        return np.zeros((PX_PER_MM, PX_PER_MM), dtype=field.dtype)
    return np.pad(field[ink_rows[0]:ink_rows[-1] + 1, ink_cols[0]:ink_cols[-1] + 1], PX_PER_MM)


def _encode(ink: np.ndarray, kind: str) -> bytes:
    from PIL import Image

    image = Image.fromarray(np.clip((1.0 - ink) * 255, 0, 255).astype(np.uint8))
    buffer = io.BytesIO()
    if kind == "PNG":
        image.save(buffer, "PNG", optimize=True)
    else:
        image.save(buffer, "JPEG", quality=80, optimize=True)
    return buffer.getvalue()


def header_fields(page: Page) -> tuple[dict[str, bytes], bytes]:
    """PNG dei tre campi puliti, da riconoscere, e JPEG dell'intestazione per la revisione."""
    fields = {name: _encode(_clean(_resample(page, x0, x1, *BAND_MM, PX_PER_MM)), "PNG")
              for name, (x0, x1) in FIELDS_MM.items()}
    header = _resample(page, FIELDS_MM["last_name"][0], FIELDS_MM["matricola"][1], *BAND_MM, HEADER_PX_PER_MM)
    return fields, _encode(header, "JPEG")


@dataclass(frozen=True)
class Candidate:
    row_id: str
    matricola: str | None
    last_name: str
    first_name: str


FIELD_KEYS = {"last_name": "last_name", "first_name": "first_name", "matricola": "matricola"}


def score(reading: dict, candidate: Candidate) -> float:
    """reading: per campo, {"text": lettura libera, "scores": {valore: log-probabilità}}."""
    total = 0.0
    for field, attribute in FIELD_KEYS.items():
        value = getattr(candidate, attribute)
        scores = (reading.get(field) or {}).get("scores") or {}
        total += max(scores.get(value, -MISMATCH), -MISMATCH) if value else -MISMATCH
    return total


@dataclass(frozen=True)
class Match:
    row_id: str | None
    margin: float | None
    automatic: bool


def match_sheets(readings: dict[str, dict], candidates: list[Candidate], taken: set[str] = frozenset()) -> dict[str, Match]:
    """Abbina i fogli (identificativo → letture) agli studenti. Le righe in taken sono già
    assegnate a mano ad altri fogli: non si propongono. Con un solo candidato lo scarto è quello
    dalla penalità piena (nessun campo corrisponde)."""
    available = [candidate for candidate in candidates if candidate.row_id not in taken]
    results: dict[str, Match] = {}
    bests: dict[str, float] = {}
    for sheet_id, reading in readings.items():
        if not available:
            results[sheet_id] = Match(None, None, False)
            continue
        ranked = sorted(((score(reading, candidate), candidate.row_id) for candidate in available), reverse=True)
        best, row_id = ranked[0]
        second = ranked[1][0] if len(ranked) > 1 else -MISMATCH * len(FIELD_KEYS)
        results[sheet_id] = Match(row_id, round(best - second, 2), best - second >= MARGIN)
        bests[sheet_id] = best
    # Più fogli con lo stesso studente: resta automatico soltanto quello che supera tutti gli altri
    # di almeno MARGIN (per esempio il foglio dello studente contro quello di uno studente assente
    # dalla tabella, che gli somiglia soltanto in parte); gli altri vanno in revisione.
    claims: dict[str, list[str]] = {}
    for sheet_id, match in results.items():
        if match.row_id:
            claims.setdefault(match.row_id, []).append(sheet_id)
    for sheets in claims.values():
        if len(sheets) < 2:
            continue
        ordered = sorted(sheets, key=lambda sheet_id: bests[sheet_id], reverse=True)
        keeps = bests[ordered[0]] - bests[ordered[1]] >= MARGIN
        for position, sheet_id in enumerate(ordered):
            match = results[sheet_id]
            results[sheet_id] = Match(match.row_id, match.margin, match.automatic and keeps and position == 0)
    return results
