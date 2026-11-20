"""Esplorazione automatica: indirizzi e ambito (senza browser) e un sito di prova (con browser)."""

import pytest

from a11y_pipeline.engines.axe import AxeEngine
from a11y_pipeline.explore import (
    Candidate,
    ExploreConfig,
    default_scope,
    explore_site,
    in_scope,
    is_non_html,
    normalize_url,
)
from a11y_pipeline.models import StepOutcome
from a11y_pipeline.report import build_report, render_html

from .conftest import FIXTURES, serve_directory

SITE = FIXTURES / "sito"


# --- senza browser -----------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://Sito.it/demo/index.html#contenuto", "https://sito.it/demo/index.html"),
        ("https://sito.it/demo/index.html#/periodi/arte", "https://sito.it/demo/index.html#/periodi/arte"),
        ("https://sito.it/demo/index.html#!/tappa", "https://sito.it/demo/index.html#!/tappa"),
        ("https://sito.it/demo/index.html#/", "https://sito.it/demo/index.html"),
        ("https://sito.it", "https://sito.it/"),
        ("mailto:info@sito.it", None),
        ("javascript:void(0)", None),
    ],
)
def test_normalize_url(url, expected):
    assert normalize_url(url) == expected


def test_default_scope_is_the_folder():
    assert default_scope("https://sito.it/demo/index.html") == "https://sito.it/demo/"
    assert default_scope("https://sito.it/demo/") == "https://sito.it/demo/"
    scope = [default_scope("https://sito.it/demo/index.html")]
    assert in_scope("https://sito.it/demo/altra.html", scope)
    assert not in_scope("https://sito.it/altro/index.html", scope)


def test_non_html_documents():
    assert is_non_html("https://sito.it/guida.PDF")
    assert not is_non_html("https://sito.it/pagina.html")
    assert not is_non_html("https://sito.it/cartella/")


def _link(href_attr, role="link", toggles=False):
    return Candidate(role=role, name="x", occurrence=0, tag="a", kind="semantico",
                     href="https://sito.it/" + href_attr, href_attr=href_attr, toggles=toggles)


def test_links_and_commands_are_told_apart():
    assert _link("pagina.html").classify() == "link"
    assert _link("#/sezione").classify() == "link"
    assert _link("#contenuto").classify() == "ignore"
    assert _link("#").classify() == "action"
    assert _link("javascript:apri()").classify() == "action"
    assert _link("#menu", toggles=True).classify() == "action"
    assert _link("pagina.html", role="tab").classify() == "action"
    button = Candidate(role="button", name="Apri", occurrence=0, tag="button", kind="semantico")
    assert button.classify() == "action"


# --- con browser -------------------------------------------------------------


@pytest.fixture(scope="module")
def explored(browser_session):
    start = (SITE / "index.html").resolve().as_uri()
    results, summary = explore_site(browser_session, [start], [AxeEngine()], ExploreConfig())
    return results, summary


def _page(results, suffix):
    matches = [r for r in results if r.url.endswith(suffix)]
    assert matches, f"pagina non esplorata: {suffix} (esplorate: {[r.url for r in results]})"
    return matches[0]


def _selectors(result, rule_id="image-alt"):
    return {f.selector for f in result.findings if f.rule_id == rule_id}


def _steps(result, outcome):
    return {s.path for s in result.steps if s.outcome is outcome}


@pytest.mark.browser
def test_exploration_finds_pages_and_routes(explored):
    results, summary = explored
    home = _page(results, "index.html")
    assert all(r.error is None for r in results)
    # la pagina 2 e la "pagina" #/sezione-a sono collegate solo dal menu chiuso
    assert "#img-pagina2" in _selectors(_page(results, "pagina2.html"))
    assert "#img-sezione-a" in _selectors(_page(results, "index.html#/sezione-a"))
    assert len(results) == 3
    assert summary.external_links == ["https://example.org/"]
    assert [u.rsplit("/", 1)[-1] for u in summary.non_html_links] == ["documento.pdf"]
    assert summary.limit_reached == []
    assert "Sezioni" in _steps(home, StepOutcome.CHECKED)


