"""Interpretazione e formattazione dei valori delle celle."""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

# Tipi delle colonne. Le colonne anagrafiche leggono e scrivono i campi della riga.
BUILTIN_KINDS = ("matricola", "last_name", "first_name", "email", "dsa", "dis")
BUILTIN_NAMES = {
    "matricola": "Matricola", "last_name": "Cognome", "first_name": "Nome",
    "email": "Email", "dsa": "DSA", "dis": "DIS",
}
CUSTOM_KINDS = ("flag", "grade", "number", "text", "code", "date")
# Tipi con celle numeriche: il numero (conteggi e altre quantità che non sono voti) è un decimale
# senza modificatori né scala. Fra questi due tipi una colonna può cambiare tipo.
NUMBER_KINDS = ("grade", "number")
# Tipi con celle di testo: il codice (risposte, codici, sigle) si confronta carattere per carattere
# e si mostra a spaziatura fissa. Fra questi due tipi una colonna può cambiare tipo.
TEXT_KINDS = ("text", "code")
# Il tipo data (29 dicembre 2026) memorizza nel testo della cella il giorno in formato ISO (2026-07-16),
# senza orario; si mostra come 16.7.2026.
MODIFIERS = ("+", "-", "L", "R", "C")
# Voto rifiutato (22R) o congelato (17C), dal 29 dicembre 2026: la cella conserva il voto, ma nei
# calcoli vale come vuota. Diverso da uno stato, che sta al posto del voto.
VOID_MODIFIERS = ("R", "C")
# Stati di una colonna voto (18 dicembre 2026): parole che sostituiscono il voto, come «ritirato»,
# memorizzate per intero nel testo della cella e mostrate con l'abbreviazione; nei calcoli valgono
# come il vuoto. Proposte nell'interfaccia, ciascuna colonna ha i propri.
STATE_WORD_MAX = 40
STATE_ABBREVIATION_MAX = 8
TEXT_MAX = 1000
GRADE_LIMIT = Decimal("1000000")
GRADE_DECIMALS = 4

TRUE_WORDS = {"sì", "si", "s", "x", "1", "true", "y", "yes", "on"}
FALSE_WORDS = {"no", "n", "0", "false", "off"}


class CellError(ValueError):
    pass


@dataclass
class GradeScale:
    maximum: Decimal | None = None
    allow_above_maximum: bool = False
    allow_negative: bool = False
    pass_threshold: Decimal | None = None
    modifiers: list[str] = field(default_factory=list)
    # Stati ammessi, come coppie (parola, abbreviazione).
    states: list[tuple[str, str]] = field(default_factory=list)

    def to_json(self) -> dict:
        data = {
            "maximum": None if self.maximum is None else str(self.maximum),
            "allow_above_maximum": self.allow_above_maximum,
            "allow_negative": self.allow_negative,
            "pass_threshold": None if self.pass_threshold is None else str(self.pass_threshold),
            "modifiers": list(self.modifiers),
        }
        if self.states:
            data["states"] = [{"word": word, "abbreviation": abbreviation} for word, abbreviation in self.states]
        return data

    @classmethod
    def from_json(cls, data: dict | None) -> "GradeScale":
        data = data or {}
        return cls(
            maximum=Decimal(data["maximum"]) if data.get("maximum") is not None else None,
            allow_above_maximum=bool(data.get("allow_above_maximum")),
            allow_negative=bool(data.get("allow_negative")),
            pass_threshold=Decimal(data["pass_threshold"]) if data.get("pass_threshold") is not None else None,
            modifiers=[modifier for modifier in MODIFIERS if modifier in (data.get("modifiers") or [])],
            states=[(item["word"], item["abbreviation"]) for item in data.get("states") or []],
        )

    @property
    def words(self) -> set[str]:
        return {word for word, _ in self.states}

    def state(self, value: str) -> str | None:
        """Parola dello stato scritto per intero o abbreviato, senza distinguere maiuscole e minuscole."""
        wanted = value.strip().casefold()
        for word, abbreviation in self.states:
            if wanted in (word.casefold(), abbreviation.casefold()):
                return word
        return None


def parse_decimal(value: str, what: str = "Il valore") -> Decimal:
    cleaned = value.strip().replace(",", ".")
    if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", cleaned):
        raise CellError(f"{what} non è un numero valido.")
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        raise CellError(f"{what} non è un numero valido.") from None
    if abs(number) >= GRADE_LIMIT:
        raise CellError(f"{what} è troppo grande.")
    if -number.as_tuple().exponent > GRADE_DECIMALS:
        raise CellError(f"{what} ammette al massimo {GRADE_DECIMALS} cifre decimali.")
    return number


