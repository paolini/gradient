"""Compilazione controllata dei testi Typst degli esercizi."""
import multiprocessing
import os
import re
import tempfile
import threading
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ProcessPoolExecutor, TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from dataclasses import asdict, dataclass
from pathlib import Path

PACKAGES = Path(__file__).parent / "typst_packages"
# Pacchetti importabili nei testi; le loro dipendenze sono nella stessa cartella.
ALLOWED_PACKAGES = {"cetz": "0.5.3", "cetz-plot": "0.1.4"}
IMPORT_PATTERN = re.compile(r'"@([^/"\s]+)/([^:"\s]+)(?::([^"\s]*))?"')
LOCATION_PATTERN = re.compile(r"(\w+)\.typ:(\d+):(\d+)")
MAX_PAGES = 5
LETTERS = "ABCDEFGHIJ"

TIMEOUT_SECONDS = 20
# La stampa compila tutti i fogli del compito in un solo documento.
PRINT_TIMEOUT_SECONDS = 180
EXAM_TEMPLATE = Path(__file__).parent / "exam_template.typ"
OPEN_TEMPLATE = Path(__file__).parent / "exam_open.typ"
ANSWERS_QR_TEMPLATE = Path(__file__).parent / "answers_qr.typ"
SOLUTIONS_TEMPLATE = Path(__file__).parent / "exam_solutions.typ"
SOLUTIONS_HTML_TEMPLATE = Path(__file__).parent / "exam_solutions_html.typ"
TABLE_TEMPLATE = Path(__file__).parent / "table_view.typ"
FILE_PATTERN = re.compile(r"(\w+)\.typ:(\d+):(\d+)")
# Il processo occupa 50-90 MB: si chiude dopo un periodo di inattività e si ricrea quando serve.
IDLE_SECONDS = 300
# Proxy inesistente nel solo processo di compilazione: anche gli import costruiti
# dinamicamente, che sfuggono al controllo testuale, non possono scaricare pacchetti.
BLOCKED_PROXY = "http://127.0.0.1:9"


@dataclass
class TypstIssue:
    field: str  # "text" oppure "options.N"
    message: str
    line: int | None = None
    column: int | None = None


class TypstRenderError(Exception):
    def __init__(self, issues: list[TypstIssue]):
        super().__init__("; ".join(issue.message for issue in issues))
        self.issues = issues


def check_imports(source: str, field: str) -> list[TypstIssue]:
    """Rifiuta prima della compilazione i pacchetti non approvati, che Typst scaricherebbe."""
    issues = []
    for namespace, name, version in IMPORT_PATTERN.findall(source):
        allowed = ALLOWED_PACKAGES.get(name)
        if namespace != "preview" or allowed is None:
            issues.append(TypstIssue(field, f"Pacchetto non ammesso: @{namespace}/{name}. Pacchetti disponibili: "
                                     + ", ".join(f"@preview/{key}:{value}" for key, value in ALLOWED_PACKAGES.items()) + "."))
        elif version != allowed:
            issues.append(TypstIssue(field, f"Versione non disponibile: usare @preview/{name}:{allowed}."))
    return issues


PREVIEW_TEMPLATE = """#set page(width: 12cm, height: auto, margin: (x: 5mm, y: 4mm))
#set text(lang: "it", size: 11pt)
#set par(justify: true)
#include "text.typ"
#v(0.6em)
#grid(columns: (auto, auto, 1fr), column-gutter: 0.5em, row-gutter: 0.65em, align: (left + top, left + top, left + top),
{options})
"""


def _field_name(file: str) -> str:
    return "text" if file == "text" else f"options.{int(file[1:])}"


def _issues_from_error(error) -> list[TypstIssue]:
    diagnostic = str(getattr(error, "diagnostic", "") or "")
    locations = [match for match in LOCATION_PATTERN.findall(diagnostic) if match[0] == "text" or re.fullmatch(r"o\d+", match[0])]
    message = str(getattr(error, "message", "") or error).strip() or "Errore di compilazione Typst."
    if "download package" in message:
        message = "Pacchetto non disponibile. Pacchetti ammessi: " + ", ".join(f"@preview/{key}:{value}" for key, value in ALLOWED_PACKAGES.items()) + "."
    if locations:
        file, line, column = locations[0]
        return [TypstIssue(_field_name(file), message, int(line), int(column))]
    return [TypstIssue("text", message)]


