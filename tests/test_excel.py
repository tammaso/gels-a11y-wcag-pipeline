"""Ingresso da file Excel (docs/catena.md, §3)."""

from __future__ import annotations

import csv
import functools
import hashlib
import http.server
import json
import os
import shutil
import threading

import pytest
from openpyxl import Workbook

from a11y_pipeline.cli import main
from a11y_pipeline.excel import (
    NON_HTML,
    NON_RAGGIUNGIBILE,
    OK,
    URL_ASSENTE,
    URL_NON_VALIDO,
    ExcelInputError,
    read_excel,
)
from a11y_pipeline.models import PageResult, ResponseInfo
from a11y_pipeline.runner import check_page

from .conftest import FIXTURES, PAGES, _QuietHandler, serve_directory

XLSX = FIXTURES / "oggetti.xlsx"
BASE = "https://www.esempio.it"


def rows_by_number(excel) -> dict:
    return {r.riga: r for r in excel.rows}


def make_xlsx(path, rows, headers=("Link", "Categoria"), title="Oggetti"):
    """rows: (url, categoria) oppure (testo mostrato, categoria, destinazione del collegamento)."""
    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.append(list(headers))
    for row in rows:
        sheet.append(list(row[:2]))
        if len(row) > 2:
            sheet.cell(row=sheet.max_row, column=1).hyperlink = row[2]
    book.save(path)
    return path


def run_cli(args, capsys) -> tuple[int, str, str]:
    # In un thread a parte: il browser dei test (browser_session) occupa già questo thread e
    # l'API sincrona di Playwright non ammette due istanze nello stesso thread.
    codes = []
    thread = threading.Thread(target=lambda: codes.append(main([str(a) for a in args])))
    thread.start()
    thread.join()
    captured = capsys.readouterr()
    assert codes, captured.err
    return codes[0], captured.out, captured.err


def browser_args(out_dir) -> list[str]:
    """Opzioni per i lanci di prova; senza ``out_dir`` vale la cartella di default."""
    args = ["--settle-ms", "100"] + (["-o", str(out_dir)] if out_dir is not None else [])
    if os.environ.get("A11Y_BROWSER_CHANNEL"):
        args += ["--browser-channel", os.environ["A11Y_BROWSER_CHANNEL"]]
    return args


# --- lettura del file --------------------------------------------------------


def test_first_data_sheet_and_header_in_second_row():
    excel = read_excel(XLSX)
    # Il primo foglio è "template_verificati", di servizio: non si legge.
    assert excel.foglio == "SS1 Arte"
    assert excel.header_row == 2
    assert (excel.url_column, excel.category_column) == ("Link", "Tipo oggetto")
    assert all(BASE + "/servizio.html" != r.url for r in excel.rows)


def test_input_id_is_sheet_and_excel_row():
    rows = rows_by_number(read_excel(XLSX))
    assert rows[3].input_id == "SS1 Arte!3"
    assert rows[3].to_dict()["riga"] == 3


def test_link_destination_not_displayed_text():
    rows = rows_by_number(read_excel(XLSX))
    assert rows[3].url == f"{BASE}/oggetti/linea.html"  # la cella mostra "Apri"
    assert rows[10].url == f"{BASE}/oggetti/glossario.html"  # formula =HYPERLINK(...)
    assert rows[5].url == f"{BASE}/oggetti/galleria.html"  # spazi tolti


def test_calculated_values_not_formulas():
    rows = rows_by_number(read_excel(XLSX))
    assert rows[10].categoria == "Glossari"  # =CONCATENATE("Gloss","ari")


def test_empty_rows_and_rows_without_url():
    excel = read_excel(XLSX)
    rows = rows_by_number(excel)
    assert 4 not in rows  # riga vuota
    assert rows[6].esito == URL_ASSENTE and rows[6].categoria == "Carte"
    assert 12 not in rows and excel.ignored_rows == [12]  # solo il titolo di una sezione
    assert rows[9].esito == URL_NON_VALIDO


def test_hidden_rows_are_analysed():
    rows = rows_by_number(read_excel(XLSX))
    assert rows[11].nascosta is True and rows[11].esito == OK
    assert rows[3].nascosta is False


def test_repeated_url_is_analysed_once():
    excel = read_excel(XLSX)
    rows = rows_by_number(excel)
    assert rows[7].uguale_a == "SS1 Arte!3"
    targets = {t.url: t for t in excel.targets()}
    assert targets[f"{BASE}/oggetti/linea.html"].input_ids == ["SS1 Arte!3", "SS1 Arte!7"]
    # Con un parametro diverso è un altro URL.
    assert targets[f"{BASE}/oggetti/galleria.html?foto=2"].input_ids == ["SS1 Arte!13"]
    assert len(targets) == 6


def test_sheet_option_and_header_in_first_row():
    excel = read_excel(XLSX, sheet="SS2 Storia")
    assert excel.header_row == 1
    assert [(r.input_id, r.url, r.categoria) for r in excel.rows] == [
        ("SS2 Storia!2", f"{BASE}/storia/carta.html", "Carte")
    ]


