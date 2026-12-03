"""Misure di tecnologia T1-T6 (docs/catena.md, §6): solo indizi."""

from __future__ import annotations

import base64

import pytest

from a11y_pipeline.measures import INDIZIO, OK, active_measures
from a11y_pipeline.responsive import MainBlock
from a11y_pipeline.runner import check_page
from a11y_pipeline.technology import TechMeasures, is_animated_gif, read_image
from a11y_pipeline.widths import WidthPlan, parse_width, parse_widths

from .conftest import PAGES, page_uri

MEDIA = PAGES / "media"


def tech() -> TechMeasures:
    [measure] = [m for m in active_measures() if isinstance(m, TechMeasures)]
    return measure


def by_id(result) -> dict:
    return {m.id: m for m in result.measures}


def test_animated_gif():
    assert is_animated_gif((MEDIA / "animata.gif").read_bytes())
    assert not is_animated_gif((MEDIA / "ferma.gif").read_bytes())
    assert not is_animated_gif(b"\x89PNG" + b"\x21\xF9\x04" * 2)  # non è una GIF


def test_read_inline_and_local_images():
    data = (MEDIA / "ferma.gif").read_bytes()
    uri = "data:image/gif;base64," + base64.b64encode(data).decode()
    assert read_image(None, uri) == data
    assert read_image(None, (MEDIA / "ferma.gif").resolve().as_uri()) == data


@pytest.mark.browser
def test_old_style_page(browser_session):
    result = check_page(browser_session, page_uri("vecchio-stile.html"), [], measures=[tech()])
    found = by_id(result)
    assert all(m.stato == "iniziale" and m.larghezza == "1280" for m in result.measures)
    t3 = found["T3"]
    assert (t3.valore, t3.esito) == (2, INDIZIO)
    assert {t["selettore"]: t["motivo"] for t in t3.dettaglio["tabelle"]} == {
        "#impaginazione": "tabelle_annidate", "#presentazione": "role=presentation",
    }
    t5 = found["T5"]
    # 3 tag (center, font, marquee) e 3 elementi con attributi superati (body, table, td).
    assert (t5.valore, t5.esito) == (6, INDIZIO)
    assert t5.dettaglio["tag"] == {"center": 1, "font": 1, "marquee": 1}
    assert t5.dettaglio["attributi"] == {"body[bgcolor]": 1, "table[bgcolor]": 1, "table[align]": 1, "td[align]": 1}
    t1 = found["T1"]
    assert t1.esito == INDIZIO
    families = {f["famiglia"]: f for f in t1.dettaglio["famiglie"]}
    assert families["Titoli"]["web"] and not families["Titoli"]["sistema"]  # @font-face caricato
    assert "Carattere Che Non Esiste" not in families  # conta la famiglia che il browser usa davvero
    assert sum(f["quota"] for f in t1.dettaglio["famiglie"]) == pytest.approx(100, abs=0.5)


@pytest.mark.browser
def test_image_buttons_and_gifs(browser_session):
    found = by_id(check_page(browser_session, page_uri("comandi.html"), [], measures=[tech()]))
    t6 = found["T6"]
    assert (t6.valore, t6.esito, set(t6.elementi)) == (2, INDIZIO, {"#avanti", "#cerca"})
    found = by_id(check_page(browser_session, page_uri("immagini.html"), [], measures=[tech()]))
    t4 = found["T4"]
    assert (t4.valore, t4.esito, t4.elementi) == (1, INDIZIO, ["#animata"])
    assert t4.dettaglio["animate"][0].endswith("animata.gif")


@pytest.mark.browser
def test_modern_page_has_no_signs_of_age(browser_session):
    found = by_id(check_page(browser_session, page_uri("moderna.html"), [], measures=[tech()]))
    assert {mid: (m.valore, m.esito) for mid, m in found.items() if mid != "T1"} == {
        "T3": (0, OK), "T4": (0, OK), "T5": (0, OK), "T6": (0, OK),  # la tabella di dati non è d'impaginazione
    }
    found = by_id(check_page(browser_session, page_uri("immagini-adattive.html"), [], measures=[tech()]))
    assert (found["T4"].valore, found["T4"].esito, found["T4"].dettaglio["ferme"]) == (0, OK, 1)


def _main_block() -> MainBlock:
    [measure] = [m for m in active_measures() if isinstance(m, MainBlock)]
    return measure


@pytest.mark.browser
@pytest.mark.parametrize("name, outcome", [("contenitore-fisso.html", INDIZIO), ("moderna.html", OK)])
def test_fixed_width_container(browser_session, name, outcome):
    plan = WidthPlan(parse_width("1280"), parse_widths("1280,1920"), {"1280"})
    result = check_page(browser_session, page_uri(name), [], plan=plan, measures=[_main_block()])
    # Si riporta una volta sola, alla seconda delle due larghezze.
    [t2] = [m for m in result.measures if m.id == "T2"]
    assert (t2.larghezza, t2.esito, t2.categoria) == ("1920", outcome, "tecnologia")
    if outcome == INDIZIO:
        assert t2.valore == 960 and t2.dettaglio["larghezza_a_1280"] == 960 and t2.elementi == ["#pagina"]
