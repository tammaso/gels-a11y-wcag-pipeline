"""Motore reflow (WCAG 1.4.10): misura a 320 px e copertura dei criteri nel report."""

import pytest

from a11y_pipeline.engines import get_engine
from a11y_pipeline.engines.axe import AxeEngine
from a11y_pipeline.engines.reflow import ReflowEngine
from a11y_pipeline.explore import ExploreConfig, explore_site
from a11y_pipeline.models import Finding, Outcome, ScStatus, StepOutcome
from a11y_pipeline.report import build_report, summarize
from a11y_pipeline.runner import check_page

from .conftest import page_uri


def by_rule(result) -> dict[str, set[str]]:
    rules: dict[str, set[str]] = {}
    for f in result.findings:
        assert f.sc == "1.4.10"
        rules.setdefault(f.rule_id, set()).add(f.selector)
    return rules


# --- senza browser -----------------------------------------------------------


def test_reflow_is_a_registered_engine():
    engine = get_engine("reflow", settle_ms=0)
    assert isinstance(engine, ReflowEngine)
    assert engine.covered_criteria() == {"1.4.10"}
    assert engine.run_options() == {"viewport": "320x256"}


def test_scroll_without_identified_element_is_still_an_error():
    data = {"viewportWidth": 320, "contentWidth": 500, "pageScroll": 180,
            "outside": [], "outsideTotal": 0, "containers": [], "containersTotal": 0}
    [finding] = ReflowEngine().findings_from(data, page_url="u", state="iniziale", frame_url="u")
    assert finding.outcome is Outcome.FAILED
    assert finding.selector == "html"
    assert "500 px" in finding.message


def test_uncovered_tier_one_criterion_needs_manual_check():
    # Senza un motore che lo controlli, il Reflow non può risultare "nessun errore rilevato".
    status = {s.criterion.id: s.status for s in summarize([], covered={"1.1.1"})}
    assert status["1.1.1"] is ScStatus.NO_ERRORS
    assert status["1.4.10"] is ScStatus.MANUAL_CHECK
    # Senza informazioni sui motori vale la sola fascia, come prima.
    assert {s.criterion.id: s.status for s in summarize([])}["1.4.10"] is ScStatus.NO_ERRORS


def test_report_uses_the_criteria_declared_by_engines():
    engines = [{"name": "axe-core", "version": "x", "criteria": ["1.1.1"]},
               {"name": "reflow", "version": "y", "criteria": ["1.4.10"]}]
    report = build_report([], engines)
    status = {c["id"]: c["status"] for c in report["criteria"]}
    assert status["1.4.10"] == ScStatus.NO_ERRORS.value
    assert status["1.4.3"] == ScStatus.MANUAL_CHECK.value


# --- con browser ---------------------------------------------------------------


@pytest.mark.browser
def test_page_that_scrolls_horizontally_at_320px(browser_session):
    result = check_page(browser_session, page_uri("reflow-errori.html"), [ReflowEngine(settle_ms=100)])
    assert result.error is None
    rules = by_rule(result)
    assert rules["reflow-scorrimento-pagina"] == {"#largo"}
    assert rules["reflow-contenuto-bidimensionale"] == {"#cartina"}
    assert rules["reflow-scorrimento-componente"] == {"#scorre"}
    selectors = {f.selector for f in result.findings}
    assert not selectors & {"#tagliato-dentro", "#fisso"}
    assert not any("textarea" in s for s in selectors)
    failed = [f for f in result.findings if f.outcome is Outcome.FAILED]
    assert all("900 px" in f.message for f in failed)


@pytest.mark.browser
def test_page_that_fits_has_no_findings(browser_session):
    result = check_page(browser_session, page_uri("reflow-corretta.html"), [ReflowEngine(settle_ms=100)])
    assert result.error is None
    assert result.findings == []


@pytest.mark.browser
def test_content_cut_off_when_the_page_does_not_scroll(browser_session):
    result = check_page(browser_session, page_uri("reflow-tagliata.html"), [ReflowEngine(settle_ms=100)])
    assert by_rule(result) == {"reflow-contenuto-tagliato": {"#tagliato"}}
    assert all(f.outcome is Outcome.CANT_TELL for f in result.findings)


@pytest.mark.browser
def test_window_size_is_restored_after_the_check(browser_session):
    page = browser_session.open(page_uri("reflow-errori.html"))
    try:
        before = page.viewport_size
        ReflowEngine(settle_ms=0).scan(page, page.url, "iniziale")
        assert page.viewport_size == before
    finally:
        page.close()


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
    results, _ = explore_site(browser_session, [page_file.as_uri()], [ReflowEngine(settle_ms=100)], ExploreConfig())
    checked = [s.path for s in results[0].steps if s.outcome is StepOutcome.CHECKED]
    # Il controllo a 320 px chiude il menu: per provare "Dettagli" l'esplorazione lo riapre.
    assert "Menu → Dettagli" in checked


def test_findings_are_in_the_common_format():
    data = {"viewportWidth": 320, "contentWidth": 900, "pageScroll": 580, "outsideTotal": 1, "containersTotal": 0,
            "containers": [], "outside": [{"selector": "#x", "html": "<div id=\"x\">", "tag": "div", "role": "",
                                           "left": 8, "right": 908, "width": 900, "twoD": False}]}
    [finding] = ReflowEngine().findings_from(data, page_url="u", state="iniziale", frame_url="u")
    assert isinstance(finding, Finding)
    assert finding.to_dict()["outcome"] == "failed"
    assert finding.help_url.endswith("reflow.html")
