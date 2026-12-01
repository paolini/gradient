"""Generazione dei codici compito e chiavi di correzione, senza accesso al database."""
import random
from dataclasses import dataclass

LETTERS = "ABCDEFGHIJ"
FIRST_CODE = 101
MAX_CODES_PER_EXAM = 2000


@dataclass
class ExerciseCopy:
    """Ciò che serve alla generazione di un esercizio copiato nel compito."""
    id: str
    variants: list[dict]
    fixed_options: bool


def balanced_choices(count: int, size: int, rng: random.Random) -> list[int]:
    """Sceglie count indici in range(size) usando le alternative in modo uniforme.

    Ogni blocco di size scelte contiene ciascun indice una volta, in ordine casuale:
    con pochi compiti le varianti restano bilanciate."""
    choices: list[int] = []
    while len(choices) < count:
        block = list(range(size))
        rng.shuffle(block)
        choices.extend(block)
    return choices[:count]


def generate_layouts(exercises: list[ExerciseCopy], count: int, rng: random.Random | None = None) -> list[list[dict]]:
    """Composizioni di count compiti: ordine degli esercizi, variante e permutazione delle risposte.

    In ogni elemento, options[i] è l'indice originale della risposta stampata in posizione i."""
    rng = rng or random.SystemRandom()
    variants = {exercise.id: balanced_choices(count, len(exercise.variants), rng) for exercise in exercises}
    layouts = []
    for index in range(count):
        order = list(exercises)
        rng.shuffle(order)
        layout = []
        for exercise in order:
            variant = variants[exercise.id][index]
            options = list(range(len(exercise.variants[variant]["options"])))
            if not exercise.fixed_options:
                rng.shuffle(options)
            layout.append({"exercise": exercise.id, "variant": variant, "options": options})
        layouts.append(layout)
    return layouts


def answer_key(layout: list[dict], exercises: dict[str, ExerciseCopy]) -> str:
    """Chiave di correzione: la lettera corretta per ogni posizione del foglio."""
    letters = []
    for item in layout:
        correct = exercises[item["exercise"]].variants[item["variant"]]["correct"]
        letters.append(LETTERS[item["options"].index(correct)])
    return "".join(letters)


@dataclass
class PrintSheet:
    code: int
    last_name: str | None
    first_name: str | None
    matricola: str | None
    layout: list[dict]


def print_document(course: str, title: str, date: str, header: str, exercises: list[ExerciseCopy], titles: dict[str, str],
                   sheets: list[PrintSheet], points: tuple[str, str, str] = ("1", "0", "0"),
                   duration: int | None = None, complement: bool = True) -> tuple[str, dict[str, str], dict[str, str]]:
    """Prepara data.json e i frammenti Typst del modello di stampa.

    Restituisce anche, per ogni frammento, una descrizione leggibile da usare nei messaggi d'errore."""
    import json

    files: dict[str, str] = {}
    labels: dict[str, str] = {}
    names: dict[tuple[str, int], tuple[str, list[str]]] = {}
    for number, exercise in enumerate(exercises, start=1):
        for index, variant in enumerate(exercise.variants):
            base = f"x{number}v{index + 1}"
            where = f"esercizio «{titles[exercise.id]}», variante {index + 1}"
            files[base], labels[base] = variant["text"], f"{where}, testo"
            options = []
            for position, option in enumerate(variant["options"]):
                name = f"{base}o{position}"
                files[name], labels[name] = option, f"{where}, risposta {LETTERS[position]}"
                options.append(name)
            names[(exercise.id, index)] = (base, options)
    if header.strip():
        files["header"], labels["header"] = header, "intestazione"
    digits = max(3, len(str(max((sheet.code for sheet in sheets), default=0))))
    data = {
        "course": course, "title": title, "date": date,
        # Punteggi già formattati (virgola decimale), con il vero segno meno tipografico.
        "points": [value.replace("-", "\u2212") for value in points], "duration": duration or 0, "complement": complement, "header": bool(header.strip()), "digits": digits,
        "sheets": [{
            "code": sheet.code, "last_name": sheet.last_name or "", "first_name": sheet.first_name or "", "matricola": sheet.matricola or "",
            "items": [{
                "text": names[(item["exercise"], item["variant"])][0],
                "options": [names[(item["exercise"], item["variant"])][1][original] for original in item["options"]],
            } for item in sheet.layout],
        } for sheet in sheets],
    }
    return json.dumps(data, ensure_ascii=False), files, labels
