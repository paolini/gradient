"""Ritagli di cognome, nome e matricola scritti a mano dall'intestazione dei fogli di Gradient.

La pagina si registra con i segni agli angoli, come la lettura ottica (gradient/omr.py), e si
ricampiona in millimetri: i campi sono nelle stesse posizioni del modello A4 (exam_template.typ).
Le pagine capovolte si riconoscono dall'inchiostro del titolo e si ruotano."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from gradient import omr  # noqa: E402

DPI = 300
PX_PER_MM = 12
# (x0, x1) in mm dei tre campi e fascia verticale comune, dalla riga delle etichette alla linea.
FIELDS = {"last_name": (13.0, 77.0), "first_name": (79.5, 143.0), "matricola": (145.5, 177.0)}
BAND_MM = (25.0, 35.0)
LINE_MM = (32.0, 34.8)
TITLE_MM = (13.0, 13.0, 100.0, 19.0)


def resample(ink: np.ndarray, transform: np.ndarray, x0: float, x1: float, y0: float, y1: float) -> np.ndarray:
    xs, ys = np.arange(x0, x1, 1 / PX_PER_MM), np.arange(y0, y1, 1 / PX_PER_MM)
    grid_x, grid_y = np.meshgrid(xs, ys)
    u, v, w = transform @ np.stack([grid_x.ravel(), grid_y.ravel(), np.ones(grid_x.size)])
    cols = np.clip((u / w).round().astype(int), 0, ink.shape[1] - 1)
    rows = np.clip((v / w).round().astype(int), 0, ink.shape[0] - 1)
    return ink[rows, cols].reshape(grid_x.shape)


def clean(field: np.ndarray) -> np.ndarray:
    """Toglie la linea stampata e l'etichetta; restituisce inchiostro 0..1 (1 nero)."""
    field = field.copy()
    dark = field > 0.2
    # Linea: cercata soltanto vicino alla posizione stampata (LINE_MM), dove le righe sono nere per
    # buona parte della larghezza; si azzera con due pixel attorno. Altrove una scrittura corsiva
    # fitta potrebbe sembrare una linea.
    # Si conservano le colonne in cui l'inchiostro attraversa la linea (lettere appoggiate sopra).
    top, bottom = (round((mm - BAND_MM[0]) * PX_PER_MM) for mm in LINE_MM)
    rows = top + np.flatnonzero(dark[top:bottom].mean(axis=1) > 0.35)
    if rows.size:
        first, last = max(0, rows[0] - 2), min(field.shape[0], rows[-1] + 3)
        above = dark[max(0, first - 3):first].any(axis=0)
        below = dark[last:last + 3].any(axis=0)
        field[first:last, ~(above & below)] = 0
    # Etichetta: testo stampato piccolo in alto a sinistra (primi ~2 mm, primi ~14 mm).
    field[: round(2.6 * PX_PER_MM), : round(14 * PX_PER_MM)] = 0
    field[field < 0.25] = 0
    return trim(field)


def trim(field: np.ndarray, pad_mm: float = 1.0) -> np.ndarray:
    """Ritaglia attorno all'inchiostro, ignorando righe e colonne con pochi pixel sparsi."""
    rows = np.flatnonzero((field > 0.4).sum(axis=1) >= 3)
    cols = np.flatnonzero((field > 0.4).sum(axis=0) >= 2)
    if rows.size == 0 or cols.size == 0:
        return field
    pad = round(pad_mm * PX_PER_MM)
    return np.pad(field[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1], pad)


def sheet_fields(ink: np.ndarray) -> dict[str, np.ndarray]:
    def title_ink(image):
        transform = omr.Page(image, DPI).transform
        x0, y0, x1, y1 = TITLE_MM
        return resample(image, transform, x0, x1, y0, y1).mean(), transform

    upright, transform = title_ink(ink)
    rotated = ink[::-1, ::-1]
    flipped, transform_flipped = title_ink(rotated)
    if flipped > upright:
        ink, transform = rotated, transform_flipped
    return {name: clean(resample(ink, transform, x0, x1, *BAND_MM)) for name, (x0, x1) in FIELDS.items()}


def pages(pdf_path: str):
    yield from omr.render_pages(Path(pdf_path).read_bytes(), dpi=DPI)


if __name__ == "__main__":
    from PIL import Image

    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    for index, ink in enumerate(pages(sys.argv[1])):
        for name, field in sheet_fields(ink).items():
            Image.fromarray(((1 - field) * 255).astype(np.uint8)).save(out / f"{index:03d}-{name}.png")
