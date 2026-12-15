"""Uscita strutturata di un lancio con un file Excel (docs/catena.md, §5)."""

from __future__ import annotations

import csv
import json
import shutil
from datetime import datetime

import pytest

from a11y_pipeline import cli
from a11y_pipeline.excel import ExcelTarget, read_excel
from a11y_pipeline.measures import DA_VERIFICARE, OK, OLTRE_SOGLIA
from a11y_pipeline.models import ExplorationStep, Finding, Outcome, PageResult, ResponseInfo, StepOutcome
from a11y_pipeline.output import (
    MISURE_COLUMNS,
    NON_CONFRONTATO,
    RIEPILOGO_COLUMNS,
    SCHEMA_VERSION,
    ObjectResult,
    default_out_dir,
    group_wcag,
    measure_rows,
    object_detail,
    object_file,
    safe_name,
    summary_rows,
    wcag_counts,
    write_csv,
)

from .conftest import PAGES, serve_directory
from .test_excel import BASE, XLSX, browser_args, make_xlsx, run_cli
from .test_widths import SPEC, WindowWidth

LINEA = f"{BASE}/oggetti/linea.html"


def finding(state="iniziale", width="1280", *, rule="image-alt", selector="#a", outcome=Outcome.FAILED,
            third_party=False, page=LINEA, html="<img>") -> Finding:
    return Finding(
        page_url=page, state=state, frame_url=page, third_party=third_party, engine="axe-core",
        engine_version="4.14.1", rule_id=rule, outcome=outcome, sc="1.1.1", selector=selector, html=html,
        message="m", help_url="https://example.org", width=width,
    )


def ok_page(url, findings=(), measures=(), states=("iniziale",)) -> PageResult:
    return PageResult(
        url=url, states=list(states), findings=list(findings), measures=list(measures), widths=["1280", "320"],
        response=ResponseInfo(url, 200, "text/html", 1234),
    )


# --- nomi di file e cartelle ---------------------------------------------------------


def test_object_file_name():
    assert object_file("SS1 Arte!93") == "oggetti/SS1 Arte_93.json"
    assert object_file('A/B: "c"?!5') == "oggetti/A_B_ _c___5.json"  # "!" nel nome del foglio è ammesso
    assert safe_name("prova. ") == "prova"


def test_default_out_dir(tmp_path):
    now = datetime(2026, 12, 3, 9, 5)
    first = default_out_dir(tmp_path / "Mappatura SS1.xlsx", now, root=tmp_path / "uscite")
    assert first == tmp_path / "uscite" / "2026-12-03_0905_Mappatura SS1"
    first.mkdir(parents=True)
    assert default_out_dir("Mappatura SS1.xlsx", now, root=tmp_path / "uscite").name == "2026-12-03_0905_Mappatura SS1_2"


# --- contenuti -----------------------------------------------------------------------


def test_wcag_errors_are_grouped_across_states_and_widths():
    results = [ok_page(LINEA, [
        finding("iniziale", "1280"),
        finding("Menu", "1280"),
        finding("iniziale", "320"),
        finding(selector="#b", html="x" * 500),
        finding(rule="color-contrast", outcome=Outcome.CANT_TELL),
        finding(selector="iframe >>> img", third_party=True),
    ])]
    groups = group_wcag(results)
    [first] = [g for g in groups if g["selettore"] == "#a" and g["rule_id"] == "image-alt"]
    assert first["stati"] == ["iniziale", "Menu"] and first["larghezze"] == ["1280", "320"]
    assert first["fonte"] == "wcag" and first["wcag"] == "1.1.1" and first["esito"] == "failed"
    assert first["livello"] == "A" and first["en301549_v3"] == "9.1.1.1"
    assert len(next(g for g in groups if g["selettore"] == "#b")["html"]) == 300
    assert wcag_counts(groups) == {"errori": 2, "da_verificare": 1, "di_terzi": 1}


