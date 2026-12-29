"""Formule: colonne calcolate e filtri delle viste, come alberi di valutazione tipizzati.

Una formula è un albero memorizzato nella configurazione della colonna (`config["formula"]`) o nel
filtro di una vista (`table_views.row_filter`), con questi nodi:

    {"col": id della colonna}      valore di una colonna della stessa riga
    {"num": "7.5"}                 numero decimale
    {"bool": true}                 sì o no
    {"text": "B"}                  testo
    {"fn": chiave, "args": [...]}  funzione del catalogo

Ogni nodo ha un tipo: numero (voto, numero), sì/no (flag, DSA, DIS), testo (testo, codice,
anagrafica) o data (soltanto colonne, per «È vuoto», «Testo» e «Concatena»). Il catalogo dichiara il tipo degli argomenti e del risultato, e la validazione li
controlla. I riferimenti alle colonne sono identificativi, così rinominare una colonna non cambia le
formule, e possono indicare una colonna di un'altra prova dello stesso corso: vale quella della riga con
la stessa matricola, vuota se la riga non c'è (Links). Il calcolo avviene sul server a ogni lettura, con frazioni esatte (7+ vale esattamente 22/3),
e i risultati non si memorizzano. Un valore vuoto rende vuoto il risultato di qualunque funzione che
lo riceve, salvo «È vuoto» e «Testo», che ne fa il testo vuoto, e «Se» valuta soltanto il ramo scelto; anche la divisione per zero dà un risultato vuoto (in futuro potrebbe
diventare un valore «errore» distinto). Un filtro mostra una riga soltanto se la formula dà sì."""
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

from gradient.cells import BUILTIN_KINDS, GRADE_DECIMALS, VOID_MODIFIERS, CellError, GradeScale, format_date, format_grade, parse_decimal

NUMBER, BOOLEAN, TEXT, DATE = "number", "boolean", "text", "date"
ANY, SAME = "any", "same"  # nei parametri: qualunque tipo; lo stesso tipo del risultato
TYPES = (NUMBER, BOOLEAN, TEXT, DATE)
COLUMN_TYPES = {
    "grade": NUMBER, "number": NUMBER,
    "flag": BOOLEAN, "dsa": BOOLEAN, "dis": BOOLEAN,
    "text": TEXT, "code": TEXT, "matricola": TEXT, "last_name": TEXT, "first_name": TEXT, "email": TEXT,
    "date": DATE,
}
# Tipi di colonna che possono essere calcolati, con il tipo della formula.
COMPUTED_KINDS = {"grade": NUMBER, "number": NUMBER, "flag": BOOLEAN, "text": TEXT, "code": TEXT}

# Valore nei calcoli dei modificatori dei voti; per ora fisso per tutte le colonne voto.
MODIFIER_VALUES = {"": Fraction(0), "+": Fraction(1, 3), "-": Fraction(-1, 3), "L": Fraction(0)}
MAX_NODES = 200
MAX_DEPTH = 30
MAX_ROUND_DECIMALS = 6
MAX_TEXT = 200
DISPLAY_DECIMALS = 2
VALUE_DECIMALS = 12


@dataclass(frozen=True)
class Grade:
    """Voto con un modificatore o uno stato, che si conserva intero dove una formula copia o sceglie un
    valore (colonna da sola, «Se», «Primo non vuoto») e diventa un numero, o vuoto, dove si calcola. Un
    voto senza modificatore è già il suo numero."""
    base: Decimal | None
    modifier: str = ""
    state: str | None = None

    def number(self) -> Fraction | None:
        if self.base is None or self.modifier in VOID_MODIFIERS:
            return None  # stato, voto rifiutato o congelato
        return Fraction(self.base) + MODIFIER_VALUES.get(self.modifier, Fraction(0))


def numeric(value):
    """Valore nei calcoli: un voto vale il suo numero, gli altri valori restano come sono."""
    return value.number() if isinstance(value, Grade) else value