@pytest.mark.browser
def test_exploration_checks_hidden_states(explored):
    results, _ = explored
    home = _page(results, "index.html")
    assert {"#img-finestra", "#img-curiosita"} <= _selectors(home)
    dialog_errors = [f for f in home.findings if f.selector == "#img-finestra"]
    assert {f.state for f in dialog_errors} == {"Informazioni"}
    # dentro la finestra si prova anche il comando comparso con l'apertura
    assert "Informazioni → Chiudi" in _steps(home, StepOutcome.NO_CHANGE)
    assert "Mostra una curiosità" in _steps(home, StepOutcome.CHECKED)


@pytest.mark.browser
def test_dialog_form_is_not_a_submission_and_same_command_is_tried_once(explored):
    results, _ = explored
    home = _page(results, "index.html")
    assert "Aiuto" in _steps(home, StepOutcome.CHECKED)
    # il "Chiudi" di <form method="dialog"> non è escluso; è già stato provato nella prima finestra
    assert "Aiuto → Chiudi" in _steps(home, StepOutcome.SAME_PAGE)


@pytest.mark.browser
def test_moving_elements_are_clicked_anyway(explored):
    results, _ = explored
    home = _page(results, "index.html")
    assert "#img-mobile" in _selectors(home)
    moving = [s for s in home.steps if s.path == "Segnaposto mobile"]
    assert moving[0].outcome is StepOutcome.CHECKED
    assert "clic simulato" in moving[0].detail


@pytest.mark.browser
def test_browser_state_is_reset_at_every_reopening(explored):
    results, _ = explored
    home = _page(results, "index.html")
    # la preferenza salvata con "Tema scuro" vale solo nello stato in cui la si attiva
    assert {f.state for f in home.findings if f.selector == "#img-tema"} == {"Tema scuro"}
    assert "#img-tema" not in _selectors(_page(results, "pagina2.html"))


_SLOW_PAGE = r"""<!DOCTYPE html>
<html lang="it"><head><meta charset="utf-8"><title>Pannello lento</title></head><body><main>
<h1>Pannello lento</h1>
<button type="button" id="apri">Apri pannello</button>
<button type="button" id="altro">Altro</button>
<p id="testo-altro" hidden>Altro contenuto</p>
<div id="pannello" hidden>
  <button type="button" id="lento">Pulsante lento</button>
  <div id="dettaglio" hidden><img id="img-lento" src="data:image/gif;base64,R0lGODlhAQABAIAAAP///wAAACH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==" width="20" height="20"></div>
</div>
<script>
  // Il cookie conta le aperture: dalla seconda in poi il pulsante compare solo dopo un secondo,
  // come i segnaposti di una mappa che si sta ancora muovendo quando la pagina viene riaperta.
  const aperture = Number((document.cookie.match(/aperture-lento=(\d+)/) || [0, 0])[1]);
  document.cookie = "aperture-lento=" + (aperture + 1);
  document.getElementById("apri").addEventListener("click", () => {
    document.getElementById("pannello").hidden = false;
    if (aperture >= 1) {
      const lento = document.getElementById("lento");
      lento.style.visibility = "hidden";
      setTimeout(() => { lento.style.visibility = "visible"; }, 1000);
    }
  });
  document.getElementById("altro").addEventListener("click", () => { document.getElementById("testo-altro").hidden = false; });
  document.getElementById("lento").addEventListener("click", () => { document.getElementById("dettaglio").hidden = false; });
</script>
</main></body></html>
"""


@pytest.mark.browser
def test_command_hidden_for_a_while_after_reopening_is_waited_for(browser_session, tmp_path):
    (tmp_path / "index.html").write_text(_SLOW_PAGE, encoding="utf-8")
    server, base = serve_directory(tmp_path)
    try:
        results, _ = explore_site(browser_session, [f"{base}/index.html"], [AxeEngine()], ExploreConfig())
    finally:
        server.shutdown()
    page = results[0]
    assert "Apri pannello → Pulsante lento" in _steps(page, StepOutcome.CHECKED)
    assert "#img-lento" in _selectors(page)