def test_custom_column_names():
    with pytest.raises(ExcelInputError, match="URL.*categoria"):
        read_excel(XLSX, sheet="Altri nomi")
    excel = read_excel(XLSX, sheet="Altri nomi", url_column="indirizzo web", category_column="GENERE")
    assert [(r.url, r.categoria) for r in excel.rows] == [(f"{BASE}/altri/mappa.html", "Mappe")]


def test_service_sheet_is_never_read():
    with pytest.raises(ExcelInputError, match="servizio"):
        read_excel(XLSX, sheet="template_verificati")


def test_unknown_sheet_lists_the_sheets():
    with pytest.raises(ExcelInputError, match="SS2 Storia"):
        read_excel(XLSX, sheet="SS3 Musica")


def test_header_names_ignore_case_spaces_and_underscores(tmp_path):
    path = make_xlsx(tmp_path / "x.xlsx", [(f"{BASE}/a.html", "Schede")], headers=(" COLLEGAMENTO ", "tipo_oggetto"))
    assert read_excel(path).rows[0].categoria == "Schede"


def test_excel_file_is_not_modified(tmp_path):
    copy = tmp_path / "oggetti.xlsx"
    shutil.copy(XLSX, copy)
    before = (hashlib.sha256(copy.read_bytes()).hexdigest(), copy.stat().st_mtime_ns)
    read_excel(copy)
    read_excel(copy, sheet="Altri nomi", url_column="Indirizzo web", category_column="Genere")
    assert (hashlib.sha256(copy.read_bytes()).hexdigest(), copy.stat().st_mtime_ns) == before


def test_input_outcomes_in_the_report():
    excel = read_excel(XLSX)
    analysed = {
        f"{BASE}/oggetti/linea.html": PageResult(
            url="x", response=ResponseInfo(f"{BASE}/oggetti/linea.html", 200, "text/html", 1234)
        ),
        f"{BASE}/media/intervista.mp4": PageResult(
            url="x", non_html=True, response=ResponseInfo(f"{BASE}/media/intervista.mp4", 200, "video/mp4", 5_000_000)
        ),
        f"{BASE}/oggetti/galleria.html": PageResult(url="x", unreachable=True, error="pagina non raggiungibile: HTTP 404"),
    }
    rows = {r["input_id"]: r for r in excel.to_dict(analysed)["righe"]}
    assert rows["SS1 Arte!3"]["esito_ingresso"] == OK
    assert rows["SS1 Arte!3"]["http_status"] == 200
    assert rows["SS1 Arte!7"]["esito_ingresso"] == OK and rows["SS1 Arte!7"]["uguale_a"] == "SS1 Arte!3"
    assert rows["SS1 Arte!8"]["esito_ingresso"] == NON_HTML
    assert (rows["SS1 Arte!8"]["content_type"], rows["SS1 Arte!8"]["dimensione_byte"]) == ("video/mp4", 5_000_000)
    assert rows["SS1 Arte!5"]["esito_ingresso"] == NON_RAGGIUNGIBILE
    assert rows["SS1 Arte!6"]["esito_ingresso"] == URL_ASSENTE
    assert rows["SS1 Arte!9"]["esito_ingresso"] == URL_NON_VALIDO
    assert rows["SS1 Arte!11"]["nascosta"] is True


# --- riga di comando, senza browser ---------------------------------------------


def test_missing_column_stops_with_exit_code_2(tmp_path, capsys):
    path = make_xlsx(tmp_path / "x.xlsx", [(f"{BASE}/a.html", "Schede")], headers=("Link", "Titolo"))
    code, _, err = run_cli([path, "-o", tmp_path / "out"], capsys)
    assert code == 2
    assert "colonna della categoria" in err
    assert "colonna dell'URL" not in err


def test_excel_must_be_the_only_input(capsys):
    code, _, err = run_cli([XLSX, f"{BASE}/a.html"], capsys)
    assert code == 2 and "da solo" in err


def test_excel_options_need_an_excel_file():
    with pytest.raises(SystemExit) as exc:
        main([f"{BASE}/a.html", "--foglio", "SS1 Arte"])
    assert exc.value.code == 2


# --- con browser ------------------------------------------------------------------


class _NoHeadHandler(_QuietHandler):
    """Server che non risponde alle richieste HEAD: decide la risposta del browser."""

    def do_HEAD(self) -> None:
        self.send_error(405)