@dataclass(frozen=True)
class FormulaFunction:
    key: str
    label: str
    description: str
    min_args: int
    max_args: int | None  # None: quanti se ne vuole
    arg_types: tuple[str, ...]  # uno per argomento; con max_args None un solo tipo per tutti
    result: str
    arg_labels: tuple[str, ...] = ()

    def arg_type(self, index: int) -> str:
        return self.arg_types[0] if self.max_args is None else self.arg_types[index]


def compare(key: str, label: str, description: str) -> FormulaFunction:
    return FormulaFunction(key, label, description, 2, 2, (NUMBER, NUMBER), BOOLEAN)


FUNCTIONS = (
    FormulaFunction("sum", "Somma", "Somma dei valori.", 2, None, (NUMBER,), NUMBER),
    FormulaFunction("product", "Prodotto", "Prodotto dei valori.", 2, None, (NUMBER,), NUMBER),
    FormulaFunction("mean", "Media", "Media aritmetica dei valori.", 2, None, (NUMBER,), NUMBER),
    FormulaFunction("min", "Minimo", "Il più piccolo dei valori.", 2, None, (NUMBER,), NUMBER),
    FormulaFunction("max", "Massimo", "Il più grande dei valori.", 2, None, (NUMBER,), NUMBER),
    FormulaFunction("neg", "Opposto", "Il valore cambiato di segno: per sottrarre, sommare l'opposto.", 1, 1, (NUMBER,), NUMBER, ("valore",)),
    FormulaFunction("inv", "Reciproco", "1 diviso il valore: per dividere, moltiplicare per il reciproco. Il reciproco di zero è vuoto.", 1, 1, (NUMBER,), NUMBER, ("valore",)),
    FormulaFunction("round", "Arrotonda", "Arrotonda al numero di decimali indicato; da ,5 in su verso l'alto (lontano dallo zero per i negativi).", 2, 2, (NUMBER, NUMBER), NUMBER, ("valore", "decimali")),
    FormulaFunction("rescale", "Riscala", "Riporta il valore da una scala a un'altra: valore × a massimo / da massimo.", 3, 3, (NUMBER, NUMBER, NUMBER), NUMBER, ("valore", "da massimo", "a massimo")),
    compare("eq", "Uguale (=)", "Sì se i due numeri sono uguali."),
    compare("ne", "Diverso (≠)", "Sì se i due numeri sono diversi."),
    compare("lt", "Minore (<)", "Sì se il primo numero è minore del secondo."),
    compare("le", "Minore o uguale (≤)", "Sì se il primo numero è minore o uguale al secondo."),
    compare("gt", "Maggiore (>)", "Sì se il primo numero è maggiore del secondo."),
    compare("ge", "Maggiore o uguale (≥)", "Sì se il primo numero è maggiore o uguale al secondo."),
    FormulaFunction("text_eq", "Testo uguale", "Sì se i due testi sono uguali, senza distinguere maiuscole e minuscole né spazi ai bordi.", 2, 2, (TEXT, TEXT), BOOLEAN),
    FormulaFunction("contains", "Contiene", "Sì se il primo testo contiene il secondo, senza distinguere maiuscole e minuscole.", 2, 2, (TEXT, TEXT), BOOLEAN, ("testo", "cerca")),
    FormulaFunction("and", "E", "Sì se tutte le condizioni sono sì.", 2, None, (BOOLEAN,), BOOLEAN),
    FormulaFunction("or", "O", "Sì se almeno una condizione è sì.", 2, None, (BOOLEAN,), BOOLEAN),
    FormulaFunction("not", "Non", "Sì se la condizione è no, e viceversa.", 1, 1, (BOOLEAN,), BOOLEAN, ("condizione",)),
    FormulaFunction("is_empty", "È vuoto", "Sì se il valore è vuoto, o è uno stato o un voto rifiutato o congelato. È l'unica funzione che non dà mai un risultato vuoto.", 1, 1, (ANY,), BOOLEAN, ("valore",)),
    FormulaFunction("text", "Testo", "Il valore come testo: una colonna come appare nella tabella (28+, 30L, ritirato, sì), "
                    "un numero calcolato con il punto decimale e al massimo quattro decimali (per meno decimali, arrotondarlo prima). "
                    "Un valore vuoto dà il testo vuoto.", 1, 1, (ANY,), TEXT, ("valore",)),
    FormulaFunction("concat", "Concatena", "Unisce i valori in un testo, ciascuno convertito come in «Testo». Un valore vuoto rende vuoto "
                    "il risultato: per evitarlo, applicare «Testo» al valore. Il separatore scelto nell'editor si inserisce come testo fra i valori.",
                    2, None, (ANY,), TEXT),
    FormulaFunction("first", "Primo non vuoto", "Il primo dei valori che non è vuoto, nell'ordine indicato: un voto resta intero, con modificatore. "
                    "Stati, voti rifiutati e congelati valgono come vuoti e si saltano.", 2, None, (SAME,), SAME),
    FormulaFunction("if", "Se", "Il secondo valore se la condizione è sì, il terzo se è no.", 3, 3, (BOOLEAN, SAME, SAME), SAME, ("condizione", "allora", "altrimenti")),
)
CATALOG = {function.key: function for function in FUNCTIONS}


