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
    grade_base: Decimal | None
    grade_modifier: str = ""


def col(column_id):
    return {"col": column_id}


def num(value):
    return {"num": value}


def fn(key, *args):
    return {"fn": key, "args": list(args)}


COLUMNS = [Column("a", "grade", "Es1"), Column("b", "number", "Es2"), Column("c", "grade", "Es3"), Column("t", "text", "Note")]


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
    assert formulas.validate(fn("sum", col("a"), num("1,50")), None, COLUMNS) == fn("sum", col("a"), num("1.50"))
    for tree, message in [
        (fn("sum", col("a")), "numero di argomenti"),
        (fn("neg", col("a"), col("b")), "numero di argomenti"),
        (fn("pow", col("a"), col("b")), "sconosciuta"),
        (fn("sum", col("a"), col("t")), "non è un voto"),
        (fn("sum", col("a"), col("zzz")), "non appartiene"),
        (fn("sum", col("a"), num("abc")), "numero valido"),
        (fn("round", col("a"), num("1.5")), "intero"),
        (fn("round", col("a"), col("b")), "intero"),
    ]:
        with pytest.raises(FormulaError, match=message):
            formulas.validate(tree, None, COLUMNS)
    with pytest.raises(FormulaError, match="sé stessa"):
        formulas.validate(fn("sum", col("a"), col("c")), "c", COLUMNS)
    # Ciclo: q usa p; p non può usare q.
    columns = COLUMNS + [Column("p", "number", "P", {"formula": fn("sum", col("a"), num("1"))}),
                         Column("q", "number", "Q", {"formula": fn("sum", col("p"), num("1"))})]
    with pytest.raises(FormulaError, match="ciclo"):
        formulas.validate(fn("sum", col("q"), num("1")), "p", columns)
    assert [column.id for column in formulas.dependents("p", columns)] == ["q"]


def test_flat_conversion():
    tree = fn("round", fn("sum", col("a"), col("b")), num("0"))
    root, nodes = formulas.to_flat(tree)
    assert formulas.from_flat(root, nodes) == tree
    with pytest.raises(FormulaError, match="due volte"):
        formulas.from_flat(0, [FlatNode(function="sum", args=(1, 1)), FlatNode(number="1")])
    with pytest.raises(FormulaError, match="non collegati"):
        formulas.from_flat(0, [FlatNode(number="1"), FlatNode(number="2")])
    with pytest.raises(FormulaError, match="una colonna, un numero o una funzione"):
        formulas.from_flat(0, [FlatNode(number="1", column="a")])
    with pytest.raises(FormulaError, match="inesistente"):
        formulas.from_flat(0, [FlatNode(function="neg", args=(5,))])