GRADE_PATTERN = re.compile(r"(-?[0-9]+(?:[.,][0-9]+)?)\s*(\+|-|l|r|c|e\s+lode)?", re.IGNORECASE)


def parse_grade(value: str, scale: GradeScale) -> tuple[Decimal, str] | None:
    """Restituisce valore base e modificatore, oppure None per la cella vuota."""
    value = value.strip()
    if not value:
        return None
    match = GRADE_PATTERN.fullmatch(value)
    if not match:
        states = "; stati: " + ", ".join(f"{abbreviation} ({word})" for word, abbreviation in scale.states) if scale.states else ""
        raise CellError(f"Voto non valido. Esempi: 7, 7,5, 7+, 8-, 30L{states}.")
    base = parse_decimal(match[1], "Il voto")
    raw_modifier = (match[2] or "").lower()
    modifier = "L" if raw_modifier.startswith("e") else raw_modifier.upper()
    if modifier:
        if modifier not in scale.modifiers:
            raise CellError(f"Il modificatore «{modifier}» non è ammesso in questa colonna.")
        if modifier not in VOID_MODIFIERS and base != base.to_integral_value():
            raise CellError(f"Il modificatore «{modifier}» non può seguire un voto decimale.")
    if base < 0 and not scale.allow_negative:
        raise CellError("I valori negativi non sono ammessi in questa colonna.")
    if scale.maximum is not None and base > scale.maximum and not scale.allow_above_maximum:
        raise CellError(f"Il valore supera il massimo della colonna ({format_decimal(scale.maximum)}).")
    return base, modifier


def grade_violation(base: Decimal, modifier: str, scale: GradeScale) -> str | None:
    """Verifica un voto già memorizzato rispetto a una nuova configurazione."""
    try:
        parse_grade(format_grade(base, modifier).replace(",", "."), scale)
    except CellError as error:
        return str(error)
    return None


def parse_number(value: str) -> Decimal | None:
    """Valore di una colonna numero, oppure None per la cella vuota."""
    value = value.strip()
    return parse_decimal(value, "Il numero") if value else None


def parse_flag(value: str, allow_empty: bool = True) -> bool | None:
    word = value.strip().lower()
    if not word:
        if allow_empty:
            return None
        return False
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise CellError("Valore non valido. Usare sì/no (anche s/n, x, 1/0) o lasciare vuoto.")


def parse_text(value: str, maximum: int = TEXT_MAX) -> str | None:
    value = value.strip()
    if len(value) > maximum:
        raise CellError(f"Inserire al massimo {maximum} caratteri.")
    return value or None


def format_decimal(number: Decimal) -> str:
    text = format(number.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


DATE_PATTERN = re.compile(r"([0-9]{1,2})\s*([./-])\s*([0-9]{1,2})\s*\2\s*([0-9]{4}|[0-9]{2})")
ISO_DATE_PATTERN = re.compile(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})")
DATE_YEARS = range(1900, 2200)


def parse_date(value: str) -> date | None:
    """Data scritta giorno.mese.anno, anche con / o - e con l'anno di due cifre (2000-2099), oppure in
    formato ISO; None per la cella vuota. Il giorno viene sempre prima del mese."""
    value = value.strip()
    if not value:
        return None
    if match := ISO_DATE_PATTERN.fullmatch(value):
        year, month, day = (int(part) for part in match.groups())
    elif match := DATE_PATTERN.fullmatch(value):
        day, month, year = int(match[1]), int(match[3]), int(match[4]) + (2000 if len(match[4]) == 2 else 0)
    else:
        raise CellError("Data non valida. Scrivere giorno.mese.anno, per esempio 16.7.2026.")
    try:
        result = date(year, month, day)
    except ValueError:
        raise CellError("Data inesistente. Scrivere giorno.mese.anno, per esempio 16.7.2026.") from None
    if year not in DATE_YEARS:
        raise CellError(f"L'anno deve essere fra {DATE_YEARS.start} e {DATE_YEARS.stop - 1}.")
    return result


def format_date(value: date) -> str:
    """Data in italiano nel formato g.m.aaaa, senza zeri iniziali (20.1.2027): dd/mm/yyyy è ambiguo."""
    return f"{value.day}.{value.month}.{value.year}"


def format_grade(base: Decimal, modifier: str) -> str:
    return format_decimal(base) + modifier


def format_flag(value: bool) -> str:
    return "sì" if value else "no"