def _compile_variant(text: str, options: list[str], correct: int | None) -> tuple[str, list]:
    """Eseguita nel processo di compilazione; restituisce dati serializzabili, non eccezioni."""
    import typst

    cells = []
    for index in range(len(options)):
        mark = '[#text(fill: rgb("#21634f"))[✓]]' if index == correct else "[]"
        cells.append(f'  {mark}, [*{LETTERS[index]})*], [#include "o{index}.typ"],')
    with tempfile.TemporaryDirectory(prefix="gradient-typst-") as directory:
        root = Path(directory)
        # Ogni frammento in un file separato: un errore resta confinato e indica il campo.
        (root / "text.typ").write_text(text, encoding="utf-8")
        for index, option in enumerate(options):
            (root / f"o{index}.typ").write_text(option, encoding="utf-8")
        main = root / "main.typ"
        main.write_text(PREVIEW_TEMPLATE.replace("{options}", "\n".join(cells)), encoding="utf-8")
        local = root / "local-packages"
        local.mkdir()
        try:
            pages = typst.compile(
                str(main), root=str(root), format="svg", ignore_system_fonts=True,
                package_path=str(local), package_cache_path=str(PACKAGES),
            )
        except typst.TypstError as error:
            return "error", [asdict(issue) for issue in _issues_from_error(error)]
    if isinstance(pages, bytes):
        pages = [pages]
    return "ok", [page.decode("utf-8") for page in pages[:MAX_PAGES]]


def _isolate_network():
    for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        os.environ[name] = BLOCKED_PROXY
    for name in ("NO_PROXY", "no_proxy"):
        os.environ.pop(name, None)


class TypstWorker:
    """Un processo di compilazione alla volta: contiene la RAM e si può terminare se si blocca."""

    def __init__(self, timeout: float = TIMEOUT_SECONDS, idle: float = IDLE_SECONDS):
        self.timeout = timeout
        self.idle = idle
        self._lock = threading.Lock()
        self._executor: ProcessPoolExecutor | None = None
        self._idle_timer: threading.Timer | None = None

    def _get_executor(self) -> ProcessPoolExecutor:
        if self._executor is None:
            self._executor = ProcessPoolExecutor(
                max_workers=1, mp_context=multiprocessing.get_context("spawn"),
                initializer=_isolate_network, max_tasks_per_child=50,
            )
        return self._executor

    def _reset(self):
        executor, self._executor = self._executor, None
        if executor is None:
            return
        for process in list(getattr(executor, "_processes", {}).values()):
            process.kill()
        executor.shutdown(wait=False, cancel_futures=True)

    def _schedule_idle_close(self):
        if self._idle_timer is not None:
            self._idle_timer.cancel()
        self._idle_timer = threading.Timer(self.idle, self.close)
        self._idle_timer.daemon = True
        self._idle_timer.start()

    def run(self, function, *args, timeout: float | None = None):
        timeout = timeout or self.timeout
        with self._lock:
            self._schedule_idle_close()
            future = self._get_executor().submit(function, *args)
            try:
                return future.result(timeout=timeout)
            except FutureTimeout:
                self._reset()
                raise TypstRenderError([TypstIssue("text", f"La compilazione ha superato {timeout:g} secondi ed è stata interrotta.")]) from None
            except BrokenProcessPool:
                self._reset()
                raise TypstRenderError([TypstIssue("text", "La compilazione Typst è terminata in modo anomalo.")]) from None

    @property
    def running(self) -> bool:
        return self._executor is not None

    def close(self):
        with self._lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            if self._executor is not None:
                self._executor.shutdown(wait=True, cancel_futures=True)
                self._executor = None


worker = TypstWorker()


def render_variant(text: str, options: list[str], correct: int | None) -> list[str]:
    """Compila testo e opzioni di una variante in SVG, una stringa per pagina."""
    issues = check_imports(text, "text")
    for index, option in enumerate(options):
        issues += check_imports(option, f"options.{index}")
    if issues:
        raise TypstRenderError(issues)
    status, result = worker.run(_compile_variant, text, options, correct)
    if status == "error":
        raise TypstRenderError([TypstIssue(**issue) for issue in result])
    return result


def _compile_exam(data: str, files: dict[str, str], template: str = str(EXAM_TEMPLATE)) -> tuple[str, object]:
    """Compila il PDF del compito; restituisce anche le pagine occupate da ogni codice e le
    coordinate delle caselle, per la lettura ottica, ricavate dalla stessa compilazione."""
    import json
    import typst

    with tempfile.TemporaryDirectory(prefix="gradient-exam-") as directory:
        root = Path(directory)
        for name, content in files.items():
            (root / f"{name}.typ").write_text(content, encoding="utf-8")
        (root / "data.json").write_text(data, encoding="utf-8")
        main = root / "main.typ"
        main.write_text(Path(template).read_text(encoding="utf-8"), encoding="utf-8")
        local = root / "local-packages"
        local.mkdir()
        try:
            compiler = typst.Compiler(str(main), root=str(root), ignore_system_fonts=True,
                                      package_path=str(local), package_cache_path=str(PACKAGES))
            pdf = compiler.compile(format="pdf")
            summary = json.loads(compiler.query("<summary>", field="value", one=True))
            bubbles = json.loads(compiler.query("<bubble>", field="value"))
        except typst.TypstError as error:
            diagnostic = str(getattr(error, "diagnostic", "") or "")
            message = str(getattr(error, "message", "") or error).strip() or "Errore di compilazione Typst."
            locations = [match for match in FILE_PATTERN.findall(diagnostic) if match[0] in files]
            if "download package" in message:
                message = "Pacchetto non disponibile."
            if locations:
                name, line, column = locations[0]
                return "error", [asdict(TypstIssue(name, message, int(line), int(column)))]
            return "error", [asdict(TypstIssue("", message))]
    return "ok", (pdf, summary, bubbles)


