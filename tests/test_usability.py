"""Misure di usabilità U1 (risorse mancanti) e U2 (errori di script), docs/catena.md §6."""

from __future__ import annotations

import pytest

from a11y_pipeline.measures import NON_MISURABILE, OK, OLTRE_SOGLIA, active_measures
from a11y_pipeline.runner import check_page
from a11y_pipeline.usability import PageEvents
from a11y_pipeline.widths import WidthPlan, parse_width, parse_widths

from .conftest import PAGES, page_uri, serve_directory

BASE = parse_width("1280")


def page_events() -> PageEvents:
    [measure] = [m for m in active_measures() if isinstance(m, PageEvents)]
    return measure


def by_state(result, mid: str) -> dict:
    return {m.stato: m for m in result.measures if m.id == mid}


@pytest.fixture(scope="module")
def pages_server():
    """Le pagine di prova servite in HTTP: le risorse mancanti rispondono 404."""
    server, base = serve_directory(PAGES)
    yield base
    server.shutdown()


def test_page_without_listeners_is_not_measurable():
    measure = page_events()
    rows = measure.run(object(), "u", BASE, "iniziale", measure.specs)
    assert [(m.id, m.esito) for m in rows] == [("U1", NON_MISURABILE), ("U2", NON_MISURABILE)]
    assert rows[0].dettaglio["motivo"]


@pytest.mark.browser
def test_missing_resources(browser_session, pages_server):
    def show_photo(page, check):
        check("iniziale")
        page.click("#mostra")
        page.wait_for_timeout(300)
        check("foto")

    plan = WidthPlan(BASE, parse_widths("1280,320"), {"1280"})
    result = check_page(browser_session, f"{pages_server}/risorse-mancanti.html", [], show_photo, plan,
                        [page_events()])
    assert result.error is None
    u1 = by_state(result, "U1")
    assert (u1["iniziale"].valore, u1["iniziale"].esito) == (3, OLTRE_SOGLIA)
    found = {(r["url"].rsplit("/", 1)[1], r["stato"], r["tipo"]) for r in u1["iniziale"].dettaglio["risorse"]}
    # La chiamata di dati (fetch) che non va a buon fine non è una risorsa di U1.
    assert found == {("manca.css", 404, "stylesheet"), ("manca.js", 404, "script"), ("manca.png", 404, "image")}
    # In ogni stato solo le risorse nuove.
    assert [r["url"].rsplit("/", 1)[1] for r in u1["foto"].dettaglio["risorse"]] == ["foto-mancante.jpg"]
    # I messaggi della console sulle risorse non caricate non sono errori di script.
    assert {(m.stato, m.valore, m.esito) for m in by_state(result, "U2").values()} == {("iniziale", 0, OK),
                                                                                    ("foto", 0, OK)}
    # Solo alla larghezza di base.
    assert {m.larghezza for m in result.measures} == {"1280"}


@pytest.mark.browser
def test_page_without_missing_resources(browser_session, pages_server):
    # (corretta.html no: la sua foto.png non c'è, e U1 la trova)
    result = check_page(browser_session, f"{pages_server}/reflow-corretta.html", [], measures=[page_events()])
    assert [(m.id, m.valore, m.esito) for m in result.measures] == [("U1", 0, OK), ("U2", 0, OK)]


@pytest.mark.browser
def test_script_errors(browser_session):
    def start(page, check):
        check("iniziale")
        page.click("#avvia")
        page.wait_for_timeout(100)
        check("avviato")

    result = check_page(browser_session, page_uri("errori-script.html"), [], start, measures=[page_events()])
    u2 = by_state(result, "U2")
    assert (u2["iniziale"].valore, u2["iniziale"].esito) == (2, OLTRE_SOGLIA)
    errors = u2["iniziale"].dettaglio["errori"]
    assert sorted(e["tipo"] for e in errors) == ["console", "eccezione"]  # console.log e warn non contano
    [exception] = [e for e in errors if e["tipo"] == "eccezione"]
    assert "funzioneCheNonEsiste" in exception["messaggio"]
    [console] = [e for e in errors if e["tipo"] == "console"]
    assert console["messaggio"] == "Configurazione mancante" and console["origine"].endswith("errori-script.html:14")
    # Dopo il clic, solo l'errore nuovo.
    [after] = u2["avviato"].dettaglio["errori"]
    assert after["tipo"] == "eccezione" and "null" in after["messaggio"]


@pytest.mark.browser
def test_reopened_page_does_not_repeat_the_errors(browser_session):
    # L'esplorazione riapre la pagina per raggiungere gli altri stati: gli errori del caricamento
    # restano a quello stato e non si ripetono.
    measure = page_events()
    url = page_uri("errori-script.html")
    for expected in (2, 0):
        page = browser_session.open(url, setup=[measure.attach])
        try:
            rows = measure.run(page, url, BASE, "iniziale", measure.specs)
        finally:
            page.close()
        assert {m.id: m.valore for m in rows}["U2"] == expected
    assert measure._events == {}  # gli ascoltatori delle pagine chiuse non restano in memoria