def objects_for_fixture():
    """Risultati inventati per le righe di tests/fixtures/oggetti.xlsx."""
    excel = read_excel(XLSX)
    targets = {t.url: t for t in excel.targets()}
    measures = [
        SPEC.result(page_url=LINEA, larghezza="320", stato="iniziale", valore=320),
        SPEC.result(page_url=LINEA, larghezza="375", stato="iniziale", valore=375),
        SPEC.result(page_url=LINEA, larghezza="375", stato="Menu", valore=375),
        SPEC.result(page_url=LINEA, larghezza="375", stato="iniziale", valore=1, esito=DA_VERIFICARE),
    ]
    linea = ok_page(LINEA, [finding(), finding(rule="color-contrast", outcome=Outcome.CANT_TELL)], measures,
                    states=("iniziale", "Menu"))
    video = PageResult(url=f"{BASE}/media/intervista.mp4", non_html=True,
                       response=ResponseInfo(f"{BASE}/media/intervista.mp4", 200, "video/mp4", 5_000_000))
    missing = PageResult(url=f"{BASE}/oggetti/galleria.html", unreachable=True, error="pagina non raggiungibile: HTTP 404",
                         response=ResponseInfo(f"{BASE}/oggetti/galleria.html", 404, "text/html", 10))
    objects = [
        ObjectResult(targets[LINEA], [linea], durata_s=12.34),
        ObjectResult(targets[f"{BASE}/media/intervista.mp4"], [video], durata_s=0.5),
        ObjectResult(targets[f"{BASE}/oggetti/galleria.html"], [missing], durata_s=1.0),
    ]
    return excel, objects


def test_summary_has_one_row_per_excel_row():
    excel, objects = objects_for_fixture()
    rows = {r["input_id"]: r for r in summary_rows(excel, objects)}
    assert list(rows) == [r.input_id for r in excel.rows]
    assert all(list(r) == list(RIEPILOGO_COLUMNS) for r in rows.values())

    linea = rows["SS1 Arte!3"]
    assert (linea["esito_ingresso"], linea["http_status"], linea["final_url"]) == ("ok", 200, LINEA)
    assert (linea["wcag_errori"], linea["wcag_da_verificare"], linea["stati"]) == (1, 1, 2)
    assert linea["misure_oltre_soglia"] == "X1@375"  # una volta sola, anche se in due stati
    assert linea["misure_da_verificare"] == "X1@375"
    assert linea["classificazione"] == NON_CONFRONTATO and linea["serie"] is None and linea["novita"] is None
    assert (linea["durata_s"], linea["file_dettaglio"]) == (12.3, "oggetti/SS1 Arte_3.json")

    # URL ripetuto: stesso risultato, con il rimando alla riga analizzata davvero.
    copy = rows["SS1 Arte!7"]
    assert copy["uguale_a"] == "SS1 Arte!3" and copy["wcag_errori"] == 1
    assert copy["file_dettaglio"] == "oggetti/SS1 Arte_3.json" and copy["durata_s"] is None

    video = rows["SS1 Arte!8"]
    assert (video["esito_ingresso"], video["content_type"], video["dimensione_byte"]) == ("non_html", "video/mp4", 5_000_000)
    assert video["wcag_errori"] is None and video["classificazione"] is None  # niente controlli HTML

    assert rows["SS1 Arte!5"]["esito_ingresso"] == "non_raggiungibile" and rows["SS1 Arte!5"]["http_status"] == 404
    assert rows["SS1 Arte!6"]["esito_ingresso"] == "url_assente" and rows["SS1 Arte!6"]["file_dettaglio"] is None
    assert rows["SS1 Arte!9"]["esito_ingresso"] == "url_non_valido"
    assert rows["SS1 Arte!11"]["nascosta"] is True
    # Un URL del file che non è stato analizzato (qui: non passato tra gli oggetti) è un errore, non sparisce.
    assert rows["SS1 Arte!10"]["esito_ingresso"] == "errore" and rows["SS1 Arte!10"]["errore"] == "URL non analizzato"


