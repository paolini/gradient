"""Foglio A4 del link pubblico alle risposte: codice QR grande e, più in piccolo, l'elenco
codice compito → risposte giuste, tutto in una pagina (fino ad alcune centinaia di codici).

Le dimensioni si calcolano qui, con stime prudenti: il QR è il più grande possibile finché
l'elenco resta leggibile; la stampa controlla comunque che il PDF sia di una sola pagina."""
import json
import math
from dataclasses import dataclass

import segno

PT = 25.4 / 72  # mm per punto tipografico
WIDTH = 190.0  # mm utili di un A4 con margini di 10 mm
HEIGHT = 277.0
# Intestazione, indirizzo, istruzioni, titolo dell'elenco e spazi: stima prudente in mm.
FIXED = 48.0
QR_SIDES = range(170, 89, -5)  # mm, dal più grande
# Caratteri minimi dell'elenco, in pt, dal preferito: il QR resta il più grande possibile con
# caratteri di almeno 6 pt; se non basta si accettano 5 pt e infine 4,5 pt.
MIN_SIZES = (6.0, 5.0, 4.5)
MAX_SIZE = 9.0
CHAR_WIDTH = 0.602  # em, DejaVu Sans Mono
GROUP_SPACE = 0.35  # em fra i gruppi di cinque lettere (deve coincidere con answers_qr.typ)
LINE = 1.15  # altezza della riga dell'elenco, in em (come in answers_qr.typ)
GUTTER = 3.0  # mm fra le colonne dell'elenco (come in answers_qr.typ)
SLACK = 1.0  # mm in più per colonna, contro gli arrotondamenti
QUIET_ZONE = 4  # moduli bianchi attorno al QR
MAX_URL_SIZE = 20.0
MIN_URL_SIZE = 8.0


class SheetOverflow(Exception):
    """L'elenco non sta nella pagina nemmeno con il QR e i caratteri più piccoli."""


@dataclass
class ListLayout:
    qr_side: float  # mm
    size: float  # pt
    columns: int
    column_width: float  # mm
    rows: int


def grouped(key: str) -> list[str]:
    """Lettere a gruppi di cinque, per ritrovare la domanda contando."""
    return [key[start:start + 5] for start in range(0, len(key), 5)]


def entry_width(code: int, key: str) -> float:
    """Larghezza di una voce dell'elenco in em: codice, spazio, lettere e spazi fra i gruppi."""
    return (len(str(code)) + 1 + len(key)) * CHAR_WIDTH + (len(grouped(key)) - 1) * GROUP_SPACE


def fits(width: float, count: int, size: float, side: float) -> ListLayout | None:
    column_width = width * size * PT + SLACK
    columns = max(1, int((WIDTH + GUTTER) // (column_width + GUTTER)))
    rows = math.ceil(count / columns)
    if column_width > WIDTH or rows * LINE * size * PT > HEIGHT - FIXED - side:
        return None
    return ListLayout(side, size, columns, column_width, rows)


def list_layout(entries: list[tuple[int, str]]) -> ListLayout:
    """Il QR più grande possibile con l'elenco leggibile, poi i caratteri più grandi possibili."""
    if not entries:
        return ListLayout(QR_SIDES[0], MAX_SIZE, 0, 0, 0)
    width = max(entry_width(code, key) for code, key in entries)
    for minimum in MIN_SIZES:
        for side in QR_SIDES:
            if fits(width, len(entries), minimum, side):
                size = minimum
                while size + 0.25 <= MAX_SIZE and fits(width, len(entries), size + 0.25, side):
                    size += 0.25
                return fits(width, len(entries), size, side)
    raise SheetOverflow


def qr_runs(url: str) -> tuple[int, list[list[int]]]:
    """Lato del QR in moduli, zona di rispetto compresa, e tratti neri [riga, colonna, lunghezza]."""
    matrix = segno.make(url, error="m", micro=False, boost_error=False).matrix
    runs = []
    for row, line in enumerate(matrix):
        column = 0
        while column < len(line):
            if line[column]:
                start = column
                while column < len(line) and line[column]:
                    column += 1
                runs.append([row + QUIET_ZONE, start + QUIET_ZONE, column - start])
            else:
                column += 1
    return len(matrix) + 2 * QUIET_ZONE, runs


def display_url(url: str) -> str:
    """L'indirizzo come va digitato: senza https://, che il browser aggiunge da solo."""
    return url.removeprefix("https://")


def sheet_data(heading: str, title: str, date: str, url: str, keys: list[tuple[int, str]]) -> str:
    """data.json del modello answers_qr.typ; keys sono le coppie (codice compito, chiave)."""
    entries = [(code, key) for code, key in keys if key]
    layout = list_layout(entries)
    size, runs = qr_runs(url)
    shown = display_url(url)
    url_size = max(MIN_URL_SIZE, min(MAX_URL_SIZE, WIDTH / PT / (CHAR_WIDTH * len(shown))))
    # La griglia si riempie per righe: si dispongono le voci in modo da leggerle per colonne.
    cells = []
    for row in range(layout.rows):
        for column in range(layout.columns):
            index = column * layout.rows + row
            if index < len(entries):
                code, key = entries[index]
                cells.append([str(code), grouped(key)])
            else:
                cells.append(["", []])
    return json.dumps({
        "heading": heading, "title": title, "date": date, "url": shown, "url_size": round(url_size, 2),
        "qr_side": layout.qr_side, "modules": size, "runs": runs,
        "list_size": layout.size, "columns": layout.columns, "column_width": round(layout.column_width, 2),
        "cells": cells,
    }, ensure_ascii=False)