_TIMED_PAGE = """<!DOCTYPE html>
<html lang="it"><head><meta charset="utf-8"><title>Pagina che cambia da sola</title></head><body><main>
<h1>Pagina che cambia da sola</h1>
<button type="button" id="apri">Apri pannello</button>
<button type="button" id="altro">Altro</button>
<p id="testo-altro" hidden>Altro contenuto</p>
<div id="pannello" hidden></div>
<script>
  // Come un'animazione iniziale: quello che compare dipende da quanto tempo è passato dal caricamento.
  document.getElementById("apri").addEventListener("click", () => {
    const nome = performance.now() > 800 ? "Pulsante tardi" : "Pulsante presto";
    const pannello = document.getElementById("pannello");
    pannello.innerHTML = '<button type="button" id="interno">' + nome + '</button><p id="esito" hidden>Esito</p>';
    pannello.hidden = false;
    document.getElementById("interno").addEventListener("click", () => { document.getElementById("esito").hidden = false; });
  });
  document.getElementById("altro").addEventListener("click", () => { document.getElementById("testo-altro").hidden = false; });
</script>
</main></body></html>
"""


class _SlowEngine:
    """Motore finto: il controllo dura più di un secondo, come axe su una pagina vera."""

    name = "lento"
    version = "0"

    def scan(self, page, page_url, state):
        page.wait_for_timeout(1_200)
        return []


@pytest.mark.browser
def test_clicks_are_replayed_at_the_same_time_since_load(browser_session, tmp_path):
    page_file = tmp_path / "index.html"
    page_file.write_text(_TIMED_PAGE, encoding="utf-8")
    results, _ = explore_site(browser_session, [page_file.as_uri()], [_SlowEngine()], ExploreConfig())
    page = results[0]
    # "Apri pannello" è cliccato la prima volta dopo il controllo iniziale (oltre 1 s): ripetendo
    # il clic subito dopo il caricamento comparirebbe "Pulsante presto" e lo stato sarebbe un altro.
    assert "Apri pannello → Pulsante tardi" in _steps(page, StepOutcome.CHECKED)


@pytest.mark.browser
def test_exploration_never_clicks_risky_commands_or_submits_forms(explored):
    results, _ = explored
    home = _page(results, "index.html")
    assert {"#img-eliminato", "#img-inviato"}.isdisjoint(_selectors(home))
    excluded = {s.path: s.detail for s in home.steps if s.outcome is StepOutcome.EXCLUDED}
    assert excluded["Elimina tutto"] == "nome a rischio"
    assert excluded["Conferma"] == "invierebbe un modulo"


@pytest.mark.browser
def test_shared_header_is_explored_once(explored):
    results, _ = explored
    second = _page(results, "pagina2.html")
    assert "Sezioni" in _steps(second, StepOutcome.ELSEWHERE)


@pytest.mark.browser
def test_report_includes_coverage(explored):
    results, summary = explored
    report = build_report(results, [{"name": "axe-core", "version": "x"}], summary.to_dict())
    assert report["exploration"]["states_checked"] == summary.states_checked
    assert all("exploration" in page for page in report["pages"])
    html = render_html(report)
    assert "Esplorazione automatica" in html
    assert "documento.pdf" in html


@pytest.mark.browser
def test_limits_stop_exploration_and_are_reported(browser_session):
    start = (SITE / "index.html").resolve().as_uri()
    results, summary = explore_site(browser_session, [start], [AxeEngine()], ExploreConfig(max_states=2))
    assert summary.states_checked == 2
    assert "stati" in summary.limit_reached
    assert summary.pages_not_checked  # pagina 2 e #/sezione-a trovate ma non controllate
    home = results[0]
    assert any(s.outcome is StepOutcome.LIMIT for s in home.steps)


@pytest.mark.browser
def test_exclusion_selector(browser_session):
    start = (SITE / "index.html").resolve().as_uri()
    config = ExploreConfig(exclude_selectors=["#apri-finestra"], max_pages=1)
    results, _ = explore_site(browser_session, [start], [AxeEngine()], config)
    assert "#img-finestra" not in _selectors(results[0])
    with pytest.raises(ValueError):
        explore_site(browser_session, [start], [AxeEngine()], ExploreConfig(exclude_selectors=["[[non valido"]))
