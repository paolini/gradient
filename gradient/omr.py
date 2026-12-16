"""Lettura ottica dei fogli stampati da Gradient, senza accesso al database.

Il foglio è noto: i quattro quadrati agli angoli danno la trasformazione tra millimetri della
pagina e pixel della scansione, e le coordinate delle caselle vengono dal modello di stampa
(exam_bubbles). Le caselle del codice, annerite in stampa, servono anche da calibrazione:
danno il livello «pieno» e quello «vuoto» di ogni singolo foglio."""
from dataclasses import dataclass, field

import numpy as np

PAGE_MM = (210.0, 297.0)
# Centri dei segni di registrazione (quadrati di 4 mm a 7 mm dai bordi, vedi exam_template.typ).
MARK_SIZE_MM = 4.0
MARKS_MM = [(9.0, 9.0), (201.0, 9.0), (9.0, 288.0), (201.0, 288.0)]
MARK_SEARCH_MM = 30.0
DPI = 200
# Si misura l'interno della casella, lontano dal bordo stampato (raggio 1,9 mm).
SAMPLE_RADIUS_MM = 1.2
# Finestra dell'allineamento fine: comprende il bordo della casella (1,9 mm) ma non le vicine.
REFINE_RADIUS_MM = 2.3
# Soglie sull'annerimento normalizzato tra casella vuota (0) e casella stampata piena (1).
MARKED, UNCERTAIN = 0.45, 0.2
# Scarto mediano (mm) tra caselle previste e trovate oltre il quale la lettura va verificata.
GOOD_FIT_MM = 0.35
# Massimo spostamento che l'allineamento fine può apportare a quello dei segni: meno di mezzo
# passo della griglia (4,4 mm), altrimenti le caselle si aggancerebbero alla riga accanto.
MAX_REFINE_SHIFT_MM = 1.5


class OmrError(Exception):
    """Pagina non leggibile: segni di registrazione o codice non riconosciuti."""


@dataclass
class Question:
    marked: list[int]
    uncertain: list[int]
    levels: list[float]
    # Correzione con caselle complementari: annerite tutte tranne una indicano quella rimasta
    # bianca (da 3 risposte in su), annerite tutte annullano la risposta.
    complement: bool = False

    @property
    def status(self) -> str:
        """answered, corrected (risposta data per complemento), cancelled, blank, multiple, uncertain."""
        count, options = len(self.marked), len(self.levels)
        if self.uncertain:
            return "uncertain"
        if count == 0:
            return "blank"
        if count == 1:
            return "answered"
        if self.complement and count == options:
            return "cancelled"
        if self.complement and options >= 3 and count == options - 1:
            return "corrected"
        return "multiple"

    @property
    def chosen(self) -> int | None:
        """Indice della risposta data, se la lettura è univoca."""
        if self.status == "answered":
            return self.marked[0]
        if self.status == "corrected":
            return next(option for option in range(len(self.levels)) if option not in self.marked)
        return None


def suggested_answer(levels: list[float], complement: bool = False) -> str | None:
    """Risposta proposta per una domanda con segni incerti, da confermare a mano: se ci sono
    caselle annerite si ignorano quelle incerte (segni cancellati, sbavature), altrimenti le
    incerte valgono come annerite (segni leggeri). Lettera, '-' per vuota o annullata, None se
    anche così le caselle sono più d'una."""
    marked = [option for option, level in enumerate(levels) if level > MARKED]
    candidates = marked or [option for option, level in enumerate(levels) if level > UNCERTAIN]
    question = Question(marked=candidates, uncertain=[], levels=levels, complement=complement)
    if question.status in ("blank", "cancelled"):
        return "-"
    return None if question.chosen is None else "ABCDEFGHIJ"[question.chosen]


@dataclass
class SheetReading:
    code: int
    questions: list[Question]
    rotated: bool = False
    warnings: list[str] = field(default_factory=list)
    # Scarto mediano tra caselle previste e trovate: se alto la lettura va verificata.
    fit_mm: float = 0.0

    @property
    def answers(self) -> str:
        """Lettere date, '-' per la risposta vuota o annullata, '*' per più risposte, '?' se incerta."""
        symbols = {"blank": "-", "cancelled": "-", "multiple": "*", "uncertain": "?"}
        return "".join(symbols.get(question.status) or "ABCDEFGHIJ"[question.chosen] for question in self.questions)

    @property
    def needs_review(self) -> bool:
        return self.fit_mm > GOOD_FIT_MM or any(question.status in ("multiple", "uncertain") for question in self.questions)