class FormulaError(ValueError):
    pass


# Conversione fra la lista piatta del contratto GraphQL e l'albero memorizzato.

@dataclass
class FlatNode:
    column: str | None = None
    number: str | None = None
    function: str | None = None
    args: tuple[int, ...] = ()
    boolean: bool | None = None
    text: str | None = None


def from_flat(root: int, nodes: list[FlatNode]) -> dict:
    """Albero da una lista di nodi in cui gli argomenti sono indici; ogni nodo è usato una volta."""
    if len(nodes) > MAX_NODES:
        raise FormulaError(f"La formula può avere al massimo {MAX_NODES} elementi.")
    used: set[int] = set()

    def build(index: int, depth: int) -> dict:
        if not 0 <= index < len(nodes):
            raise FormulaError("Elemento della formula inesistente.")
        if index in used:
            raise FormulaError("Un elemento della formula è usato due volte.")
        if depth > MAX_DEPTH:
            raise FormulaError(f"La formula può avere al massimo {MAX_DEPTH} livelli.")
        used.add(index)
        node = nodes[index]
        if sum(value is not None for value in (node.column, node.number, node.function, node.boolean, node.text)) != 1:
            raise FormulaError("Ogni elemento della formula deve essere una colonna, un valore o una funzione.")
        if node.column is not None:
            return {"col": node.column}
        if node.number is not None:
            return {"num": node.number}
        if node.boolean is not None:
            return {"bool": node.boolean}
        if node.text is not None:
            return {"text": node.text}
        return {"fn": node.function, "args": [build(arg, depth + 1) for arg in node.args]}

    tree = build(root, 0)
    if len(used) != len(nodes):
        raise FormulaError("La formula contiene elementi non collegati.")
    return tree


def to_flat(tree: dict) -> tuple[int, list[FlatNode]]:
    nodes: list[FlatNode] = []

    def add(node: dict) -> int:
        index = len(nodes)
        nodes.append(FlatNode())
        if "col" in node:
            nodes[index] = FlatNode(column=node["col"])
        elif "num" in node:
            nodes[index] = FlatNode(number=node["num"])
        elif "bool" in node:
            nodes[index] = FlatNode(boolean=node["bool"])
        elif "text" in node:
            nodes[index] = FlatNode(text=node["text"])
        else:
            nodes[index] = FlatNode(function=node["fn"], args=tuple(add(arg) for arg in node["args"]))
        return index

    return add(tree), nodes


# Validazione.

def references(tree: dict) -> set[str]:
    """Colonne usate dalla formula."""
    if "col" in tree:
        return {tree["col"]}
    return set().union(*(references(arg) for arg in tree.get("args", [])))


def formula_of(column) -> dict | None:
    return (column.config or {}).get("formula") if column.config else None


TYPE_NAMES = {NUMBER: "un numero", BOOLEAN: "un sì/no", TEXT: "un testo", DATE: "una data"}