def render_exam_pdf(data: str, files: dict[str, str], template: Path = EXAM_TEMPLATE) -> tuple[bytes, list[dict], list[dict]]:
    """PDF, riepilogo <summary> del modello e coordinate delle caselle (vedi exam_bubbles).

    files associa a ogni nome di frammento il testo Typst; i nomi tornano nel campo degli errori.
    Il modello A4 riassume le pagine occupate da ogni codice, quelli a esercizi aperti le pagine che sforano."""
    issues = [issue for name, content in files.items() for issue in check_imports(content, name)]
    if issues:
        raise TypstRenderError(issues)
    status, result = worker.run(_compile_exam, data, files, str(template), timeout=PRINT_TIMEOUT_SECONDS)
    if status == "error":
        raise TypstRenderError([TypstIssue(**issue) for issue in result])
    return result


# L'esportazione HTML di Typst è incompleta, ma segnala ciò che ignora. Questi avvisi non tolgono contenuto.
HARMLESS_HTML_WARNINGS = ("html export is under active development", "v was ignored", "pagebreak was ignored", "page set rule was ignored")
# I colori si perdono senza avviso.
COLOR_PATTERN = re.compile(r"\b(?:fill|stroke)\s*:")
# Gli script non servono e non devono poter agire: li può scrivere chiunque prepari un esercizio (html.elem).
HTML_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'"
HTML_STYLE = """
body { font: 16px/1.55 system-ui, sans-serif; color: #172c35; margin: 0; overflow-wrap: break-word; display: flow-root; }
p { margin: 0 0 .7em; }
.details { color: #536770; font-size: 14px; }
.exercise { background: white; border: 1px solid #dbe3e0; border-radius: 12px; padding: 20px 24px; margin-bottom: 18px; }
h2 { font-size: 19px; margin: 0 0 10px; }
h2 small { margin-left: 6px; font-size: 14px; font-weight: 400; color: #536770; }
h3 { font-size: 15px; font-style: italic; margin: 18px 0 6px; }
h4 { font-size: 15px; margin: 0 0 4px; }
.text, .options li > div, .solution > div { overflow-x: auto; overflow-y: hidden; min-width: 0; }
.text > :last-child, .options li > div > p:last-of-type, .solution > div > :last-child { margin-bottom: 0; }
math { font-size: 1.1em; }
math[display="block"] { margin: .6em 0; }
svg { max-width: 100%; height: auto; }
.options { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 6px; }
.options li { display: flex; gap: 12px; align-items: baseline; padding: 5px 8px; border-radius: 8px; }
.options li > div { flex: 1; padding: 2px 0; }
.letter { flex: none; width: 25px; height: 25px; border: 1px solid currentColor; border-radius: 50%; box-sizing: border-box; display: grid; place-items: center; font-size: 13px; font-weight: 700; }
.options .correct { background: #e6f3ee; }
.correct .letter { background: #21634f; border-color: #21634f; color: white; }
.solution { border-left: 3px solid #21634f; padding: 4px 0 4px 14px; margin-top: 14px; }
.numbered { list-style: none; margin: .5em 0; padding: 0; }
.numbered > li { display: flex; gap: .6em; margin-bottom: .3em; }
.numbered > li > div { flex: 1; min-width: 0; }
table { border-collapse: collapse; margin: .6em 0; }
td, th { border: 1px solid #b8c8c2; padding: 4px 10px; }
@media (max-width: 560px) { .exercise { padding: 16px; } }
"""


MATH_PATTERN = re.compile(r"<math\b.*?</math>", re.DOTALL)
DELIMITERS = set("()[]{}|‖⟨⟩")
TALL_MATH = {"mfrac", "mtable", "munder", "munderover", "msqrt", "mroot"}
TALL_OPERATORS = set("∑∏∐∫∬∭∮⋃⋂⨁⨂")


