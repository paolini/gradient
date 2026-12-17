"""Generazione dei codici compito e chiavi di correzione, senza accesso al database."""
import random
from dataclasses import dataclass

LETTERS = "ABCDEFGHIJ"
CHOICE, OPEN = "choice", "open"
FIRST_CODE = 101
MAX_CODES_PER_EXAM = 2000


@dataclass
class ExerciseCopy:
    """Ciò che serve alla generazione di un esercizio copiato nel compito."""
    id: str
    variants: list[dict]
    fixed_options: bool
    kind: str = CHOICE


def copy_of(item) -> ExerciseCopy:
    """ExerciseCopy di un esercizio del compito (ExamExercise)."""
    return ExerciseCopy(item.id, item.variants, item.fixed_options, item.kind)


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

    In ogni elemento, options[i] è l'indice originale della risposta stampata in posizione i.
    Si permutano soltanto gli esercizi a risposta multipla; quelli aperti, senza risposte,
    seguono nell'ordine del compito."""
    rng = rng or random.SystemRandom()
    variants = {exercise.id: balanced_choices(count, len(exercise.variants), rng) for exercise in exercises}
    layouts = []
    for index in range(count):
        order = [exercise for exercise in exercises if exercise.kind != OPEN]
        rng.shuffle(order)
        layout = []
        for exercise in order + [exercise for exercise in exercises if exercise.kind == OPEN]:
            variant = variants[exercise.id][index]
            options = list(range(len(exercise.variants[variant]["options"])))
            if not exercise.fixed_options:
                rng.shuffle(options)
            layout.append({"exercise": exercise.id, "variant": variant, "options": options})
        layouts.append(layout)
    return layouts


def choice_items(layout: list[dict], exercises: dict[str, ExerciseCopy]) -> list[dict]:
    """Posizioni del foglio a risposta multipla, le sole considerate dalla lettura ottica."""
    return [item for item in layout if exercises[item["exercise"]].kind != OPEN]


def answer_key(layout: list[dict], exercises: dict[str, ExerciseCopy]) -> str:
    """Chiave di correzione: la lettera corretta per ogni domanda a risposta multipla del foglio."""
    letters = []
    for item in choice_items(layout, exercises):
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


def points_label(value: str) -> str:
    """«1 punto», «8 punti», «0,5 punti»: per il punteggio degli esercizi aperti."""
    return f"{value} punto" if value == "1" else f"{value} punti"


def open_print_document(course: str, title: str, date: str, header: str, exercises: list[ExerciseCopy], titles: dict[str, str],
                        points: dict[str, str | None], sheets: list[PrintSheet], duration: int | None = None,
                        paper: str = "a3", flip_back: bool = False) -> tuple[str, dict[str, str], dict[str, str]]:
    """data.json e frammenti Typst del modello A3 a libretto con due esercizi aperti.

    Senza codici sheets contiene un solo foglio senza codice, con la prima variante di ogni esercizio.
    paper vale a3 (fogli A3 già imposti: 4|1 e 2|3) oppure a4 (quattro pagine A4 in ordine).
    flip_back ruota di 180° il retro dei fogli A3, per le stampanti che lo stampano capovolto."""
    import json

    files: dict[str, str] = {}
    labels: dict[str, str] = {}
    numbers = {exercise.id: number for number, exercise in enumerate(exercises, start=1)}
    for exercise in exercises:
        for index, variant in enumerate(exercise.variants):
            name = f"x{numbers[exercise.id]}v{index + 1}"
            files[name], labels[name] = variant["text"], f"esercizio «{titles[exercise.id]}», variante {index + 1}, testo"
    if header.strip():
        files["header"], labels["header"] = header, "intestazione"
    data = {
        "course": course, "title": title, "date": date, "duration": duration or 0, "header": bool(header.strip()), "paper": paper, "flip_back": flip_back and paper == "a3",
        "sheets": [{
            "code": sheet.code, "last_name": sheet.last_name or "", "first_name": sheet.first_name or "", "matricola": sheet.matricola or "",
            "items": [{
                "text": f"x{numbers[item['exercise']]}v{item['variant'] + 1}",
                "points": points_label(points[item["exercise"]]) if points.get(item["exercise"]) else "",
            } for item in sheet.layout],
        } for sheet in sheets],
    }
    return json.dumps(data, ensure_ascii=False), files, labels


@dataclass
class SolutionExercise:
    """Esercizio del compito per la stampa delle soluzioni o per esercitarsi."""
    id: str
    title: str
    kind: str
    variants: list[dict]
    fixed_options: bool
    points: str | None = None  # già formattato, soltanto per gli esercizi aperti


def solutions_document(course: str, title: str, date: str, exercises: list[SolutionExercise], seed: str,
                       points: tuple[str, str, str] | None = None, practice: bool = False) -> tuple[str, dict[str, str], dict[str, str]]:
    """data.json e frammenti Typst del modello delle soluzioni (gradient/exam_solutions.typ).

    Tutti gli esercizi nell'ordine del compito, con tutte le varianti e le risposte mescolate (salvo ordine
    fisso) in modo riproducibile a partire da seed: due download danno lo stesso PDF, e soluzioni e testo
    degli esercizi (practice) hanno le risposte nello stesso ordine, così le soluzioni fanno da chiave del
    testo. Con le soluzioni la giusta è segnata e gli aperti hanno la soluzione, se presente; con practice
    né l'una né l'altra. Niente codici né studenti."""
    import json

    rng = random.Random(seed)
    files: dict[str, str] = {}
    labels: dict[str, str] = {}
    items = []
    for number, exercise in enumerate(exercises, start=1):
        variants = []
        for index, variant in enumerate(exercise.variants):
            base = f"x{number}v{index + 1}"
            where = f"esercizio «{exercise.title}», variante {index + 1}"
            files[base], labels[base] = variant["text"], f"{where}, testo"
            entry: dict = {"text": base, "options": [], "correct": None, "solution": None}
            if exercise.kind != OPEN:
                order = list(range(len(variant["options"])))
                if not exercise.fixed_options:
                    rng.shuffle(order)
                for position in order:
                    name = f"{base}o{position}"
                    files[name], labels[name] = variant["options"][position], f"{where}, risposta {LETTERS[position]}"
                    entry["options"].append(name)
                if not practice and variant.get("correct") is not None:
                    entry["correct"] = order.index(variant["correct"])
            elif not practice and (variant.get("solution") or "").strip():
                name = f"{base}s"
                files[name], labels[name] = variant["solution"], f"{where}, soluzione"
                entry["solution"] = name
            variants.append(entry)
        items.append({
            "open": exercise.kind == OPEN,
            "points": points_label(exercise.points) if exercise.kind == OPEN and exercise.points else "",
            "variants": variants,
        })
    data = {
        "course": course, "title": title, "date": date, "practice": practice,
        "points": [value.replace("-", "\u2212") for value in points] if points and any(exercise.kind != OPEN for exercise in exercises) else None,
        "exercises": items,
    }
    return json.dumps(data, ensure_ascii=False), files, labels
