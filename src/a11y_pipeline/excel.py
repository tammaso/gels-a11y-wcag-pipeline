"""Ingresso da file Excel: una riga per oggetto, con l'URL e la categoria (docs/catena.md, §3).

- Foglio: quello indicato con ``--foglio`` oppure il primo; i fogli di servizio creati dagli
  anelli successivi della catena (per esempio ``template_verificati``) non si leggono mai.
- Colonne: si riconoscono dal nome dell'intestazione, senza distinguere maiuscole, minuscole,
  spazi e trattini bassi. L'intestazione è la prima riga, tra le prime 10, che le contiene
  entrambe.
- Ogni oggetto è identificato da foglio e numero di riga di Excel: ``input_id`` =
  ``"<foglio>!<riga>"``.
- Se la cella ha un collegamento ipertestuale (anche con la formula ``HYPERLINK``), l'URL è la
  destinazione del collegamento, non il testo mostrato. Le altre celle danno il valore
  calcolato, non la formula.
- Righe vuote: ignorate. Una riga con la categoria ma senza URL resta in uscita con esito
  ``url_assente``; un URL non http(s) con esito ``url_non_valido``. Le righe nascoste o filtrate
  si analizzano comunque. Lo stesso URL in più righe si analizza una volta sola.

Il file Excel si legge soltanto: la consolle non lo modifica mai.
"""

from __future__ import annotations

import re
import warnings
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from a11y_pipeline.models import PageResult

EXCEL_SUFFIXES = (".xlsx", ".xlsm")
HEADER_ROWS = 10  # righe in cui cercare l'intestazione
URL_NAMES = ("url", "link", "collegamento", "indirizzo")
CATEGORY_NAMES = ("categoria", "tipo_oggetto", "tipo oggetto", "tipo")
SERVICE_SHEETS = ("template_verificati",)  # fogli scritti dagli anelli successivi della catena

# Esiti dell'ingresso (colonna esito_ingresso del riepilogo)
OK = "ok"
URL_ASSENTE = "url_assente"
URL_NON_VALIDO = "url_non_valido"
NON_RAGGIUNGIBILE = "non_raggiungibile"
NON_HTML = "non_html"
ERRORE = "errore"

_HYPERLINK_FORMULA = re.compile(r'^=\s*HYPERLINK\(\s*"((?:[^"]|"")*)"', re.IGNORECASE)


class ExcelInputError(ValueError):
    """Il file Excel non si può usare come ingresso (foglio o colonne non trovati...)."""


def is_excel(item: str) -> bool:
    return item.lower().endswith(EXCEL_SUFFIXES)


def normalize_name(value: object) -> str:
    """Nome confrontabile: minuscole, senza spazi e trattini bassi ("Tipo oggetto" -> "tipooggetto")."""
    return re.sub(r"[\s_]+", "", str(value)).lower() if value is not None else ""


@dataclass
class InputRow:
    """Una riga del file Excel con un oggetto da analizzare."""

    foglio: str
    riga: int
    url: str
    categoria: str
    nascosta: bool
    esito: str  # OK, URL_ASSENTE o URL_NON_VALIDO (gli altri esiti dipendono dall'analisi)
    uguale_a: str | None = None  # stesso URL di una riga precedente: si analizza quella

    @property
    def input_id(self) -> str:
        return f"{self.foglio}!{self.riga}"

    def to_dict(self) -> dict:
        return {
            "input_id": self.input_id,
            "foglio": self.foglio,
            "riga": self.riga,
            "url": self.url,
            "categoria": self.categoria,
            "nascosta": self.nascosta,
            "uguale_a": self.uguale_a,
        }


@dataclass
class ExcelTarget:
    """Un URL da analizzare, con tutte le righe in cui compare."""

    url: str
    input_ids: list[str]
    categoria: str