def validate(tree: dict, column_id: str | None, columns: list, expected: str) -> dict:
    """Controlla l'albero rispetto alle colonne della tabella e al tipo atteso del risultato, e lo
    restituisce normalizzato (numeri in forma canonica). column_id è la colonna della formula (None
    se nuova, o per un filtro). columns comprende le colonne delle altre prove del corso che si possono
    usare, così anche i cicli che passano da un'altra prova si riconoscono."""
    by_id = {column.id: column for column in columns}

    def check(node: dict, wanted: str) -> tuple[dict, str]:
        """wanted: tipo atteso (ANY se qualunque). Restituisce il nodo normalizzato e il suo tipo."""
        if "col" in node:
            column = by_id.get(node["col"])
            if column is None:
                raise FormulaError("La formula usa una colonna che non esiste o non è accessibile.")
            if column.id == column_id:
                raise FormulaError("Una colonna calcolata non può usare sé stessa.")
            kind = COLUMN_TYPES.get(column.kind)
            if kind is None:
                raise FormulaError(f"La colonna «{column.name}» non si può usare nelle formule.")
            if wanted not in (ANY, kind):
                raise FormulaError(f"La colonna «{column.name}» contiene {TYPE_NAMES[kind]}: qui serve {TYPE_NAMES[wanted]}.")
            normalized, found = {"col": column.id}, kind
        elif "num" in node:
            try:
                number = parse_decimal(str(node["num"]), "Il numero")
            except CellError as error:
                raise FormulaError(str(error)) from None
            normalized, found = {"num": str(number)}, NUMBER
        elif "bool" in node:
            if not isinstance(node["bool"], bool):
                raise FormulaError("Valore sì/no non valido.")
            normalized, found = {"bool": node["bool"]}, BOOLEAN
        elif "text" in node:
            # Gli spazi si conservano: un testo fatto di un solo spazio separa i valori di «Concatena».
            value = str(node["text"])
            if not value or len(value) > MAX_TEXT:
                raise FormulaError(f"I testi nelle formule devono avere da 1 a {MAX_TEXT} caratteri.")
            normalized, found = {"text": value}, TEXT
        else:
            normalized, found = check_function(node, wanted)
        if wanted not in (ANY, found):
            raise FormulaError(f"Qui serve {TYPE_NAMES[wanted]}, non {TYPE_NAMES[found]}.")
        return normalized, found

    def check_function(node: dict, wanted: str) -> tuple[dict, str]:
        function = CATALOG.get(node.get("fn"))
        if function is None:
            raise FormulaError("Funzione sconosciuta nella formula.")
        args = node.get("args") or []
        if len(args) < function.min_args or (function.max_args is not None and len(args) > function.max_args):
            raise FormulaError(f"{function.label}: numero di argomenti non valido.")
        same = wanted if function.result == SAME else None
        checked = []
        for index, arg in enumerate(args):
            kind = function.arg_type(index)
            if kind == SAME:
                # Il tipo comune degli argomenti «same» è quello atteso dal risultato o, se qualunque, quello del primo.
                normalized, found = check(arg, same or ANY)
                same = same if same not in (None, ANY) else found
            else:
                normalized, found = check(arg, kind)
            checked.append(normalized)
        if function.key == "round":
            decimals = checked[1]
            if "num" not in decimals or Decimal(decimals["num"]) != Decimal(decimals["num"]).to_integral_value() \
                    or not 0 <= int(Decimal(decimals["num"])) <= MAX_ROUND_DECIMALS:
                raise FormulaError(f"Arrotonda: i decimali devono essere un numero intero da 0 a {MAX_ROUND_DECIMALS}.")
            checked[1] = {"num": str(int(Decimal(decimals["num"])))}
        result = same if function.result == SAME else function.result
        return {"fn": function.key, "args": checked}, result

    tree, _ = check(tree, expected)
    # Cicli: la nuova formula insieme a quelle delle altre colonne calcolate.
    if column_id is not None:
        graph = {column.id: references(formula) for column in columns if (formula := formula_of(column)) and column.id != column_id}
        graph[column_id] = references(tree)
        if column_id in reachable(graph, references(tree)):
            raise FormulaError("La formula forma un ciclo: usa una colonna che dipende da questa.")
    return tree


