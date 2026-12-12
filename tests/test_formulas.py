from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

import pytest

from gradient import formulas
from gradient.formulas import FlatNode, FormulaError


@dataclass
class Column:
    id: str
    kind: str
    name: str
    config: dict | None = None


@dataclass
class Cell:
    column_id: str
    grade_base: Decimal | None = None
    grade_modifier: str = ""
    flag: bool | None = None
    text_value: str | None = None


@dataclass
class Row:
    matricola: str | None = None
    last_name: str = ""
    first_name: str = ""
    email: str | None = None
    dsa: bool = False
    dis: bool = False


def col(column_id):
    return {"col": column_id}


def num(value):
    return {"num": value}


def fn(key, *args):
    return {"fn": key, "args": list(args)}


COLUMNS = [Column("a", "grade", "Es1"), Column("b", "number", "Es2"), Column("c", "grade", "Es3"), Column("t", "text", "Note"),
           Column("f", "flag", "Presente"), Column("g", "code", "Gruppo"), Column("m", "matricola", "Matricola"), Column("d", "dsa", "DSA")]


def values(cells, *computed):
    return formulas.row_values(COLUMNS + list(computed), cells)


def test_exact_arithmetic_with_modifiers():
    # 7+ vale 22/3 e 6- vale 17/3: la media è esattamente 6,5.
    mean = Column("m", "grade", "Media", {"formula": fn("mean", col("a"), col("c"))})
    result = values([Cell("a", Decimal(7), "+"), Cell("c", Decimal(6), "-")], mean)
    assert result == {"m": Fraction(13, 2)}
    # Un terzo per tre fa esattamente uno.
    third = Column("x", "number", "X", {"formula": fn("product", fn("inv", num("3")), num("3"))})
    assert values([], third) == {"x": Fraction(1)}
    assert formulas.display_text(Fraction(22, 3)) == "7,33" and formulas.value_text(Fraction(22, 3)) == "7.333333333333"
    assert formulas.display_text(Fraction(27)) == "27" and formulas.display_text(Fraction(-1, 2)) == "-0,5"
    # La lode non aggiunge nulla.
    total = Column("s", "grade", "Totale", {"formula": fn("sum", col("a"), num("0"))})
    assert values([Cell("a", Decimal(30), "L")], total) == {"s": Fraction(30)}


def test_missing_values_and_division_by_zero_give_empty():
    total = Column("s", "grade", "Totale", {"formula": fn("sum", col("a"), col("b"), col("c"))})
    assert values([Cell("a", Decimal(3)), Cell("b", Decimal(4))], total) == {}
    assert values([Cell("a", Decimal(3)), Cell("b", Decimal(4)), Cell("c", Decimal(0))], total) == {"s": Fraction(7)}
    ratio = Column("r", "number", "Rapporto", {"formula": fn("product", col("a"), fn("inv", col("b")))})
    assert values([Cell("a", Decimal(3)), Cell("b", Decimal(0))], ratio) == {}
    scaled = Column("k", "number", "Riscalato", {"formula": fn("rescale", col("a"), num("0"), num("30"))})
    assert values([Cell("a", Decimal(3))], scaled) == {}


def test_functions():
    def run(tree, cells=()):
        return values(list(cells), Column("z", "number", "Z", {"formula": tree})).get("z")
    assert run(fn("sum", num("1"), fn("neg", num("2.5")))) == Fraction(-3, 2)
    assert run(fn("min", num("4"), num("-1"), num("2"))) == -1 and run(fn("max", num("4"), num("-1"))) == 4
    assert run(fn("rescale", num("22"), num("33"), num("30"))) == 20
    assert run(fn("round", num("17.5"), num("0"))) == 18 and run(fn("round", num("-17.5"), num("0"))) == -18
    assert run(fn("round", num("17.49"), num("0"))) == 17 and run(fn("round", fn("inv", num("3")), num("2"))) == Fraction(33, 100)
    # Le colonne calcolate possono usarne altre.
    first = Column("p", "number", "P", {"formula": fn("sum", col("a"), num("1"))})
    second = Column("q", "number", "Q", {"formula": fn("product", col("p"), num("2"))})
    assert values([Cell("a", Decimal(4))], first, second) == {"p": 5, "q": 10}