def _fix_delimiters(match: re.Match) -> str:
    """Rende fisse le parentesi attorno a contenuto di altezza normale: quelle estensibili, come le produce
    Typst, in Chromium hanno intorno uno spazio di troppo, per esempio in f(x)."""
    try:
        math = ElementTree.fromstring(match[0])
    except ElementTree.ParseError:
        return match[0]
    for row in math.iter("mrow"):
        if any(node.tag in TALL_MATH or (node.tag == "mo" and (node.text or "") in TALL_OPERATORS) for node in row.iter()):
            continue
        for node in (row[0], row[-1]) if len(row) else ():
            if node.tag == "mo" and node.text in DELIMITERS:
                node.attrib.setdefault("stretchy", "false")
    return ElementTree.tostring(math, encoding="unicode", short_empty_elements=False)


def _lost_in_html(warnings) -> bool:
    return any(not str(getattr(warning, "message", warning)).startswith(HARMLESS_HTML_WARNINGS) for warning in warnings)


def _compile_html(data: str, files: dict[str, str], template: str) -> tuple[str, object]:
    """Documento HTML; i testi che perderebbero qualcosa si disegnano come immagini (framed.json)."""
    import json
    import typst

    with tempfile.TemporaryDirectory(prefix="gradient-html-") as directory:
        root = Path(directory)
        local = root / "local-packages"
        local.mkdir()
        main = root / "main.typ"

        def compile_main(source: str):
            main.write_text(source, encoding="utf-8")
            return typst.compile_with_warnings(str(main), root=str(root), format="html", ignore_system_fonts=True,
                                               package_path=str(local), package_cache_path=str(PACKAGES))

        try:
            framed = []
            for name, content in files.items():
                (root / f"{name}.typ").write_text(content, encoding="utf-8")
                if COLOR_PATTERN.search(content) or _lost_in_html(compile_main(f'#include "{name}.typ"')[1]):
                    framed.append(name)
            (root / "data.json").write_text(data, encoding="utf-8")
            (root / "framed.json").write_text(json.dumps(framed), encoding="utf-8")
            html, warnings = compile_main(Path(template).read_text(encoding="utf-8"))
        except typst.TypstError as error:
            message = str(getattr(error, "message", "") or error).strip() or "Errore di compilazione Typst."
            return "error", [asdict(TypstIssue("", message))]
    if _lost_in_html(warnings):
        return "error", [asdict(TypstIssue("", "La conversione in HTML non è completa."))]
    return "ok", html.decode("utf-8")


def render_solutions_html(data: str, files: dict[str, str]) -> str:
    """Come il PDF di exam_solutions.typ, ma da leggere nel browser. Il documento vieta gli script."""
    issues = [issue for name, content in files.items() for issue in check_imports(content, name)]
    if issues:
        raise TypstRenderError(issues)
    status, result = worker.run(_compile_html, data, files, str(SOLUTIONS_HTML_TEMPLATE))
    if status == "error":
        raise TypstRenderError([TypstIssue(**issue) for issue in result])
    head, found, rest = MATH_PATTERN.sub(_fix_delimiters, result).partition("<head>")
    if not found:
        raise TypstRenderError([TypstIssue("", "Documento HTML non riconosciuto.")])
    return f'{head}<head><meta http-equiv="Content-Security-Policy" content="{HTML_POLICY}"><style>{HTML_STYLE}</style>{rest}'


def exam_bubbles(data: str, files: dict[str, str]) -> list[dict]:
    """Centri delle caselle di tutti i fogli, in mm dall'angolo in alto a sinistra della pagina.

    Ogni voce ha code, kind ("code" con digit e value, "answer" con question e option), x e y."""
    return render_exam_pdf(data, files)[2]


def _compile_document(data: str, template: str) -> tuple[str, object]:
    """Compila in PDF un modello che legge soltanto data.json, senza testi del docente."""
    import typst

    with tempfile.TemporaryDirectory(prefix="gradient-document-") as directory:
        root = Path(directory)
        (root / "data.json").write_text(data, encoding="utf-8")
        main = root / "main.typ"
        main.write_text(Path(template).read_text(encoding="utf-8"), encoding="utf-8")
        local = root / "local-packages"
        local.mkdir()
        try:
            pdf = typst.compile(str(main), root=str(root), format="pdf", ignore_system_fonts=True,
                                package_path=str(local), package_cache_path=str(PACKAGES))
        except typst.TypstError as error:
            message = str(getattr(error, "message", "") or error).strip() or "Errore di compilazione Typst."
            return "error", [asdict(TypstIssue("", message))]
    return "ok", pdf


def render_document_pdf(data: str, template: Path, timeout: float | None = None) -> bytes:
    """PDF di un modello di Gradient che non include testi del docente (per esempio il QR delle risposte)."""
    status, result = worker.run(_compile_document, data, str(template), timeout=timeout)
    if status == "error":
        raise TypstRenderError([TypstIssue(**issue) for issue in result])
    return result