def reachable(graph: dict[str, set[str]], start: set[str]) -> set[str]:
    seen: set[str] = set()
    stack = list(start)
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(graph.get(current, ()))
    return seen


def dependents(column_id: str, columns: list) -> list:
    """Colonne calcolate che usano direttamente la colonna."""
    return [column for column in columns if (formula := formula_of(column)) and column_id in references(formula)]


def passed_scale(tree: dict, columns: dict) -> tuple[list[str], list[tuple[str, str]]]:
    """Modificatori e stati che possono comparire nel risultato, perché la formula copia o sceglie voti
    interi: quelli delle colonne voto di provenienza, anche attraverso altre colonne calcolate."""
    modifiers, states = [], []

    def visit(node: dict, seen: frozenset):
        if "col" in node:
            column = columns.get(node["col"])
            if column is None or column.kind != "grade" or column.id in seen:
                return
            if formula := formula_of(column):
                visit(formula, seen | {column.id})
                return
            scale = GradeScale.from_json(column.config)
            modifiers.extend(item for item in scale.modifiers if item not in modifiers)
            known = {word for word, _ in states}
            states.extend(item for item in scale.states if item[0] not in known)
        elif node.get("fn") in ("if", "first"):
            for arg in node["args"][1 if node["fn"] == "if" else 0:]:
                visit(arg, seen)

    visit(tree, frozenset())
    return modifiers, states


# Calcolo.

def cell_value(column, cell, row):
    """Valore di una colonna non calcolata nella riga (None se vuoto); un voto con modificatore o stato
    resta intero (Grade)."""
    if column.kind in BUILTIN_KINDS:
        if row is None:
            return None
        value = getattr(row, column.kind)
        if column.kind in ("dsa", "dis"):
            return bool(value)  # vuoto significa no
        return value.strip() or None if isinstance(value, str) else None
    if cell is None:
        return None
    if column.kind == "flag":
        return cell.flag
    if column.kind in ("text", "code"):
        return cell.text_value or None
    if column.kind == "date":
        return date.fromisoformat(cell.text_value) if cell.text_value else None
    if cell.grade_base is None:
        return Grade(None, state=cell.text_value) if cell.text_value else None
    return Grade(cell.grade_base, cell.grade_modifier) if cell.grade_modifier else Fraction(cell.grade_base)


def round_half_up(value: Fraction, decimals: int) -> Fraction:
    scale = 10 ** decimals
    scaled = abs(value) * scale
    whole = scaled.numerator // scaled.denominator
    if scaled - whole >= Fraction(1, 2):
        whole += 1
    return Fraction(whole if value >= 0 else -whole, scale)


def fold(text: str) -> str:
    return text.strip().casefold()


