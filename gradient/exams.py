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
