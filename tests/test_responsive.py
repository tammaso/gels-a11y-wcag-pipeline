"""Misure di responsività R1, R2, R3, R10 (docs/catena.md, §6) e criterio WCAG 1.4.10 da R1 a 320."""

from __future__ import annotations

import json

import pytest

from a11y_pipeline.engines.axe import AxeEngine
from a11y_pipeline.explore import ExploreConfig, explore_site
from a11y_pipeline.measures import DA_VERIFICARE, OK, OLTRE_SOGLIA, active_measures, load_specs
from a11y_pipeline.models import Finding, Outcome, ScStatus, StepOutcome
from a11y_pipeline.report import build_report, summarize
from a11y_pipeline.responsive import LayoutMeasures, MetaViewport, reflow_findings, viewport_problems
from a11y_pipeline.runner import check_page
from a11y_pipeline.widths import WidthPlan, parse_width, parse_widths

from .conftest import page_uri
from .test_excel import browser_args, run_cli

BASE, NARROW = parse_width("1280"), parse_width("320")


def layout() -> list:
    return [m for m in active_measures() if isinstance(m, LayoutMeasures)]


def measured(result, mid: str, width: str = "1280"):
    [m] = [m for m in result.measures if m.id == mid and m.larghezza == width]
    return m


def by_rule(result) -> dict[str, set[str]]:
    rules: dict[str, set[str]] = {}
    for f in result.findings:
        assert f.sc == "1.4.10" and f.engine == "misure" and f.width == "320"
        rules.setdefault(f.rule_id, set()).add(f.selector)
    return rules


def check_at_320(browser_session, name: str):
    plan = WidthPlan(BASE, parse_widths("1280,320"), {"1280"})
    result = check_page(browser_session, page_uri(name), [], plan=plan, measures=layout())
    assert result.error is None and result.widths == ["1280", "320"]
    return result


# --- senza browser -----------------------------------------------------------


@pytest.mark.parametrize(
    "contents, value, problems",
    [
        ([], None, ["assente"]),
        (["width=device-width, initial-scale=1"], "width=device-width, initial-scale=1", []),
        (["width=1024"], "width=1024", ["larghezza_fissa"]),
        (["initial-scale=1"], "initial-scale=1", ["larghezza_non_indicata"]),
        (["width=device-width, user-scalable=no"], "width=device-width, user-scalable=no", ["zoom_bloccato"]),
        (["width=device-width; maximum-scale=1.0"], "width=device-width; maximum-scale=1.0", ["zoom_bloccato"]),
        (["width=device-width, maximum-scale=2"], "width=device-width, maximum-scale=2", []),
        (["width=device-width", "width=980, user-scalable=0"], "width=980, user-scalable=0",
         ["larghezza_fissa", "zoom_bloccato"]),  # vale l'ultimo tag
    ],
)
def test_meta_viewport_problems(contents, value, problems):
    assert viewport_problems(contents) == (value, problems)


def test_scroll_without_identified_element_is_still_an_error():
    spec = load_specs()["R1"]
    data = {"viewportWidth": 320, "contentWidth": 500, "pageScroll": 180, "culprits": []}
    [finding] = reflow_findings(spec, data, page_url="u", state="iniziale", frame_url="u", width=NARROW)
    assert isinstance(finding, Finding)
    assert (finding.outcome, finding.selector, finding.sc) == (Outcome.FAILED, "html", "1.4.10")
    assert "500 px" in finding.message and "320×640" in finding.message
    assert finding.help_url.endswith("reflow.html") and finding.to_dict()["outcome"] == "failed"


def test_uncovered_tier_one_criterion_needs_manual_check():
    # Senza un controllo che lo copra, il Reflow non può risultare "nessun errore rilevato".
    status = {s.criterion.id: s.status for s in summarize([], covered={"1.1.1"})}
    assert status["1.1.1"] is ScStatus.NO_ERRORS
    assert status["1.4.10"] is ScStatus.MANUAL_CHECK
    # Senza informazioni sui motori vale la sola fascia, come prima.
    assert {s.criterion.id: s.status for s in summarize([])}["1.4.10"] is ScStatus.NO_ERRORS


def test_report_uses_the_criteria_declared_by_engines_and_measures():
    engines = [{"name": "axe-core", "version": "x", "criteria": ["1.1.1"]},
               {"name": "misure", "version": "y", "options": {"misure": ["R1"]}, "criteria": ["1.4.10"]}]
    report = build_report([], engines)
    status = {c["id"]: c["status"] for c in report["criteria"]}
    assert status["1.4.10"] == ScStatus.NO_ERRORS.value
    assert status["1.4.3"] == ScStatus.MANUAL_CHECK.value


# --- con browser: R1 e criterio 1.4.10 ----------------------------------------------