def to_text(value) -> str | None:
    """Testo di un valore calcolato: sì/no, data (16.7.2026), numero con il punto e al massimo quattro decimali."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "sì" if value else "no"
    if isinstance(value, date):
        return format_date(value)
    if isinstance(value, Grade):
        return value.state or plain(value.base) + value.modifier
    return plain(to_decimal(value, GRADE_DECIMALS))


def cell_text(column, cell, row) -> str | None:
    """Testo di una colonna non calcolata come appare nella tabella, ma con il punto decimale:
    28+, 30L, 22R, uno stato con la parola, sì/no (DSA e DIS vuoti valgono no); None se vuota."""
    if column.kind in BUILTIN_KINDS or column.kind == "date" or cell is None:
        return to_text(cell_value(column, cell, row))
    if cell.grade_base is not None:
        return plain(cell.grade_base) + (cell.grade_modifier or "")
    if cell.text_value is not None:  # testo, codice o stato di una colonna voto
        return cell.text_value or None
    return to_text(cell.flag)


def text_args(tree: dict, value_of, text_of) -> list[str | None]:
    """Argomenti di «Testo» e «Concatena»: una colonna con il testo della tabella, il resto convertito."""
    return [text_of(arg["col"]) if "col" in arg else to_text(evaluate(arg, value_of, text_of)) for arg in tree["args"]]


def evaluate(tree: dict, value_of, text_of=None):
    """value_of(column_id) restituisce il valore di una colonna nella riga (None se vuoto), text_of il
    suo testo come appare nella tabella (in mancanza, il valore convertito). Il risultato può essere un
    voto intero (Grade); le funzioni che calcolano ne usano il numero."""
    text_of = text_of or (lambda column_id: to_text(value_of(column_id)))
    if "col" in tree:
        return value_of(tree["col"])
    if "num" in tree:
        return Fraction(Decimal(tree["num"]))
    if "bool" in tree:
        return tree["bool"]
    if "text" in tree:
        return tree["text"]
    if tree["fn"] == "is_empty":
        return numeric(evaluate(tree["args"][0], value_of, text_of)) is None
    if tree["fn"] == "if":
        # Si valuta soltanto il ramo scelto: così Se(È vuoto(x); …; …) può gestire i valori vuoti.
        condition = evaluate(tree["args"][0], value_of, text_of)
        return None if condition is None else evaluate(tree["args"][1 if condition else 2], value_of, text_of)
    if tree["fn"] == "first":
        values = (evaluate(arg, value_of, text_of) for arg in tree["args"])
        return next((value for value in values if numeric(value) is not None), None)
    if tree["fn"] == "text":
        return text_args(tree, value_of, text_of)[0] or ""
    if tree["fn"] == "concat":
        parts = text_args(tree, value_of, text_of)
        return None if any(part is None for part in parts) else "".join(parts)
    args = [numeric(evaluate(arg, value_of, text_of)) for arg in tree["args"]]
    if any(arg is None for arg in args):
        return None
    match tree["fn"]:
        case "sum":
            return sum(args, Fraction(0))
        case "product":
            result = Fraction(1)
            for arg in args:
                result *= arg
            return result
        case "mean":
            return sum(args, Fraction(0)) / len(args)
        case "min":
            return min(args)
        case "max":
            return max(args)
        case "neg":
            return -args[0]
        case "inv":
            return None if args[0] == 0 else 1 / args[0]
        case "round":
            return round_half_up(args[0], int(args[1]))
        case "rescale":
            return None if args[1] == 0 else args[0] * args[2] / args[1]
        case "eq":
            return args[0] == args[1]
        case "ne":
            return args[0] != args[1]
        case "lt":
            return args[0] < args[1]
        case "le":
            return args[0] <= args[1]
        case "gt":
            return args[0] > args[1]
        case "ge":
            return args[0] >= args[1]
        case "text_eq":
            return fold(args[0]) == fold(args[1])
        case "contains":
            return fold(args[1]) in fold(args[0])
        case "and":
            return all(args)
        case "or":
            return any(args)
        case "not":
            return not args[0]
    raise FormulaError("Funzione sconosciuta nella formula.")


class RowContext:
    """Valori delle colonne in una riga, con le colonne calcolate valutate una volta sola."""

    def __init__(self, columns: list, cells: list, row=None, extra: dict[str, dict] | None = None, links: "Links | None" = None):
        self.links = links
        self.by_id = {column.id: column for column in columns}
        self.cells = {cell.column_id: cell for cell in cells}
        self.row = row
        self.formulas = {column.id: formula for column in columns if (formula := formula_of(column))}
        self.formulas.update(extra or {})
        self.results: dict = {}

    def value(self, column_id: str):
        if column_id in self.formulas:
            if column_id not in self.results:
                self.results[column_id] = None  # protezione da cicli, che la validazione già esclude
                result = evaluate(self.formulas[column_id], self.value, self.text)
                column = self.by_id.get(column_id)
                if column is not None and column.kind == "number":
                    result = numeric(result)  # una colonna numero non ha modificatori
                # Un testo vuoto calcolato è una cella vuota, come per le celle di testo inserite.
                self.results[column_id] = None if result == "" else result
            return self.results[column_id]
        column = self.by_id.get(column_id)
        if column is None:
            other = self.linked(column_id)
            return None if other is None else other.value(column_id)
        return cell_value(column, self.cells.get(column_id), self.row)

    def linked(self, column_id: str) -> "RowContext | None":
        """Riga dello stesso studente nella prova della colonna."""
        return self.links.context(column_id, self.row) if self.links is not None and self.row is not None else None

    def text(self, column_id: str) -> str | None:
        if column_id in self.formulas:
            return to_text(self.value(column_id))
        column = self.by_id.get(column_id)
        if column is None:
            other = self.linked(column_id)
            return None if other is None else other.text(column_id)
        return cell_text(column, self.cells.get(column_id), self.row)


class Links:
    """Dati delle altre prove usate dalle formule: per ogni prova le colonne e le righe con le loro
    celle. Le righe si collegano per matricola; quelle senza matricola non si collegano."""

    def __init__(self, tables: dict[str, tuple[list, list[tuple[object, list]]]]):
        self.columns = {table_id: columns for table_id, (columns, _) in tables.items()}
        self.owner = {column.id: table_id for table_id, columns in self.columns.items() for column in columns}
        self.rows = {(table_id, row.matricola): (row, cells) for table_id, (_, pairs) in tables.items() for row, cells in pairs if row.matricola}
        self.contexts: dict[tuple[str, str], RowContext] = {}

    def context(self, column_id: str, row) -> RowContext | None:
        key = (self.owner.get(column_id), row.matricola)
        if key not in self.rows:
            return None
        if key not in self.contexts:
            other, cells = self.rows[key]
            self.contexts[key] = RowContext(self.columns[key[0]], cells, other, links=self)
        return self.contexts[key]


def linked_tables(columns: list, course_columns: list, trees: list[dict]) -> set[str]:
    """Prove da leggere per valutare le formule di columns (le colonne di una prova) e trees: quelle
    delle colonne esterne usate, anche attraverso le formule di altre prove."""
    own, by_id = {column.id for column in columns}, {column.id: column for column in course_columns}
    formulas = [formula for column in columns if (formula := formula_of(column))] + trees
    pending = set().union(*(references(tree) for tree in formulas)) - own
    tables, seen = set(), set()
    while pending:
        column = by_id.get(pending.pop())
        if column is None or column.id in seen:
            continue
        seen.add(column.id)
        tables.add(column.table_id)
        if formula := formula_of(column):
            pending |= references(formula) - seen
    return tables


def row_values(columns: list, cells: list, row=None, extra: dict[str, dict] | None = None, links: Links | None = None) -> dict:
    """Valori delle colonne calcolate in una riga (soltanto quelli non vuoti); extra aggiunge formule
    provvisorie con un proprio identificativo, per l'anteprima."""
    context = RowContext(columns, cells, row, extra, links)
    for column_id in context.formulas:
        context.value(column_id)
    return {column_id: value for column_id, value in context.results.items() if value is not None}


def matches(tree: dict, columns: list, cells: list, row, links: Links | None = None) -> bool:
    """Una riga soddisfa il filtro soltanto se la formula dà sì: vuoto e no la escludono."""
    context = RowContext(columns, cells, row, links=links)
    return evaluate(tree, context.value, context.text) is True


def to_decimal(value: Fraction, decimals: int) -> Decimal:
    rounded = round_half_up(value, decimals)
    try:
        return (Decimal(rounded.numerator) / Decimal(rounded.denominator)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return Decimal(0)


def plain(number: Decimal) -> str:
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def value_text(value: Fraction) -> str:
    """Valore inviato al client (punto decimale), con molte cifre per ordinamento e colori."""
    return plain(to_decimal(value, VALUE_DECIMALS))


def display_text(value) -> str:
    """Valore mostrato: voti interi come nella griglia (30L), numeri con al massimo due decimali e la virgola, sì/no, testo."""
    if isinstance(value, bool):
        return "sì" if value else "no"
    if isinstance(value, str):
        return value
    if isinstance(value, date):
        return format_date(value)
    if isinstance(value, Grade):
        return value.state or format_grade(value.base, value.modifier)
    return plain(to_decimal(value, DISPLAY_DECIMALS)).replace(".", ",")