def test_object_detail():
    excel, objects = objects_for_fixture()
    detail = object_detail(objects[0], excel)
    assert detail["schema_version"] == SCHEMA_VERSION
    assert (detail["input_id"], detail["foglio"], detail["riga"]) == ("SS1 Arte!3", "SS1 Arte", 3)
    assert detail["input_ids"] == ["SS1 Arte!3", "SS1 Arte!7"]
    assert (detail["categoria"], detail["url"], detail["http_status"]) == ("Linee del tempo", LINEA, 200)
    assert detail["impronta"] is None and detail["confronto_serie"] == {"classificazione": NON_CONFRONTATO}
    assert detail["wcag_conteggi"] == {"errori": 1, "da_verificare": 1, "di_terzi": 0}
    assert [m["esito"] for m in detail["misure"]] == [OK, OLTRE_SOGLIA, OLTRE_SOGLIA, DA_VERIFICARE]
    assert detail["pagine"][0]["larghezze"] == ["1280", "320"] and "comandi" not in detail["pagine"][0]
    assert detail["esplorazione"] is None
    json.dumps(detail)  # tutto serializzabile
    # File non HTML: niente analisi, quindi null e non zero (come nel riepilogo).
    video = object_detail(objects[1], excel)
    assert (video["esito_ingresso"], video["content_type"]) == ("non_html", "video/mp4")
    assert video["wcag_conteggi"] is None and video["confronto_serie"] is None and video["wcag"] == []


def test_exploration_in_the_object_detail():
    excel, objects = objects_for_fixture()
    from a11y_pipeline.explore import ExplorationSummary

    summary = ExplorationSummary(scope=[f"{BASE}/oggetti/"], limits={"max_pages": 30, "max_states": 150,
                                                                    "max_actions": 300, "max_depth": 2},
                                 pages_checked=2, pages_not_checked=[{"url": "u", "reason": "limite"}])
    objects[0].exploration = summary
    objects[0].results[0].steps = [ExplorationStep("Menu", StepOutcome.CHECKED)]
    detail = object_detail(objects[0], excel)
    assert detail["esplorazione"]["limiti"] == {"pagine": 30, "stati": 150, "comandi": 300, "profondita": 2}
    assert detail["esplorazione"]["pagine_non_controllate"] == [{"url": "u", "motivo": "limite"}]
    assert detail["pagine"][0]["comandi"] == [{"percorso": "Menu", "esito": "controllato", "dettaglio": ""}]


def test_csv_files(tmp_path):
    excel, objects = objects_for_fixture()
    write_csv(tmp_path / "riepilogo.csv", RIEPILOGO_COLUMNS, summary_rows(excel, objects))
    write_csv(tmp_path / "misure.csv", MISURE_COLUMNS, measure_rows(objects))
    raw = (tmp_path / "riepilogo.csv").read_bytes()
    assert raw.startswith(b"input_id,foglio,riga,url,")  # UTF-8 senza BOM, separatore virgola
    with (tmp_path / "riepilogo.csv").open(encoding="utf-8", newline="") as handle:
        rows = {r["input_id"]: r for r in csv.DictReader(handle)}
    assert rows["SS1 Arte!11"]["nascosta"] == "true" and rows["SS1 Arte!3"]["nascosta"] == "false"
    assert rows["SS1 Arte!6"]["wcag_errori"] == ""  # vuoto, non 0: non analizzata
    with (tmp_path / "misure.csv").open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames[0] == "input_id" and tuple(reader.fieldnames) == MISURE_COLUMNS
        measures = list(reader)
    assert [(m["input_id"], m["id"], m["larghezza"], m["esito"]) for m in measures][:2] == [
        ("SS1 Arte!3", "X1", "320", "ok"), ("SS1 Arte!3", "X1", "375", "oltre_soglia")
    ]
    assert json.loads(measures[0]["elementi"]) == [] and json.loads(measures[0]["dettaglio"]) == {}


# --- lancio completo ------------------------------------------------------------------