@pytest.mark.browser
def test_page_that_scrolls_horizontally_at_320px(browser_session):
    result = check_at_320(browser_session, "reflow-errori.html")
    # A 1280 la pagina sta nella finestra: nessun errore WCAG.
    assert measured(result, "R1").esito == OK and measured(result, "R1").elementi == []
    r1 = measured(result, "R1", "320")
    assert r1.esito == OLTRE_SOGLIA and r1.valore == r1.dettaglio["larghezza_contenuto"] - 320 > 500
    assert r1.elementi[:2] == ["#largo", "#cartina"]  # i più sporgenti per primi
    assert r1.dettaglio["scorre"] is True
    assert {e["selettore"]: e["bidimensionale"] for e in r1.dettaglio["elementi"]} == {
        "#largo": False, "#cartina": True, "#involucro-carta": True, "#con-carta": False,
    }
    # Errori WCAG 1.4.10, solo a 320: l'elemento fisso, quello tagliato dal contenitore e il
    # campo di testo non contano; il componente che scorre al suo interno è R2, non un errore.
    assert by_rule(result) == {"reflow-scorrimento-pagina": {"#largo", "#con-carta"},
                               "reflow-contenuto-bidimensionale": {"#cartina", "#involucro-carta"}}
    [wide] = [f for f in result.findings if f.selector == "#largo"]
    assert wide.outcome is Outcome.FAILED and "larghezza 900 px" in wide.message
    assert measured(result, "R2", "320").elementi == ["#scorre"]


@pytest.mark.browser
def test_page_that_fits_has_no_findings(browser_session):
    result = check_at_320(browser_session, "reflow-corretta.html")
    assert result.findings == []
    for width in ("1280", "320"):
        assert [measured(result, mid, width).esito for mid in ("R1", "R2", "R3")] == [OK, OK, OK]
    # Il menu fisso nascosto a lato è del tutto fuori dallo schermo: solo nel dettaglio di R3.
    assert measured(result, "R3", "320").dettaglio["del_tutto_fuori"] == 1


@pytest.mark.browser
def test_content_cut_off_when_the_page_does_not_scroll(browser_session):
    result = check_at_320(browser_session, "reflow-tagliata.html")
    r1 = measured(result, "R1", "320")
    assert r1.esito == OLTRE_SOGLIA and r1.dettaglio["scorre"] is False
    assert by_rule(result) == {"reflow-contenuto-tagliato": {"#tagliato"}}
    assert all(f.outcome is Outcome.CANT_TELL for f in result.findings)
    r3 = measured(result, "R3", "320")
    assert (r3.valore, r3.esito, r3.elementi) == (1, DA_VERIFICARE, ["#tagliato"])
    assert r3.dettaglio["del_tutto_fuori"] == 1


@pytest.mark.browser
def test_reflow_check_only_at_320(browser_session):
    # Alla base stretta ma non 320 (375) la pagina scorre: misura oltre soglia, nessun errore WCAG.
    plan = WidthPlan(parse_width("375"), [parse_width("375")], {"375"})
    result = check_page(browser_session, page_uri("reflow-errori.html"), [], plan=plan, measures=layout())
    assert measured(result, "R1", "375").esito == OLTRE_SOGLIA
    assert result.findings == []


# --- con browser: R2, R3, R10 -----------------------------------------------------------


@pytest.mark.browser
def test_inner_scrolling_components_are_classified(browser_session):
    result = check_page(browser_session, page_uri("scorrimenti-interni.html"), [], measures=layout())
    r2 = measured(result, "R2")
    assert (r2.valore, r2.esito) == (4, DA_VERIFICARE)
    assert r2.elementi[0] == "#testo"  # prima quelli da guardare
    kinds = {c["selettore"]: c["classificazione"] for c in r2.dettaglio["contenitori"]}
    assert kinds == {"#con-tabella": "tabella", "#linea": "componente_orizzontale",
                     "#carosello": "componente_orizzontale", "#testo": "non_classificato"}
    assert r2.dettaglio["per_classificazione"] == {"tabella": 1, "componente_orizzontale": 2, "non_classificato": 1}
    # Senza componenti non classificati l'esito è ok.
    fine = check_page(browser_session, page_uri("reflow-corretta.html"), [], measures=layout())
    assert (measured(fine, "R2").valore, measured(fine, "R2").esito) == (0, OK)


@pytest.mark.browser
def test_elements_cut_by_the_window_edge(browser_session):
    result = check_page(browser_session, page_uri("fuori-schermo.html"), [], measures=layout())
    r3 = measured(result, "R3")
    assert (r3.valore, r3.esito, r3.elementi) == (1, DA_VERIFICARE, ["#a-sinistra"])
    assert r3.dettaglio["del_tutto_fuori"] == 1  # il testo per i lettori di schermo
    # Il contenuto che esce a sinistra non fa scorrere la pagina.
    assert measured(result, "R1").esito == OK