@pytest.fixture
def media_site(tmp_path):
    site = tmp_path / "sito"
    site.mkdir()
    shutil.copy(PAGES / "corretta.html", site / "oggetto.html")
    (site / "intervista.mp4").write_bytes(b"\x00" * 2048)
    (site / "scheda.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (site / "documento").write_bytes(b"dati senza estensione")  # application/octet-stream
    return site


@pytest.mark.browser
@pytest.mark.parametrize("head", [True, False], ids=["con HEAD", "senza HEAD"])
def test_non_html_files_are_recognised_by_content_type(browser_session, media_site, head):
    if head:
        server, base = serve_directory(media_site)
    else:
        handler = functools.partial(_NoHeadHandler, directory=str(media_site))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        results = {name: check_page(browser_session, f"{base}/{name}", []) for name in
                   ("oggetto.html", "intervista.mp4", "scheda.pdf", "documento", "manca.html")}
    finally:
        server.shutdown()
    assert not results["oggetto.html"].non_html and results["oggetto.html"].error is None
    assert results["oggetto.html"].response.content_type == "text/html"
    assert results["oggetto.html"].response.size_bytes > 0
    for name, mime in (("intervista.mp4", "video/mp4"), ("scheda.pdf", "application/pdf"),
                       ("documento", "application/octet-stream")):
        result = results[name]
        assert result.non_html, name
        assert result.error is None and result.states == []
        assert result.response.content_type == mime
    assert results["manca.html"].unreachable
    assert results["manca.html"].response.http_status == 404


@pytest.mark.browser
def test_excel_launch_end_to_end(axe_path, media_site, tmp_path, capsys):
    server, base = serve_directory(media_site)
    try:
        path = make_xlsx(tmp_path / "oggetti.xlsx", [
            ("Apri", "Schede", f"{base}/oggetto.html"),
            (f"{base}/oggetto.html", "Schede"),
            (f"{base}/intervista.mp4", "Video"),
            (f"{base}/manca.html", "Schede"),
            (None, "Carte"),
        ])
        code, out, _ = run_cli([path, *browser_args(tmp_path / "out"), "--larghezze", "1280"], capsys)
    finally:
        server.shutdown()
    with (tmp_path / "out" / "riepilogo.csv").open(encoding="utf-8", newline="") as handle:
        rows = {r["input_id"]: r for r in csv.DictReader(handle)}
    assert [rows[f"Oggetti!{n}"]["esito_ingresso"] for n in range(2, 7)] == [
        OK, OK, NON_HTML, NON_RAGGIUNGIBILE, URL_ASSENTE
    ]
    assert rows["Oggetti!3"]["uguale_a"] == "Oggetti!2"
    assert rows["Oggetti!4"]["content_type"] == "video/mp4" and rows["Oggetti!4"]["dimensione_byte"] == "2048"
    assert rows["Oggetti!5"]["http_status"] == "404"
    # L'URL ripetuto si analizza una volta sola: un dettaglio per URL.
    assert sorted(p.name for p in (tmp_path / "out" / "oggetti").iterdir()) == [
        "Oggetti_2.json", "Oggetti_4.json", "Oggetti_5.json"
    ]
    detail = json.loads((tmp_path / "out" / "oggetti" / "Oggetti_2.json").read_text("utf-8"))
    assert detail["input_ids"] == ["Oggetti!2", "Oggetti!3"]
    assert detail["categoria"] == "Schede"
    assert detail["pagine"][0]["stati"] == ["iniziale"]
    assert code == 2  # una pagina non raggiungibile, come per gli altri ingressi
    assert "non_raggiungibile: 1" in out
    assert "File Excel" in (tmp_path / "out" / "report.html").read_text("utf-8")


_LINKED = """<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"><title>{title}</title></head>
<body><main><h1>{title}</h1><p><a href="{other}">Vai a {other}</a></p></main></body></html>"""


@pytest.mark.browser
def test_exploration_is_separate_for_each_object(axe_path, tmp_path, capsys):
    site = tmp_path / "sito"
    site.mkdir()
    (site / "a.html").write_text(_LINKED.format(title="Oggetto A", other="b.html"), encoding="utf-8")
    (site / "b.html").write_text(_LINKED.format(title="Oggetto B", other="a.html"), encoding="utf-8")
    server, base = serve_directory(site)
    try:
        path = make_xlsx(tmp_path / "oggetti.xlsx", [(f"{base}/a.html", "Schede"), (f"{base}/b.html", "Schede")])
        code, _, _ = run_cli([path, "--esplora", "--max-pagine", "1", *browser_args(tmp_path / "out")], capsys)
    finally:
        server.shutdown()
    out = tmp_path / "out"
    # I limiti valgono per oggetto: con una pagina sola ciascuno, si controllano entrambi.
    details = [json.loads((out / "oggetti" / f"Oggetti_{n}.json").read_text("utf-8")) for n in (2, 3)]
    assert [[p["url"] for p in d["pagine"]] for d in details] == [[f"{base}/a.html"], [f"{base}/b.html"]]
    for detail in details:
        exploration = detail["esplorazione"]
        assert exploration["pagine_controllate"] == 1 and exploration["limiti"]["pagine"] == 1
        assert exploration["pagine_non_controllate"][0]["motivo"] == "limite di pagine raggiunto"
        # Anche esplorando, le altre larghezze: tutte, perché R1, R2 e R3 si misurano a ognuna.
        assert detail["pagine"][0]["larghezze"] == ["1280", "320", "375", "768", "1024", "1920", "812h"]
        assert "comandi" in detail["pagine"][0]
    with (out / "riepilogo.csv").open(encoding="utf-8", newline="") as handle:
        assert [r["esito_ingresso"] for r in csv.DictReader(handle)] == [OK, OK]
    assert json.loads((out / "lancio.json").read_text("utf-8"))["opzioni"]["esplora"] is True
    assert code in (0, 1)
