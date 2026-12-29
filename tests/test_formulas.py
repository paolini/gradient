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


@pytest.mark.parametrize("modifier", ["R", "C"])
def test_refused_and_frozen_grades_count_as_empty(modifier):
    total = Column("s", "grade", "Totale", {"formula": fn("sum", col("a"), num("1"))})
    empty = Column("e", "flag", "Vuoto", {"formula": fn("is_empty", col("a"))})
    text = Column("x", "text", "Testo", {"formula": fn("text", col("a"))})
    assert values([Cell("a", Decimal(22), modifier)], total, empty, text) == {"e": True, "x": f"22{modifier}"}


def test_date_columns_in_formulas():
    day = Column("k", "date", "Data")
    empty = Column("e", "flag", "Vuoto", {"formula": fn("is_empty", col("k"))})
    label = Column("x", "text", "Etichetta", {"formula": fn("concat", col("t"), {"text": " "}, col("k"))})
    cells = [Cell("k", text_value="2026-07-16"), Cell("t", text_value="orale")]
    assert formulas.row_values(COLUMNS + [day, empty, label], cells) == {"e": False, "x": "orale 16.7.2026"}
    assert formulas.matches(fn("text_eq", fn("text", col("k")), {"text": "16.7.2026"}), COLUMNS + [day], cells, None)
    # Una data non è un testo né un numero.
    for tree, wanted in ((fn("text_eq", col("k"), {"text": "x"}), "boolean"), (fn("sum", col("k"), num("1")), "number")):
        with pytest.raises(FormulaError, match="una data"):
            formulas.validate(tree, None, COLUMNS + [day], wanted)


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
    assert formulas.validate(fn("and", col("f"), fn("text_eq", col("g"), {"text": " B "})), None, COLUMNS, B) == fn("and", col("f"), fn("text_eq", col("g"), {"text": " B "}))
    for tree, expected, message in [
        (fn("sum", col("a")), N, "numero di argomenti"),
        (fn("neg", col("a"), col("b")), N, "numero di argomenti"),
        (fn("pow", col("a"), col("b")), N, "sconosciuta"),
        (fn("sum", col("a"), col("t")), N, "«Note» contiene un testo: qui serve un numero"),
        (fn("sum", col("a"), col("zzz")), N, "non esiste o non è accessibile"),
        (fn("sum", col("a"), num("abc")), N, "numero valido"),
        (fn("round", col("a"), num("1.5")), N, "intero"),
        (fn("round", col("a"), col("b")), N, "intero"),
        (fn("lt", col("a"), num("18")), N, "serve un numero, non un sì/no"),
        (fn("sum", col("a"), num("1")), B, "serve un sì/no, non un numero"),
        (fn("and", col("f"), col("a")), B, "serve un sì/no"),
        (fn("if", col("f"), col("a"), col("t")), N, "«Note» contiene un testo: qui serve un numero"),
        (fn("if", col("f"), col("t"), col("g")), N, "serve un numero"),
        (fn("text_eq", col("g"), {"text": ""}), B, "da 1"),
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


def test_text_and_concat():
    def text(value):
        return {"text": value}

    cells = [Cell("a", Decimal("28"), "+"), Cell("b", Decimal("3.5000")), Cell("f", flag=True), Cell("g", text_value="AB-C"),
             Cell("c", text_value="ritirato")]
    row = Row(matricola="123", last_name="Rossi", first_name="Anna", dsa=False)
    label = Column("x", "text", "Etichetta", {"formula": fn("concat", col("a"), text(" "), col("b"), text("/"), col("f"), text(" "), col("g"), text(" "), col("d"))})
    # Ogni colonna entra come appare nella tabella, con il punto decimale; DSA vuoto vale no.
    assert formulas.row_values(COLUMNS + [label], cells, row)["x"] == "28+ 3.5/sì AB-C no"
    # Uno stato di una colonna voto vale vuoto nei calcoli, ma Testo ne dà la parola.
    state = Column("s", "text", "Stato", {"formula": fn("text", col("c"))})
    assert formulas.row_values(COLUMNS + [state], cells, row)["s"] == "ritirato"
    # Un vuoto rende vuota la concatenazione, salvo passare da Testo, che ne fa il testo vuoto.
    empty = Column("e", "text", "Vuota", {"formula": fn("concat", col("t"), text("-"), col("a"))})
    forced = Column("o", "code", "Forzata", {"formula": fn("concat", fn("text", col("t")), text("-"), col("a"))})
    result = formulas.row_values(COLUMNS + [empty, forced], cells, row)
    assert "e" not in result and result["o"] == "-28+"
    # Un numero calcolato ha al massimo quattro decimali; una colonna calcolata con il testo vuoto è vuota.
    third = Column("q", "text", "Terzo", {"formula": fn("text", fn("inv", num("3")))})
    blank = Column("z", "text", "Nulla", {"formula": fn("text", col("t"))})
    result = formulas.row_values(COLUMNS + [third, blank], cells, row)
    assert result["q"] == "0.3333" and "z" not in result
    # I testi conservano gli spazi, ma non possono essere vuoti; Testo accetta qualunque tipo.
    assert formulas.validate(fn("concat", col("a"), text(" "), col("f")), None, COLUMNS, formulas.TEXT)["args"][1] == {"text": " "}
    with pytest.raises(FormulaError):
        formulas.validate(fn("concat", col("a"), text("")), None, COLUMNS, formulas.TEXT)
    with pytest.raises(FormulaError):
        formulas.validate(fn("text", col("a")), None, COLUMNS, formulas.NUMBER)


def grade_column(column_id, name, tree):
    return Column(column_id, "grade", name, {"formula": tree})


@pytest.mark.parametrize("cell, display", [
    (Cell("a", Decimal(30), "L"), "30L"), (Cell("a", Decimal(7), "+"), "7+"), (Cell("a", Decimal(22), "R"), "22R"),
    (Cell("a", text_value="ritirato"), "ritirato"), (Cell("a", Decimal(25)), "25"),
])
def test_copied_grades_stay_whole(cell, display):
    copy = grade_column("x", "Copia", col("a"))
    chosen = grade_column("y", "Scelta", fn("if", {"bool": True}, col("x"), num("1")))
    result = values([cell], copy, chosen)
    assert formulas.display_text(result["x"]) == formulas.display_text(result["y"]) == display
    # Nei calcoli la copia vale quanto il voto di partenza; una colonna numero non riporta il modificatore.
    double = Column("z", "number", "Doppio", {"formula": fn("product", col("x"), num("2"))})
    direct = Column("w", "number", "Diretto", {"formula": fn("product", col("a"), num("2"))})
    number = Column("n", "number", "Numero", {"formula": col("a")})
    result = values([cell], copy, double, direct, number)
    assert result.get("z") == result.get("w") and not isinstance(result.get("n"), formulas.Grade)


def test_first_not_empty_skips_states_and_void_grades():
    first = grade_column("x", "Finale", fn("first", col("a"), col("c")))
    empty = Column("e", "flag", "Vuoto", {"formula": fn("is_empty", col("a"))})
    later = Cell("c", Decimal(30), "L")
    for cell in (Cell("a", Decimal(22), "R"), Cell("a", Decimal(17), "C"), Cell("a", text_value="ritirato")):
        result = values([cell, later], first, empty)
        assert formulas.display_text(result["x"]) == "30L" and result["e"] is True
        assert values([cell], first).get("x") is None
    assert formulas.display_text(values([Cell("a", Decimal(24)), later], first)["x"]) == "24"
    assert formulas.validate(fn("first", col("t"), col("g")), None, COLUMNS, formulas.TEXT)
    with pytest.raises(FormulaError):
        formulas.validate(fn("first", col("a"), col("t")), None, COLUMNS, formulas.NUMBER)


def test_passed_scale_follows_copies_but_not_calculations():
    a = Column("a", "grade", "A", {"modifiers": ["+", "L"], "states": [{"word": "ritirato", "abbreviation": "R"}]})
    c = Column("c", "grade", "C", {"modifiers": ["R"]})
    copy = grade_column("x", "Copia", col("a"))
    columns = {column.id: column for column in (a, c, copy)}
    modifiers, states = formulas.passed_scale(fn("first", col("x"), col("c")), columns)
    assert modifiers == ["+", "L", "R"] and [tuple(state) for state in states] == [("ritirato", "R")]
    assert formulas.passed_scale(fn("mean", col("a"), col("c")), columns) == ([], [])


def test_links_between_tables():
    # Prova 1: voto «p»; prova 2: voto «q» e «r», copia di «p»; prova 3: «s», il primo non vuoto fra «r» e «q».
    p, q = Column("p", "grade", "Voto"), Column("q", "grade", "Voto")
    r, s = grade_column("r", "Copia", col("p")), grade_column("s", "Finale", fn("first", col("r"), col("q")))
    for table_id, column in (("1", p), ("2", q), ("2", r), ("3", s)):
        column.table_id = table_id
    assert formulas.linked_tables([s], [p, q, r, s], []) == {"1", "2"}
    assert formulas.linked_tables([p], [p, q, r, s], []) == set()
    assert formulas.linked_tables([p], [p, q, r, s], [fn("is_empty", col("q"))]) == {"2"}
    links = formulas.Links({
        "1": ([p], [(Row("001"), [Cell("p", Decimal(30), "L")]), (Row(None), [Cell("p", Decimal(18))])]),
        "2": ([q, r], [(Row("001"), []), (Row("002"), [Cell("q", Decimal(21))])]),
    })

    def final(matricola):
        value = formulas.row_values([s], [], Row(matricola), links=links).get("s")
        return None if value is None else formulas.display_text(value)

    # Senza la riga nell'altra prova, o senza matricola, il valore è vuoto.
    assert [final(item) for item in ("001", "002", "003", None)] == ["30L", "21", None, None]
    assert formulas.matches(fn("is_empty", col("q")), [s], [], Row("001"), links)
    # Un ciclo che passa da un'altra prova si riconosce alla validazione, e nel calcolo si ferma.
    with pytest.raises(FormulaError, match="ciclo"):
        formulas.validate(col("s"), "r", [p, q, r, s], formulas.NUMBER)
    r.config = {"formula": col("s")}
    loop = formulas.Links({"2": ([q, r], [(Row("001"), [])]), "3": ([s], [(Row("001"), [])])})
    assert formulas.row_values([s], [], Row("001"), links=loop).get("s") is None