@dataclass
class ExcelInput:
    path: Path
    foglio: str
    header_row: int
    url_column: str  # intestazioni come scritte nel file
    category_column: str
    rows: list[InputRow] = field(default_factory=list)
    ignored_rows: list[int] = field(default_factory=list)  # righe non vuote senza URL né categoria

    def targets(self) -> list[ExcelTarget]:
        """URL da analizzare, una volta sola anche se compaiono in più righe."""
        by_url: dict[str, ExcelTarget] = {}
        for row in self.rows:
            if row.esito != OK:
                continue
            if row.url in by_url:
                by_url[row.url].input_ids.append(row.input_id)
            else:
                by_url[row.url] = ExcelTarget(row.url, [row.input_id], row.categoria)
        return list(by_url.values())

    def to_dict(self, analysed: dict[str, PageResult]) -> dict:
        """Descrizione dell'ingresso per il report. ``analysed``: URL -> risultato della pagina iniziale."""
        return {
            "tipo": "excel",
            "file": str(self.path),
            "foglio": self.foglio,
            "riga_intestazione": self.header_row,
            "colonna_url": self.url_column,
            "colonna_categoria": self.category_column,
            "righe_ignorate": self.ignored_rows,
            "righe": [_row_entry(row, analysed) for row in self.rows],
        }


def outcome_of(result: PageResult | None) -> str:
    """Esito dell'ingresso di un URL analizzato."""
    if result is None:
        return ERRORE
    if result.non_html:
        return NON_HTML
    if result.unreachable:
        return NON_RAGGIUNGIBILE
    if result.error:
        return ERRORE
    return OK


def _row_entry(row: InputRow, analysed: dict[str, PageResult]) -> dict:
    entry = row.to_dict()
    result = analysed.get(row.url) if row.esito == OK else None
    entry["esito_ingresso"] = outcome_of(result) if row.esito == OK else row.esito
    response = result.response.to_dict() if result and result.response else {}
    entry["final_url"] = response.get("final_url")
    entry["http_status"] = response.get("http_status")
    entry["content_type"] = response.get("content_type")
    entry["dimensione_byte"] = response.get("dimensione_byte")
    if row.esito == OK and result is None:
        entry["errore"] = "URL non analizzato"
    else:
        entry["errore"] = result.error if result else None
    return entry


# ---------------------------------------------------------------------------
# Lettura
# ---------------------------------------------------------------------------


def read_excel(
    path: str | Path,
    sheet: str | None = None,
    url_column: str | None = None,
    category_column: str | None = None,
) -> ExcelInput:
    """Legge gli oggetti da analizzare. Solleva ``ExcelInputError`` se foglio o colonne mancano."""
    path = Path(path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Non trovato: {path}")
    book = _load(path, data_only=True)
    ws = _choose_sheet(book, sheet)

    url_names = [url_column] if url_column else list(URL_NAMES)
    category_names = [category_column] if category_column else list(CATEGORY_NAMES)
    header_row, url_col, cat_col = _find_header(ws, url_names, category_names)

    result = ExcelInput(
        path=path,
        foglio=ws.title,
        header_row=header_row,
        url_column=str(ws.cell(row=header_row, column=url_col).value).strip(),
        category_column=str(ws.cell(row=header_row, column=cat_col).value).strip(),
    )
    formulas = None  # foglio con le formule, letto solo se serve (formula HYPERLINK)
    first_row: dict[str, str] = {}
    for r in range(header_row + 1, ws.max_row + 1):
        if all(_text(cell.value) == "" for cell in ws[r]):
            continue  # riga vuota
        url_cell = ws.cell(row=r, column=url_col)
        url = _cell_url(url_cell)
        if not _is_http_url(url) and url_cell.hyperlink is None:
            if formulas is None:
                formulas = _load(path, data_only=False)[ws.title]
            url = _hyperlink_formula(formulas.cell(row=r, column=url_col).value) or url
        categoria = _text(ws.cell(row=r, column=cat_col).value)
        if not url and not categoria:
            result.ignored_rows.append(r)  # per esempio il titolo di una sezione
            continue
        if not url:
            esito = URL_ASSENTE
        elif not _is_http_url(url):
            esito = URL_NON_VALIDO
        else:
            esito = OK
        row = InputRow(
            foglio=ws.title,
            riga=r,
            url=url,
            categoria=categoria,
            nascosta=bool(ws.row_dimensions[r].hidden),
            esito=esito,
        )
        if esito == OK:
            row.uguale_a = first_row.get(url)
            first_row.setdefault(url, row.input_id)
        result.rows.append(row)
    return result


def _load(path: Path, data_only: bool):
    import openpyxl
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # estensioni di Excel che openpyxl non gestisce
            return openpyxl.load_workbook(path, data_only=data_only)
    except PermissionError as exc:
        raise ExcelInputError(f"Non riesco a leggere {path}: il file è aperto in un altro programma?") from exc
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError) as exc:
        raise ExcelInputError(f"{path} non è un file Excel leggibile (.xlsx): {exc}") from exc