def render_pages(pdf: bytes, dpi: int = DPI):
    """Pagine del PDF scansionato come matrici di inchiostro (0 bianco, 1 nero), una alla volta."""
    import pypdfium2

    document = pypdfium2.PdfDocument(pdf)
    try:
        for index in range(len(document)):
            page = document[index]
            image = page.render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
            page.close()
            yield 1.0 - np.asarray(image, dtype=np.float32) / 255.0
    finally:
        document.close()


def _box_sums(integral: np.ndarray, size: int) -> np.ndarray:
    """Somma dell'inchiostro in ogni quadrato size×size (indice = angolo in alto a sinistra)."""
    return integral[size:, size:] - integral[:-size, size:] - integral[size:, :-size] + integral[:-size, :-size]


def find_marks(ink: np.ndarray, dpi: int = DPI) -> list[tuple[float, float] | None]:
    """Centri in pixel dei segni, nell'ordine di MARKS_MM, cercati vicino agli angoli; None se assente.

    Il punteggio premia un quadrato pieno della dimensione attesa circondato da bianco: testo e
    caselle vicine non lo imitano. Si accettano anche segni in parte tagliati dalla stampante:
    il loro centro è approssimato, e l'allineamento fine sulle caselle lo corregge."""
    px = dpi / 25.4
    size = max(3, round(MARK_SIZE_MM * px))
    gap = max(2, round(1.5 * px))
    window = round(MARK_SEARCH_MM * px)
    height, width = ink.shape
    centers: list[tuple[float, float] | None] = []
    for corner_x, corner_y in MARKS_MM:
        top = 0 if corner_y < PAGE_MM[1] / 2 else max(0, height - window)
        left = 0 if corner_x < PAGE_MM[0] / 2 else max(0, width - window)
        region = np.pad(ink[top:top + window, left:left + window], gap)
        integral = np.pad(region.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        inside = _box_sums(integral, size)[gap:-gap, gap:-gap]
        outer = _box_sums(integral, size + 2 * gap)
        rows, cols = min(inside.shape[0], outer.shape[0]), min(inside.shape[1], outer.shape[1])
        inside, outer = inside[:rows, :cols], outer[:rows, :cols]
        fill = inside / size ** 2
        ring = (outer - inside) / ((size + 2 * gap) ** 2 - size ** 2)
        score = fill - ring
        row, col = np.unravel_index(np.argmax(score), score.shape)
        found = fill[row, col] >= 0.35 and ring[row, col] <= 0.2
        centers.append((left + col + size / 2, top + row + size / 2) if found else None)
    return centers


def homography(source: list[tuple[float, float]], target: list[tuple[float, float]]) -> np.ndarray:
    """Trasformazione proiettiva che porta i quattro punti source nei quattro punti target."""
    rows = []
    for (x, y), (u, v) in zip(source, target):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    matrix = np.array(rows, dtype=np.float64)
    solution = np.linalg.solve(matrix[:, :8], matrix[:, 8])
    return np.append(solution, 1.0).reshape(3, 3)


def affine(source, target) -> np.ndarray:
    """Trasformazione affine ai minimi quadrati (almeno tre punti), come matrice 3×3."""
    points = np.column_stack([np.asarray(source, dtype=np.float64), np.ones(len(source))])
    solution, *_ = np.linalg.lstsq(points, np.asarray(target, dtype=np.float64), rcond=None)
    return np.vstack([solution.T, [0.0, 0.0, 1.0]])


def project(transform: np.ndarray, x: float, y: float) -> tuple[float, float]:
    u, v, w = transform @ np.array([x, y, 1.0])
    return u / w, v / w


class Page:
    """Pagina scansionata già registrata sul foglio: si interroga in millimetri."""

    def __init__(self, ink: np.ndarray, dpi: int = DPI):
        self.ink = ink
        marks = find_marks(ink, dpi)
        found = [(mm, px) for mm, px in zip(MARKS_MM, marks) if px is not None]
        if len(found) < 3:
            raise OmrError("Segni di registrazione non trovati: verificare che la scansione comprenda l'intero foglio.")
        source, target = zip(*found)
        self.transform = homography(source, target) if len(found) == 4 else affine(source, target)
        self._update_scale()

    def _update_scale(self):
        (x0, y0), (x1, y1) = project(self.transform, 0, 0), project(self.transform, 100, 0)
        self.px_per_mm = float(np.hypot(x1 - x0, y1 - y0)) / 100

    def _disc(self, u: float, v: float, r: float):
        top, bottom = max(0, int(v - r)), min(self.ink.shape[0], int(v + r) + 2)
        left, right = max(0, int(u - r)), min(self.ink.shape[1], int(u + r) + 2)
        if top >= bottom or left >= right:
            return None
        rows, cols = np.ogrid[top:bottom, left:right]
        mask = (rows - v) ** 2 + (cols - u) ** 2 <= r * r
        return self.ink[top:bottom, left:right], mask, rows, cols

    def copy(self) -> "Page":
        page = object.__new__(Page)
        page.ink, page.transform, page.px_per_mm = self.ink, self.transform.copy(), self.px_per_mm
        return page

    def refine(self, points: list[tuple[float, float]], iterations: int = 3) -> float:
        """Allineamento fine sulle caselle stampate: ognuna si cerca intorno alla posizione
        prevista (baricentro dell'inchiostro) e si ricalcola la trasformazione affine,
        scartando le caselle anomale. Corregge i segni di registrazione imprecisi o tagliati.

        Restituisce lo scarto mediano in mm tra caselle previste e trovate: piccolo se le
        coordinate corrispondono al foglio; infinito se per farle coincidere servirebbe uno
        spostamento eccessivo rispetto ai segni, che le aggancerebbe alla riga accanto."""
        coarse = self.transform.copy()
        fit = float("inf")
        for _ in range(iterations):
            source, target = [], []
            for x, y in points:
                u, v = project(self.transform, x, y)
                disc = self._disc(u, v, REFINE_RADIUS_MM * self.px_per_mm)
                if disc is None:
                    continue
                values, mask, rows, cols = disc
                weights = np.where(mask & (values > 0.35), values, 0.0)
                total = weights.sum()
                if total > 0:
                    source.append((x, y))
                    target.append(((weights * cols).sum() / total, (weights * rows).sum() / total))
            if len(source) < max(6, len(points) // 2):
                return float("inf")
            transform = affine(source, target)
            residuals = np.array([np.hypot(*np.subtract(project(transform, x, y), t)) for (x, y), t in zip(source, target)])
            keep = residuals <= max(np.median(residuals) * 3, 0.3 * self.px_per_mm)
            if keep.sum() >= 6:
                transform = affine([p for p, k in zip(source, keep) if k], [t for t, k in zip(target, keep) if k])
            self.transform = transform
            self._update_scale()
            fit = float(np.median(residuals)) / self.px_per_mm
        shift = max(np.hypot(*np.subtract(project(self.transform, x, y), project(coarse, x, y))) for x, y in points) / self.px_per_mm
        if shift > MAX_REFINE_SHIFT_MM:
            self.transform = coarse
            self._update_scale()
            return float("inf")
        return fit

    def level(self, x: float, y: float, radius: float = SAMPLE_RADIUS_MM) -> float:
        """Annerimento medio del disco di centro (x, y) e raggio dati, in mm."""
        u, v = project(self.transform, x, y)
        disc = self._disc(u, v, radius * self.px_per_mm)
        if disc is None:
            return 0.0
        values, mask, _, _ = disc
        selected = values[mask]
        return float(selected.mean()) if selected.size else 0.0


def read_code(page: Page, code_bubbles: list[dict]) -> tuple[int, float, float]:
    """Codice dalle caselle annerite in stampa; restituisce anche i livelli vuoto e pieno."""
    digits: dict[int, dict[int, float]] = {}
    for bubble in code_bubbles:
        digits.setdefault(bubble["digit"], {})[bubble["value"]] = page.level(bubble["x"], bubble["y"])
    value, full, empty = 0, [], []
    for digit in sorted(digits):
        ranked = sorted(digits[digit].items(), key=lambda item: item[1], reverse=True)
        (best, best_level), (_, second_level) = ranked[0], ranked[1]
        if best_level < 0.5 or second_level > best_level / 2:
            raise OmrError("Codice del compito non leggibile.")
        value = value * 10 + best
        full.append(best_level)
        empty.extend(level for _, level in ranked[1:])
    return value, float(np.median(empty)), float(np.median(full))


def read_sheet(ink: np.ndarray, bubbles: dict[int, list[dict]], dpi: int = DPI, complement: bool = True) -> SheetReading:
    """Legge un foglio. bubbles associa a ogni codice le sue caselle, con le coordinate della stampa
    da cui proviene il foglio (exam_bubbles, memorizzate a ogni stampa).

    Se il codice non si legge prova il foglio capovolto, che ha gli stessi segni agli angoli."""
    code_bubbles = [bubble for bubble in next(iter(bubbles.values())) if bubble["kind"] == "code"]
    failure = None
    for rotated in (False, True):
        try:
            page = Page(ink[::-1, ::-1] if rotated else ink, dpi)
            code, empty, full = read_code(page, code_bubbles)
            break
        except OmrError as error:
            failure = failure or error
    else:
        raise failure
    if code not in bubbles:
        raise OmrError(f"Il codice {code} non appartiene a questo compito.")
    # Allineamento fine su tutte le caselle del foglio, distribuite su tutta la larghezza: le sole
    # caselle del codice, in una colonna stretta, darebbero una trasformazione mal condizionata.
    fit = page.refine([(bubble["x"], bubble["y"]) for bubble in bubbles[code]])
    span = max(full - empty, 0.2)
    grouped: dict[int, dict[int, float]] = {}
    for bubble in bubbles[code]:
        if bubble["kind"] == "answer":
            grouped.setdefault(bubble["question"], {})[bubble["option"]] = (page.level(bubble["x"], bubble["y"]) - empty) / span
    questions = []
    for question in sorted(grouped):
        levels = [round(grouped[question][option], 3) for option in sorted(grouped[question])]
        questions.append(Question(
            marked=[option for option, level in enumerate(levels) if level > MARKED],
            uncertain=[option for option, level in enumerate(levels) if UNCERTAIN < level <= MARKED],
            levels=levels,
            complement=complement,
        ))
    warnings = ["Foglio scansionato capovolto."] if rotated else []
    if fit > GOOD_FIT_MM:
        warnings.append("Le caselle non coincidono bene con quelle stampate: verificare la lettura.")
    return SheetReading(code, questions, rotated, warnings, round(min(fit, 99.0), 3))


# Elaborazione in un processo separato: funzioni con argomenti e risultati serializzabili.

CROP_MARGIN_MM = 5.0
CROP_DPI = 150
THUMBNAIL_DPI = 50


def _jpeg(ink: np.ndarray, scale: float) -> bytes:
    import io
    from PIL import Image

    image = Image.fromarray(np.clip((1.0 - ink) * 255, 0, 255).astype(np.uint8))
    if scale != 1:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=80, optimize=True)
    return buffer.getvalue()


def count_pages(path: str) -> int:
    import pypdfium2

    document = pypdfium2.PdfDocument(path)
    try:
        return len(document)
    finally:
        document.close()


def _render_page(path: str, index: int, dpi: int = DPI) -> np.ndarray:
    import pypdfium2

    document = pypdfium2.PdfDocument(path)
    try:
        page = document[index]
        image = page.render(scale=dpi / 72, grayscale=True).to_pil().convert("L")
        page.close()
    finally:
        document.close()
    return 1.0 - np.asarray(image, dtype=np.float32) / 255.0


def read_page(path: str, index: int, bubbles: dict[int, list[dict]], complement: bool) -> dict:
    """Legge la pagina index del PDF: codice, risposte, dettagli e ritaglio della griglia per la revisione."""
    try:
        ink = _render_page(path, index)
    except Exception:  # PDF danneggiato o pagina non convertibile: si segnala la sola pagina
        return {"status": "error", "error": "Pagina non leggibile come immagine.", "image": None}
    try:
        reading = read_sheet(ink, bubbles, complement=complement)
    except OmrError as error:
        return {"status": "error", "error": str(error), "image": _jpeg(ink, THUMBNAIL_DPI / DPI)}
    page = Page(ink[::-1, ::-1] if reading.rotated else ink)
    page.refine([(bubble["x"], bubble["y"]) for bubble in bubbles[reading.code]])
    corners = [project(page.transform, bubble["x"], bubble["y"]) for bubble in bubbles[reading.code]]
    margin = CROP_MARGIN_MM * page.px_per_mm
    xs, ys = [u for u, _ in corners], [v for _, v in corners]
    top, bottom = max(0, int(min(ys) - margin)), min(page.ink.shape[0], int(max(ys) + margin))
    left, right = max(0, int(min(xs) - margin)), min(page.ink.shape[1], int(max(xs) + margin))
    from gradient.handwriting import FIELDS_DPI, header_fields

    # I campi scritti a mano si leggono meglio a risoluzione più alta: si ridisegna la pagina e si
    # riusa la trasformazione già calcolata, scalata.
    try:
        detailed = _render_page(path, index, FIELDS_DPI)
        if reading.rotated:
            detailed = detailed[::-1, ::-1]
        high = page.copy()
        high.ink = detailed
        high.transform = np.diag([FIELDS_DPI / DPI, FIELDS_DPI / DPI, 1.0]) @ page.transform
        fields, header = header_fields(high)
    except Exception:  # pagina non ridisegnabile: si usano i campi alla risoluzione della lettura
        fields, header = header_fields(page)
    return {
        "status": "review" if reading.needs_review else "ok",
        "code": reading.code,
        "fields": fields,
        "header": header,
        "answers": reading.answers,
        "details": [{"status": question.status, "levels": question.levels} for question in reading.questions],
        "warnings": reading.warnings,
        "image": _jpeg(page.ink[top:bottom, left:right], CROP_DPI / DPI),
    }
