"""Misure di usabilità U1-U10, docs/catena.md §6."""

from __future__ import annotations

import pytest

from a11y_pipeline.measures import NON_MISURABILE, OK, OLTRE_SOGLIA, active_measures
from a11y_pipeline.runner import check_page
from a11y_pipeline.usability import EscapeCloses, LoadMeasures, PageContent, PageEvents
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


# --- U3, U4, U6-U10 (punto 5 del §9) -----------------------------------------------------


def of_type(cls):
    [measure] = [m for m in active_measures() if isinstance(m, cls)]
    return measure


def only(result, mid: str):
    [m] = [m for m in result.measures if m.id == mid]
    return m


def test_load_measures_without_listeners_are_not_measurable():
    measure = of_type(LoadMeasures)
    rows = measure.run(object(), "u", BASE, "iniziale", measure.specs)
    assert {(m.id, m.esito) for m in rows} == {("U3", NON_MISURABILE), ("U6", NON_MISURABILE), ("U7", NON_MISURABILE)}


@pytest.mark.browser
def test_autoplay_weight_and_load_time(browser_session, pages_server):
    def two_states(page, check):
        check("iniziale")
        check("dopo")

    result = check_page(browser_session, f"{pages_server}/caricamento.html", [], two_states,
                        measures=[of_type(LoadMeasures)])
    assert result.error is None
    # Una volta sola: nello stato iniziale, alla larghezza di base.
    assert sorted((m.id, m.stato) for m in result.measures) == [("U3", "iniziale"), ("U6", "iniziale"),
                                                               ("U7", "iniziale")]
    u3 = only(result, "U3")
    assert (u3.valore, u3.esito, u3.wcag) == (1, OLTRE_SOGLIA, "1.4.2")  # l'audio muto non conta
    [playing] = u3.dettaglio["in_riproduzione"]
    assert playing["tag"] == "audio" and playing["src"].endswith("suono.wav")
    u6 = only(result, "U6")
    sizes = {p.name: p.stat().st_size for p in (PAGES / "media").iterdir()}
    assert u6.esito == OK and u6.valore > sizes["grande.png"] + sizes["suono.wav"]
    assert u6.dettaglio["per_tipo"]["image"] == {"richieste": 1, "byte": pytest.approx(sizes["grande.png"], abs=400)}
    assert u6.dettaglio["cache_disattivata"] is True
    u7 = only(result, "U7")
    assert u7.esito == OK and 0 < u7.valore <= 2500 and u7.dettaglio["load_ms"] is not None


@pytest.mark.browser
def test_page_without_autoplay(browser_session):
    result = check_page(browser_session, page_uri("moderna.html"), [], measures=[of_type(LoadMeasures)])
    assert (only(result, "U3").valore, only(result, "U3").esito) == (0, OK)


@pytest.mark.browser
def test_icon_only_controls(browser_session):
    result = check_page(browser_session, page_uri("comandi.html"), [], measures=[of_type(PageContent)])
    u4 = only(result, "U4")
    assert u4.esito == OK and u4.valore == 4  # indicazione: nessuna soglia
    kinds = {c["selettore"]: (c["tipo"], c["nome"]) for c in u4.dettaglio["comandi"]}
    # Il nome accessibile non basta; il testo per i lettori di schermo non è testo visibile.
    assert kinds == {"#chiudi": ("svg", "Chiudi"), "#avanti": ("immagine", "Avanti"), "#cerca": ("immagine", "Cerca"),
                     "#menu": ("simbolo", "")}


