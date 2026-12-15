"""Misure R7a (contenuti al passaggio del mouse) e R7b (trascinamenti), docs/catena.md §6."""

from __future__ import annotations

import pytest

from a11y_pipeline.measures import DA_VERIFICARE, OK, active_measures
from a11y_pipeline.pointer import PointerMeasures
from a11y_pipeline.runner import check_page
from a11y_pipeline.widths import WidthPlan, parse_width, parse_widths

from .conftest import page_uri


def pointer() -> list:
    return [m for m in active_measures() if isinstance(m, PointerMeasures)]


def by_state(result, mid: str) -> dict:
    return {m.stato: m for m in result.measures if m.id == mid}


@pytest.mark.browser
def test_hover_content_and_dragging(browser_session):
    def two_states(page, check):
        check("iniziale")
        page.click("#info")
        check("dopo")

    result = check_page(browser_session, page_uri("passaggio-mouse.html"), [], two_states, measures=pointer())
    r7a = by_state(result, "R7a")["iniziale"]
    assert (r7a.valore, r7a.esito, r7a.wcag) == (2, DA_VERIFICARE, "1.4.13")
    # Contano il sottomenu (solo :hover) e l'anteprima (solo mouseenter); il fumetto e il
    # pulsante Info si attivano anche con il focus.
    assert r7a.elementi == ["#menu", "#anteprima"]
    rules = {r["selettore"]: r["anche_con_focus"] for r in r7a.dettaglio["regole_css"]}
    assert rules == {".menu:hover .sotto": False, ".nota:hover .fumetto": True}  # non .pulsante:hover, .assente
    listeners = {h["selettore"]: h["anche_con_focus"] for h in r7a.dettaglio["ascoltatori"]}
    assert listeners == {"#anteprima": False, "#info": True}
    r7b = by_state(result, "R7b")["iniziale"]
    assert (r7b.valore, r7b.esito, r7b.wcag) == (3, DA_VERIFICARE, "2.5.7")
    assert set(r7b.elementi) == {"#carta", "#cursore", "#tocco"}  # il cursore del volume è un campo
    # Negli stati successivi solo gli elementi nuovi.
    assert (by_state(result, "R7a")["dopo"].valore, by_state(result, "R7b")["dopo"].valore) == (0, 0)


@pytest.mark.browser
def test_page_without_hover_content_or_dragging(browser_session):
    result = check_page(browser_session, page_uri("moderna.html"), [], measures=pointer())
    assert {m.id: (m.valore, m.esito) for m in result.measures} == {"R7a": (0, OK), "R7b": (0, OK)}
    assert by_state(result, "R7b")["iniziale"].dettaglio["ascoltatori_letti"] is True


@pytest.mark.browser
def test_only_at_1280(browser_session):
    plan = WidthPlan(parse_width("1280"), parse_widths("1280,320"), {"1280"})
    result = check_page(browser_session, page_uri("passaggio-mouse.html"), [], plan=plan, measures=pointer())
    assert {m.larghezza for m in result.measures} == {"1280"}