def test_validation():
    N, B = formulas.NUMBER, formulas.BOOLEAN
    assert formulas.validate(fn("sum", col("a"), num("1,50")), None, COLUMNS, N) == fn("sum", col("a"), num("1.50"))
    assert formulas.validate(fn("and", col("f"), fn("text_eq", col("g"), {"text": " B "})), None, COLUMNS, B) == fn("and", col("f"), fn("text_eq", col("g"), {"text": "B"}))
    for tree, expected, message in [
        (fn("sum", col("a")), N, "numero di argomenti"),
        (fn("neg", col("a"), col("b")), N, "numero di argomenti"),
        (fn("pow", col("a"), col("b")), N, "sconosciuta"),
        (fn("sum", col("a"), col("t")), N, "«Note» contiene un testo: qui serve un numero"),
        (fn("sum", col("a"), col("zzz")), N, "non appartiene"),
        (fn("sum", col("a"), num("abc")), N, "numero valido"),
        (fn("round", col("a"), num("1.5")), N, "intero"),
        (fn("round", col("a"), col("b")), N, "intero"),
        (fn("lt", col("a"), num("18")), N, "serve un numero, non un sì/no"),
        (fn("sum", col("a"), num("1")), B, "serve un sì/no, non un numero"),
        (fn("and", col("f"), col("a")), B, "serve un sì/no"),
        (fn("if", col("f"), col("a"), col("t")), N, "«Note» contiene un testo: qui serve un numero"),
        (fn("if", col("f"), col("t"), col("g")), N, "serve un numero"),
        (fn("text_eq", col("g"), {"text": "  "}), B, "da 1"),
    ]:
        with pytest.raises(FormulaError, match=message):
            formulas.validate(tree, None, COLUMNS, expected)
    # «Se» prende il tipo dal contesto, «È vuoto» accetta qualunque tipo.
    formulas.validate(fn("is_empty", fn("if", col("f"), col("t"), col("g"))), None, COLUMNS, B)
    formulas.validate(fn("if", col("d"), col("a"), num("0")), None, COLUMNS, N)
    with pytest.raises(FormulaError, match="sé stessa"):
        formulas.validate(fn("sum", col("a"), col("c")), "c", COLUMNS, N)
    # Ciclo: q usa p; p non può usare q.
    columns = COLUMNS + [Column("p", "number", "P", {"formula": fn("sum", col("a"), num("1"))}),
                         Column("q", "number", "Q", {"formula": fn("sum", col("p"), num("1"))})]
    with pytest.raises(FormulaError, match="ciclo"):
        formulas.validate(fn("sum", col("q"), num("1")), "p", columns, formulas.NUMBER)
    assert [column.id for column in formulas.dependents("p", columns)] == ["q"]


def test_flat_conversion():
    tree = fn("round", fn("sum", col("a"), col("b")), num("0"))
    root, nodes = formulas.to_flat(tree)
    assert formulas.from_flat(root, nodes) == tree
    with pytest.raises(FormulaError, match="due volte"):
        formulas.from_flat(0, [FlatNode(function="sum", args=(1, 1)), FlatNode(number="1")])
    with pytest.raises(FormulaError, match="non collegati"):
        formulas.from_flat(0, [FlatNode(number="1"), FlatNode(number="2")])
    with pytest.raises(FormulaError, match="una colonna, un valore o una funzione"):
        formulas.from_flat(0, [FlatNode(number="1", column="a")])
    with pytest.raises(FormulaError, match="inesistente"):
        formulas.from_flat(0, [FlatNode(function="neg", args=(5,))])


def test_conditions_and_filters():
    row = Row(matricola="0123", last_name="Rossi", first_name="", dsa=True)
    cells = [Cell("a", Decimal(17), "+"), Cell("f", flag=True), Cell("g", text_value="b"), Cell("t", text_value="Ritirato a metà")]

    def run(tree, cells=cells, row=row):
        return values(cells, Column("z", "flag", "Z", {"formula": tree})).get("z") if row is None else \
            formulas.row_values(COLUMNS + [Column("z", "flag", "Z", {"formula": tree})], cells, row).get("z")
    assert run(fn("lt", col("a"), num("18"))) is True and run(fn("ge", col("a"), num("17.33"))) is True
    assert run(fn("and", col("f"), fn("text_eq", col("g"), {"text": "B"}))) is True
    assert run(fn("contains", col("t"), {"text": "RITIRATO"})) is True and run(fn("not", col("d"))) is False
    assert run(fn("text_eq", col("m"), {"text": "0123"})) is True
    # Il vuoto rende vuoti anche confronti ed E/O; «È vuoto» non è mai vuoto (il nome vuoto è un valore mancante).
    assert run(fn("lt", col("b"), num("18"))) is None and run(fn("or", col("f"), fn("lt", col("b"), num("1")))) is None
    assert run(fn("is_empty", col("b"))) is True and run(fn("is_empty", {"col": "a"})) is False
    number = formulas.row_values(COLUMNS + [Column("y", "number", "Y", {"formula": fn("if", col("f"), num("1"), num("0"))})], cells, row)
    assert number == {"y": 1}
    # «Se» valuta soltanto il ramo scelto, quindi può gestire i vuoti; E e O restano rigorosi.
    assert run(fn("if", fn("is_empty", col("b")), {"bool": True}, fn("lt", col("b"), num("18")))) is True
    assert run(fn("or", fn("is_empty", col("b")), fn("lt", col("b"), num("18")))) is None
    # Il filtro mostra soltanto le righe in cui la formula dà sì.
    tree = fn("lt", col("a"), num("18"))
    assert formulas.matches(tree, COLUMNS, cells, row) and not formulas.matches(tree, COLUMNS, [], row)
    assert formulas.display_text(True) == "sì" and formulas.display_text(False) == "no"