@pytest.mark.browser
def test_meta_viewport_once_per_page(browser_session):
    [r10] = [m for m in active_measures() if isinstance(m, MetaViewport)]
    blocked = check_page(browser_session, page_uri("viewport-bloccato.html"), [], measures=[r10])
    [m] = blocked.measures
    assert (m.id, m.valore, m.esito, m.wcag) == ("R10", "width=1024, user-scalable=no", OLTRE_SOGLIA, "1.4.4")
    assert m.dettaglio == {"problemi": ["larghezza_fissa", "zoom_bloccato"], "tag": 2}
    assert blocked.findings == []  # collegato a 1.4.4, ma non è un errore WCAG

    def two_states(page, check):
        check("iniziale")
        check("dopo")

    fine = check_page(browser_session, page_uri("corretta.html"), [], two_states, measures=[r10])
    assert [(m.stato, m.esito) for m in fine.measures] == [("iniziale", OK)]  # una volta sola


# --- con browser: altri motori e copertura ---------------------------------------------


@pytest.mark.browser
def test_axe_declares_the_criteria_it_checks(browser_session):
    engine = AxeEngine()
    check_page(browser_session, page_uri("corretta.html"), [engine])
    covered = engine.covered_criteria()
    assert {"1.1.1", "1.4.3", "4.1.2"} <= covered
    assert "1.4.10" not in covered
    # css-orientation-lock (1.3.4) è sperimentale: conta solo se attivata.
    assert "1.3.4" not in covered
    enabled = AxeEngine(enable_rules=["css-orientation-lock"])
    check_page(browser_session, page_uri("corretta.html"), [enabled])
    assert "1.3.4" in enabled.covered_criteria()
    disabled = AxeEngine(disable_rules=["color-contrast"])
    check_page(browser_session, page_uri("corretta.html"), [disabled])
    assert "1.4.3" not in disabled.covered_criteria()


@pytest.mark.browser
def test_reflow_option_reports_the_criterion(axe_path, tmp_path, capsys):
    out = tmp_path / "out"
    code, _, _ = run_cli([page_uri("reflow-errori.html"), "--reflow", "--no-html", *browser_args(out)], capsys)
    assert code == 1  # errori bloccanti: la pagina scorre a 320 px
    report = json.loads((out / "report.json").read_text("utf-8"))
    [measures_engine] = [e for e in report["engines"] if e["name"] == "misure"]
    assert measures_engine["criteria"] == ["1.4.10"]
    assert "R1" in measures_engine["options"]["misure"]
    status = {c["id"]: c["status"] for c in report["criteria"]}
    assert status["1.4.10"] == ScStatus.ERRORS.value
    [page] = report["pages"]
    assert page["widths"] == ["1280", "320"]
    assert {(m["id"], m["larghezza"]) for m in page["measures"]} >= {("R1", "1280"), ("R1", "320"), ("R10", "1280")}
    assert page["fingerprint"]["hash_struttura"]
    reflow = [f for f in report["findings"] if f["sc"] == "1.4.10"]
    assert {f["engine"] for f in reflow} == {"misure"} and {f["width"] for f in reflow} == {"320"}


class ShrinksTheWindow:
    """Motore di prova che stringe la finestra e la rimette com'era (``resizes_page``)."""

    name = "stringe"
    version = "0"
    resizes_page = True

    def scan(self, page, page_url, state):
        original = page.viewport_size
        page.set_viewport_size({"width": 320, "height": 640})
        page.wait_for_timeout(100)
        page.set_viewport_size(original)
        page.wait_for_timeout(100)
        return []


_MENU_PAGE = """<!DOCTYPE html>
<html lang="it"><head><meta charset="utf-8"><title>Menu che si chiude</title></head><body><main>
<h1>Menu che si chiude quando cambia la larghezza</h1>
<button type="button" id="apri" aria-expanded="false">Menu</button>
<div id="pannello" hidden><button type="button" id="dettagli">Dettagli</button></div>
<p id="testo" hidden>Testo dei dettagli</p>
<script>
  const apri = document.getElementById("apri"), pannello = document.getElementById("pannello");
  apri.addEventListener("click", () => { pannello.hidden = false; apri.setAttribute("aria-expanded", "true"); });
  document.getElementById("dettagli").addEventListener("click", () => { document.getElementById("testo").hidden = false; });
  // Come molti menu: quando la finestra cambia dimensione si chiude.
  window.addEventListener("resize", () => { pannello.hidden = true; apri.setAttribute("aria-expanded", "false"); });
</script>
</main></body></html>
"""


@pytest.mark.browser
def test_exploration_restores_the_state_changed_by_the_check(browser_session, tmp_path):
    page_file = tmp_path / "index.html"
    page_file.write_text(_MENU_PAGE, encoding="utf-8")
    results, _ = explore_site(browser_session, [page_file.as_uri()], [ShrinksTheWindow()], ExploreConfig())
    checked = [s.path for s in results[0].steps if s.outcome is StepOutcome.CHECKED]
    # Il controllo chiude il menu: per provare "Dettagli" l'esplorazione lo riapre.
    assert "Menu → Dettagli" in checked