def _choose_sheet(book, sheet: str | None):
    service = {normalize_name(name) for name in SERVICE_SHEETS}
    names = list(book.sheetnames)
    if sheet is None:
        data = [name for name in names if normalize_name(name) not in service]
        if not data:
            raise ExcelInputError("Il file Excel contiene solo fogli di servizio: indicare il foglio con --foglio.")
        return book[data[0]]
    if sheet not in names:
        same = [name for name in names if normalize_name(name) == normalize_name(sheet)]
        if len(same) != 1:
            raise ExcelInputError(f'Il foglio "{sheet}" non c\'è. Fogli del file: {", ".join(names)}.')
        sheet = same[0]
    if normalize_name(sheet) in service:
        raise ExcelInputError(f'"{sheet}" è un foglio di servizio della catena e non contiene oggetti da analizzare.')
    return book[sheet]


def _find_header(ws, url_names: list[str], category_names: list[str]) -> tuple[int, int, int]:
    """Prima riga, tra le prime HEADER_ROWS, che contiene sia la colonna dell'URL sia quella della categoria."""
    url_keys = [normalize_name(n) for n in url_names]
    category_keys = [normalize_name(n) for n in category_names]
    seen_url = seen_category = False
    for r in range(1, min(HEADER_ROWS, ws.max_row) + 1):
        columns: dict[str, int] = {}
        for cell in ws[r]:
            columns.setdefault(normalize_name(cell.value), cell.column)
        url_col = next((columns[k] for k in url_keys if k in columns), None)
        cat_col = next((columns[k] for k in category_keys if k in columns), None)
        seen_url |= url_col is not None
        seen_category |= cat_col is not None
        if url_col is not None and cat_col is not None and url_col != cat_col:
            return r, url_col, cat_col

    def names(values: list[str]) -> str:
        return ", ".join(f'"{v}"' for v in values)

    missing = []
    if not seen_url:
        missing.append(f"dell'URL (intestazione cercata: {names(url_names)})")
    if not seen_category:
        missing.append(f"della categoria (intestazione cercata: {names(category_names)})")
    if missing:
        detail = "la colonna " + " né la colonna ".join(missing)
        raise ExcelInputError(
            f'Nel foglio "{ws.title}" non trovo {detail} nelle prime {HEADER_ROWS} righe. '
            "Con --colonna-url e --colonna-categoria si indicano intestazioni diverse."
        )
    raise ExcelInputError(
        f'Nel foglio "{ws.title}" le colonne dell\'URL e della categoria non sono nella stessa riga di intestazione.'
    )


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _cell_url(cell) -> str:
    """Destinazione del collegamento ipertestuale, se c'è; altrimenti il valore della cella."""
    link = cell.hyperlink
    if link is not None and link.target:
        return link.target.strip()
    return _text(cell.value)


def _hyperlink_formula(formula: object) -> str | None:
    """URL scritto nella formula =HYPERLINK("indirizzo"; "testo"), se è una costante."""
    if not isinstance(formula, str):
        return None
    match = _HYPERLINK_FORMULA.match(formula.strip())
    return match.group(1).replace('""', '"').strip() if match else None


def _is_http_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme.lower() in ("http", "https") and bool(parts.netloc)