def read_csv(path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture
def site(tmp_path):
    folder = tmp_path / "sito"
    folder.mkdir()
    shutil.copy(PAGES / "corretta.html", folder / "oggetto.html")
    shutil.copy(PAGES / "larghezze.html", folder / "larghezze.html")
    (folder / "intervista.mp4").write_bytes(b"\x00" * 2048)
    server, base = serve_directory(folder)
    yield base
    server.shutdown()


@pytest.mark.browser
def test_launch_writes_the_output_folder(axe_path, site, tmp_path, capsys, monkeypatch):
    # Una misura di prova al posto di quelle vere (provate in test_responsive e test_usability).
    monkeypatch.setattr(cli, "active_measures", lambda: [WindowWidth(SPEC)])
    path = make_xlsx(tmp_path / "Mappatura prova.xlsx", [
        ("Apri", "Schede", f"{site}/larghezze.html"),
        (f"{site}/larghezze.html", "Schede"),
        (f"{site}/intervista.mp4", "Video"),
        (f"{site}/manca.html", "Schede"),
        (None, "Carte"),
        (f"{site}/oggetto.html", "Gallerie"),
    ])
    out = tmp_path / "uscita"
    code, stdout, _ = run_cli([path, *browser_args(out)], capsys)
    assert code == 2  # una pagina non raggiungibile, come prima
    assert str(out) in stdout

    assert sorted(p.name for p in out.iterdir()) == ["lancio.json", "misure.csv", "oggetti", "report.html",
                                                     "riepilogo.csv"]
    assert sorted(p.name for p in (out / "oggetti").iterdir()) == [
        "Oggetti_2.json", "Oggetti_4.json", "Oggetti_5.json", "Oggetti_7.json"
    ]

    launch = json.loads((out / "lancio.json").read_text("utf-8"))
    assert launch["schema_version"] == SCHEMA_VERSION
    assert launch["axe_core"] and launch["consolle"]["versione"]
    assert launch["ingresso"]["foglio"] == "Oggetti" and launch["ingresso"]["file"].endswith("Mappatura prova.xlsx")
    assert launch["registro_serie"] is None
    widths = {w["nome"]: w for w in launch["larghezze"]}
    assert list(widths) == ["1280", "320", "375", "768", "1024", "1920", "812h"]
    assert widths["1280"]["base"] and widths["320"]["motori_wcag"] and not widths["375"]["motori_wcag"]
    assert widths["375"]["misure"] == ["X1"] and widths["768"]["misure"] == []
    assert launch["misure"] == ["X1"]
    assert launch["oggetti"] == {"righe": 6, "url_analizzati": 4, "url_ripetuti": 1,
                                 "esiti": {"ok": 3, "non_html": 1, "non_raggiungibile": 1, "url_assente": 1}}
    assert launch["durata_s"] >= 0 and launch["opzioni"]["esplora"] is False
    assert launch["file"]["report"] == "report.html"

    rows = {r["input_id"]: r for r in read_csv(out / "riepilogo.csv")}
    assert [r["esito_ingresso"] for r in rows.values()] == ["ok", "ok", "non_html", "non_raggiungibile",
                                                            "url_assente", "ok"]
    assert rows["Oggetti!2"]["wcag_errori"] == "1"  # l'immagine senza alt, solo a 320 px
    assert rows["Oggetti!3"]["uguale_a"] == "Oggetti!2" and rows["Oggetti!3"]["wcag_errori"] == "1"
    assert rows["Oggetti!2"]["misure_oltre_soglia"] == "X1@375"
    assert rows["Oggetti!4"]["content_type"] == "video/mp4"
    assert rows["Oggetti!5"]["http_status"] == "404"
    assert rows["Oggetti!7"]["categoria"] == "Gallerie" and rows["Oggetti!7"]["stati"] == "1"

    detail = json.loads((out / "oggetti" / "Oggetti_2.json").read_text("utf-8"))
    assert detail["input_ids"] == ["Oggetti!2", "Oggetti!3"]
    [image] = [g for g in detail["wcag"] if g["rule_id"] == "image-alt"]
    assert (image["selettore"], image["larghezze"], image["stati"]) == ("#solo-stretta", ["320"], ["iniziale"])
    assert detail["pagine"][0]["larghezze"] == ["1280", "320", "375"]  # 768 e oltre: niente da eseguire
    fingerprint = detail["impronta"]  # della pagina, nello stato iniziale (§7)
    assert set(fingerprint) == {"risorse", "librerie", "generatore", "struttura", "hash_risorse", "hash_struttura"}
    assert fingerprint["struttura"] and len(fingerprint["hash_struttura"]) == 16
    assert json.loads((out / "oggetti" / "Oggetti_4.json").read_text("utf-8"))["impronta"] is None  # il video

    measures = read_csv(out / "misure.csv")
    assert {(m["input_id"], m["larghezza"], m["valore"]) for m in measures} == {
        ("Oggetti!2", "320", "320"), ("Oggetti!2", "375", "375"),
        ("Oggetti!7", "320", "320"), ("Oggetti!7", "375", "375"),
    }
    assert "File Excel" in (out / "report.html").read_text("utf-8")


@pytest.mark.browser
def test_exploration_recognises_non_html_objects(axe_path, site, tmp_path, capsys, monkeypatch):
    # Con --esplora un oggetto che è un video va riconosciuto come file non HTML, non perso.
    monkeypatch.setattr(cli, "active_measures", lambda: [WindowWidth(SPEC)])
    path = make_xlsx(tmp_path / "video.xlsx", [
        (f"{site}/intervista.mp4", "Video"),
        (f"{site}/oggetto.html", "Gallerie"),
    ])
    out = tmp_path / "uscita"
    run_cli([path, *browser_args(out), "--larghezze", "1280", "--esplora"], capsys)
    rows = {r["input_id"]: r for r in read_csv(out / "riepilogo.csv")}
    video = rows["Oggetti!2"]
    assert (video["esito_ingresso"], video["content_type"], video["errore"]) == ("non_html", "video/mp4", "")
    assert video["http_status"] == "200" and video["file_dettaglio"]
    assert rows["Oggetti!3"]["esito_ingresso"] == "ok"


@pytest.mark.browser
def test_default_folder_no_html_and_existing_launch(axe_path, site, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = make_xlsx(tmp_path / "oggetti.xlsx", [(f"{site}/oggetto.html", "Schede")])
    args = [*browser_args(None), "--larghezze", "1280", "--no-html"]
    code, _, _ = run_cli([path, *args], capsys)
    assert code == 0
    [folder] = list((tmp_path / "uscite").iterdir())
    assert folder.name.endswith("_oggetti") and folder.name[:10] == datetime.now().strftime("%Y-%m-%d")
    assert not (folder / "report.html").exists() and (folder / "lancio.json").exists()
    assert json.loads((folder / "lancio.json").read_text("utf-8"))["file"]["report"] is None

    # -o verso una cartella che contiene già un lancio: la consolle non sovrascrive.
    code, _, err = run_cli([path, "-o", folder, *args], capsys)
    assert code == 2 and "contiene già" in err


@pytest.mark.browser
def test_standalone_use_is_unchanged(axe_path, tmp_path, capsys):
    out = tmp_path / "report"
    code, _, _ = run_cli([PAGES / "errori.html", *browser_args(out)], capsys)
    assert code == 1
    assert sorted(p.name for p in out.iterdir()) == ["report.html", "report.json"]
    report = json.loads((out / "report.json").read_text("utf-8"))
    assert "widths" not in report  # una sola larghezza, come prima
    assert {tuple(f["widths"]) for f in report["findings"]} == {("1280",)}
    assert [p["widths"] for p in report["pages"]] == [["1280"]]


def test_targets_in_excel_order_share_the_object_id():
    target = ExcelTarget("u", ["S!2", "S!9"], "Carte")
    assert ObjectResult(target, []).input_id == "S!2"
    assert ObjectResult(target, []).outcome == "errore"  # nessun risultato: non analizzato