@pytest.mark.browser
def test_plugins_new_windows_and_justified_text(browser_session):
    def open_window(page, check):
        check("iniziale")
        with page.expect_popup() as popup:
            page.click("#apri")
        popup.value.close()
        check("aperta")

    result = check_page(browser_session, page_uri("vecchio-stile.html"), [], open_window,
                        measures=[of_type(PageContent)])
    u8 = {m.stato: m for m in result.measures if m.id == "U8"}["iniziale"]
    assert (u8.valore, u8.esito) == (3, OLTRE_SOGLIA)
    assert u8.elementi == ["#flash", "#filmato", "#scarica"]  # il param dentro object non conta due volte
    u9 = {m.stato: m for m in result.measures if m.id == "U9"}
    assert (u9["iniziale"].valore, u9["iniziale"].elementi) == (1, ["#esterno"])
    assert u9["aperta"].valore == 2 and u9["aperta"].dettaglio["window_open"] == ["about:blank"]
    result = check_page(browser_session, page_uri("testo-piccolo.html"), [], measures=[of_type(PageContent)])
    u10 = only(result, "U10")
    assert (u10.valore, u10.esito, u10.elementi) == (2, OLTRE_SOGLIA, ["#primo", "#secondo"])


@pytest.mark.browser
def test_modern_page_content(browser_session):
    # Testo giustificato con la sillabazione, nessun plugin, nessuna finestra nuova, comandi con testo.
    result = check_page(browser_session, page_uri("moderna.html"), [], measures=[of_type(PageContent)])
    assert {m.id: (m.valore, m.esito) for m in result.measures} == {
        "U4": (0, OK), "U8": (0, OK), "U9": (0, OK), "U10": (0, OK),
    }


# --- U5 (punto 6 del §9) -------------------------------------------------------------------


@pytest.mark.browser
def test_escape_closes_windows_opened_by_exploration(browser_session):
    from a11y_pipeline.explore import ExploreConfig, explore_site
    from a11y_pipeline.models import StepOutcome

    results, _ = explore_site(browser_session, [page_uri("finestre.html")], [], ExploreConfig(),
                              measures=[of_type(EscapeCloses)])
    [result] = results
    u5 = {m.stato: m for m in result.measures if m.id == "U5"}
    # Nessun risultato nello stato iniziale: la barra laterale fissa c'era già.
    assert set(u5) == {"Guida", "Avviso", "Informazioni"}
    assert (u5["Guida"].valore, u5["Guida"].esito) == (0, OK)
    assert u5["Guida"].dettaglio["finestre"] == [{"selettore": "#guida", "tipo": "role_dialog", "chiusa": True}]
    assert (u5["Informazioni"].valore, u5["Informazioni"].esito) == (0, OK)  # <dialog> con showModal()
    assert (u5["Avviso"].valore, u5["Avviso"].esito, u5["Avviso"].elementi) == (1, OLTRE_SOGLIA, ["#avviso"])
    assert u5["Avviso"].dettaglio["finestre"][0]["tipo"] == "elemento_fisso"
    # Esc ha chiuso le finestre, ma l'esplorazione ha riaperto la pagina e provato ogni comando.
    assert [s.outcome for s in result.steps] == [StepOutcome.CHECKED] * 3


@pytest.mark.browser
def test_escape_closes_the_window_opened_inside_an_open_one(browser_session):
    from a11y_pipeline.explore import ExploreConfig, explore_site

    results, _ = explore_site(browser_session, [page_uri("finestre-annidate.html")], [], ExploreConfig(),
                              measures=[of_type(EscapeCloses)])
    [u5] = [m for m in results[0].measures if m.id == "U5"]
    # La scheda era aperta già all'inizio: conta solo il visore, che Esc chiude.
    assert (u5.stato, u5.valore, u5.esito) == ("Ingrandisci", 0, OK)
    assert u5.dettaglio["finestre"] == [
        {"selettore": "#visore", "tipo": "role_dialog", "chiusa": True},
    ]


@pytest.mark.browser
def test_escape_check_only_during_exploration(browser_session):
    # Con uno scenario scritto a mano Esc chiuderebbe la finestra e lo interromperebbe.
    def open_window(page, check):
        check("iniziale")
        page.click("#apri-avviso")
        check("avviso")
        assert page.is_visible("#avviso")

    result = check_page(browser_session, page_uri("finestre.html"), [], open_window,
                        measures=[of_type(EscapeCloses)])
    assert result.error is None and result.measures == []
