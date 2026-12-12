"""Colonne calcolate: alberi di valutazione, validazione e calcolo.

Una formula è un albero memorizzato nella configurazione della colonna (`config["formula"]`), con
tre tipi di nodo:

    {"col": id della colonna}   valore di una colonna voto o numero della stessa riga
    {"num": "7.5"}              numero decimale
    {"fn": chiave, "args": [...]} funzione del catalogo

I riferimenti alle colonne sono identificativi, così rinominare una colonna non cambia le formule.
Il calcolo avviene sul server a ogni lettura, con frazioni esatte (7+ vale esattamente 22/3), e i
risultati non si memorizzano. Un valore mancante rende mancante il risultato di qualunque funzione
che lo riceve; anche la divisione per zero dà un risultato mancante (in futuro potrebbe diventare
un valore «errore» distinto)."""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

from gradient.cells import NUMBER_KINDS, parse_decimal, CellError

# Valore nei calcoli dei modificatori dei voti; per ora fisso per tutte le colonne voto.
MODIFIER_VALUES = {"": Fraction(0), "+": Fraction(1, 3), "-": Fraction(-1, 3), "L": Fraction(0)}
MAX_NODES = 200
MAX_DEPTH = 30
MAX_ROUND_DECIMALS = 6
DISPLAY_DECIMALS = 2
VALUE_DECIMALS = 12


@dataclass(frozen=True)
class FormulaFunction:
    key: str
    label: str
    description: str
    min_args: int
    max_args: int | None  # None: quanti se ne vuole
    arg_labels: tuple[str, ...] = ()


FUNCTIONS = (
    FormulaFunction("sum", "Somma", "Somma dei valori.", 2, None),
    FormulaFunction("product", "Prodotto", "Prodotto dei valori.", 2, None),
    FormulaFunction("mean", "Media", "Media aritmetica dei valori.", 2, None),
    FormulaFunction("min", "Minimo", "Il più piccolo dei valori.", 2, None),
    FormulaFunction("max", "Massimo", "Il più grande dei valori.", 2, None),
    FormulaFunction("neg", "Opposto", "Il valore cambiato di segno: per sottrarre, sommare l'opposto.", 1, 1, ("valore",)),
    FormulaFunction("inv", "Reciproco", "1 diviso il valore: per dividere, moltiplicare per il reciproco. Il reciproco di zero è vuoto.", 1, 1, ("valore",)),
    FormulaFunction("round", "Arrotonda", "Arrotonda al numero di decimali indicato; da ,5 in su verso l'alto (lontano dallo zero per i negativi).", 2, 2, ("valore", "decimali")),
    FormulaFunction("rescale", "Riscala", "Riporta il valore da una scala a un'altra: valore × a massimo / da massimo.", 3, 3, ("valore", "da massimo", "a massimo")),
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
        if sum(value is not None for value in (node.column, node.number, node.function)) != 1:
            raise FormulaError("Ogni elemento della formula deve essere una colonna, un numero o una funzione.")
        if node.column is not None:
            return {"col": node.column}
        if node.number is not None:
            return {"num": node.number}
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


def validate(tree: dict, column_id: str | None, columns: list, names: dict[str, str] | None = None) -> dict:
    """Controlla l'albero rispetto alle colonne della tabella e lo restituisce normalizzato
    (numeri in forma canonica). column_id è la colonna della formula (None se nuova)."""
    by_id = {column.id: column for column in columns}

    def check(node: dict) -> dict:
        if "col" in node:
            column = by_id.get(node["col"])
            if column is None:
                raise FormulaError("La formula usa una colonna che non appartiene alla tabella.")
            if column.kind not in NUMBER_KINDS:
                raise FormulaError(f"La colonna «{column.name}» non è un voto né un numero.")
            if column.id == column_id:
                raise FormulaError("Una colonna calcolata non può usare sé stessa.")
            return {"col": column.id}
        if "num" in node:
            try:
                number = parse_decimal(str(node["num"]), "Il numero")
            except CellError as error:
                raise FormulaError(str(error)) from None
            return {"num": str(number)}
        function = CATALOG.get(node.get("fn"))
        if function is None:
            raise FormulaError("Funzione sconosciuta nella formula.")
        args = node.get("args") or []
        if len(args) < function.min_args or (function.max_args is not None and len(args) > function.max_args):
            raise FormulaError(f"{function.label}: numero di argomenti non valido.")
        checked = [check(arg) for arg in args]
        if function.key == "round":
            decimals = checked[1]
            if "num" not in decimals or Decimal(decimals["num"]) != Decimal(decimals["num"]).to_integral_value() \
                    or not 0 <= int(Decimal(decimals["num"])) <= MAX_ROUND_DECIMALS:
                raise FormulaError(f"Arrotonda: i decimali devono essere un numero intero da 0 a {MAX_ROUND_DECIMALS}.")
            checked[1] = {"num": str(int(Decimal(decimals["num"])))}
        return {"fn": function.key, "args": checked}

    tree = check(tree)
    # Cicli: la nuova formula insieme a quelle delle altre colonne calcolate.
    graph = {column.id: references(formula) for column in columns if (formula := formula_of(column)) and column.id != column_id}
    if column_id is not None:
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


# Calcolo.

def cell_value(cell) -> Fraction | None:
    """Valore nei calcoli di una cella voto o numero (None se vuota)."""
    if cell is None or cell.grade_base is None:
        return None
    return Fraction(cell.grade_base) + MODIFIER_VALUES.get(cell.grade_modifier or "", Fraction(0))


def round_half_up(value: Fraction, decimals: int) -> Fraction:
    scale = 10 ** decimals
    scaled = abs(value) * scale
    whole = scaled.numerator // scaled.denominator
    if scaled - whole >= Fraction(1, 2):
        whole += 1
    return Fraction(whole if value >= 0 else -whole, scale)


def evaluate(tree: dict, value_of) -> Fraction | None:
    """value_of(column_id) restituisce il valore di una colonna nella riga (None se vuoto)."""
    if "col" in tree:
        return value_of(tree["col"])
    if "num" in tree:
        return Fraction(Decimal(tree["num"]))
    args = [evaluate(arg, value_of) for arg in tree["args"]]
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
    raise FormulaError("Funzione sconosciuta nella formula.")


def row_values(columns: list, cells: list) -> dict[str, Fraction]:
    """Valori delle colonne calcolate in una riga (soltanto quelli non vuoti)."""
    by_column = {cell.column_id: cell for cell in cells}
    formulas = {column.id: formula for column in columns if (formula := formula_of(column))}
    results: dict[str, Fraction | None] = {}

    def value_of(column_id: str) -> Fraction | None:
        if column_id in formulas:
            if column_id not in results:
                results[column_id] = None  # protezione da cicli, che la validazione già esclude
                results[column_id] = evaluate(formulas[column_id], value_of)
            return results[column_id]
        return cell_value(by_column.get(column_id))

    for column_id in formulas:
        value_of(column_id)
    return {column_id: value for column_id, value in results.items() if value is not None}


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


def display_text(value: Fraction) -> str:
    """Valore mostrato: al massimo due decimali, con la virgola. Soltanto visualizzazione."""
    return plain(to_decimal(value, DISPLAY_DECIMALS)).replace(".", ",")
