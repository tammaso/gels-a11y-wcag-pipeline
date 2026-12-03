"""Più larghezze in un lancio (docs/catena.md, §4) e misure alle varie larghezze (§5)."""

from __future__ import annotations

import argparse

import pytest

from a11y_pipeline.cli import build_parser, width_plan
from a11y_pipeline.engines.axe import AxeEngine
from a11y_pipeline.measures import (
    DA_VERIFICARE,
    NON_MISURABILE,
    OK,
    OLTRE_SOGLIA,
    MeasureSpec,
    active_measures,
    covered_criteria,
    evaluate_threshold,
    load_specs,
)
from a11y_pipeline.runner import check_page
from a11y_pipeline.widths import NAMED, Width, WidthPlan, parse_width, parse_widths, width_for

from .conftest import page_uri


def names(widths) -> list[str]:
    return [w.name for w in widths]


# --- larghezze ---------------------------------------------------------------------


def test_named_widths_of_the_chain():
    assert names(parse_widths("tutte")) == ["320", "375", "768", "1024", "1280", "1920", "812h"]
    assert parse_width("320").size == (320, 640)
    assert parse_width("812h").size == (812, 375)
    assert parse_width("1920").size == (1920, 1080)


def test_width_lists_and_custom_sizes():
    assert names(parse_widths("320, 1280,320")) == ["320", "1280"]
    assert parse_width("1366x768") == Width("1366x768", 1366, 768)
    assert width_for((1280, 800)).name == "1280"  # la finestra di default ha il nome della tabella
    assert width_for((1280, 1024)).name == "1280x1024"
    with pytest.raises(ValueError, match="sconosciuta"):
        parse_widths("320,999")


def test_other_widths_follow_the_table_and_skip_the_base():
    plan = WidthPlan(parse_width("1280"), parse_widths("tutte"), {"1280", "320"})
    assert names(plan.others()) == ["320", "375", "768", "1024", "1920", "812h"]
    assert names(plan.all())[0] == "1280"
    assert WidthPlan.single(parse_width("1280")).others() == []
    described = {w["nome"]: w for w in plan.to_list({"320": ["R1"]})}
    assert described["1280"]["base"] and described["1280"]["motori_wcag"]
    assert described["320"] == {"nome": "320", "dimensione": "320x640", "base": False, "motori_wcag": True,
                                "misure": ["R1"]}
    assert described["375"]["motori_wcag"] is False


def plan_from(*argv: str, excel: bool = False) -> WidthPlan:
    args = build_parser().parse_args(["x.html", *argv])
    return width_plan(args, multi=excel)


def test_default_plans():
    # Uso autonomo: una sola larghezza, come prima.
    single = plan_from()
    assert names(single.all()) == ["1280"] and single.engine_widths == {"1280"}
    # Con un file Excel: tutte le larghezze, axe solo a 1280 e 320 (§4).
    chain = plan_from(excel=True)
    assert len(chain.all()) == len(NAMED) and chain.engine_widths == {"1280", "320"}
    # Con un elenco senza 320, axe solo alla base.
    assert plan_from("--larghezze", "375,768").engine_widths == {"1280"}
    assert plan_from("--larghezze", "320", "--larghezze-axe", "320").engine_widths == {"320"}
    assert plan_from("--viewport", "375x812").base.name == "375"
    # --reflow aggiunge la larghezza 320, dove R1 controlla anche il criterio 1.4.10; axe resta alla base.
    reflow = plan_from("--reflow")
    assert names(reflow.all()) == ["1280", "320"] and reflow.engine_widths == {"1280"}
    assert names(plan_from("--reflow", "--larghezze", "375").all()) == ["1280", "320", "375"]
    assert len(plan_from("--reflow", excel=True).all()) == len(NAMED)


def test_the_reflow_engine_is_gone(capsys):
    from a11y_pipeline.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["x.html", "--engine", "reflow"])
    assert exc.value.code == 2
    assert "--reflow" in capsys.readouterr().err


def test_unknown_width_is_a_usage_error():
    with pytest.raises(SystemExit) as exc:
        from a11y_pipeline.cli import main

        main(["x.html", "--larghezze", "321"])
    assert exc.value.code == 2


# --- misure: soglie e definizioni --------------------------------------------------


@pytest.mark.parametrize(
    "threshold, value, outcome",
    [
        ("<= 2", 2, OK),
        ("<= 2", 148, OLTRE_SOGLIA),
        (">= 16", 15.5, OLTRE_SOGLIA),
        (">= 16", 16, OK),
        ("< 1,3", 1.2, OK),
        ("== 0", 1, OLTRE_SOGLIA),
        ("45-90", 70, OK),
        ("45–90", 95, OLTRE_SOGLIA),
        ("presente con width=device-width", 1, None),  # la decide la misura
        (None, 3, None),
        ("<= 2", None, None),
    ],
)
def test_simple_thresholds(threshold, value, outcome):
    assert evaluate_threshold(threshold, value) == outcome


SPEC = MeasureSpec(id="X1", nome="larghezza_finestra", categoria="responsivita", larghezze=("320", "375"),
                   unita="px", soglia="<= 330")


def test_measure_result_format():
    m = SPEC.result(page_url="u", larghezza="375", stato="iniziale", valore=375, elementi=[f"#e{i}" for i in range(15)])
    assert m.esito == OLTRE_SOGLIA
    assert m.tag == "X1@375"
    data = m.to_dict()
    assert list(data) == ["id", "nome", "categoria", "fonte", "pagina", "larghezza", "stato", "valore", "unita",
                          "soglia", "esito", "wcag", "elementi", "dettaglio"]
    assert data["fonte"] == "misura" and len(data["elementi"]) == 10
    assert SPEC.not_measurable(page_url="u", larghezza="320", stato="iniziale", motivo="perché").dettaglio == {
        "motivo": "perché"
    }
    with pytest.raises(ValueError):
        MeasureSpec(id="X", nome="x", categoria="usabilita").result(page_url="u", larghezza="320", stato="s", valore=1)


def test_where_a_measure_runs():
    base, narrow = parse_width("1280"), parse_width("320")
    assert SPEC.applies_to(narrow, base) and not SPEC.applies_to(base, base)
    everywhere = MeasureSpec(id="X", nome="x", categoria="usabilita")
    assert everywhere.applies_to(base, base) and everywhere.applies_to(narrow, base)
    once = MeasureSpec(id="Y", nome="y", categoria="usabilita", larghezze="una_volta")
    assert once.applies_to(base, base) and not once.applies_to(narrow, base)
    assert once.runs_at(base, base, True) and not once.runs_at(base, base, False)
    every_state = MeasureSpec(id="Z", nome="z", categoria="usabilita", larghezze="base")
    assert every_state.runs_at(base, base, False) and not every_state.runs_at(narrow, base, True)


def test_criteria_covered_by_the_measures():
    r1 = MeasureSpec(id="R1", nome="r", categoria="responsivita", unita="px", soglia="<= 2", wcag="1.4.10",
                     errore_wcag_a=("320",))
    r10 = MeasureSpec(id="R10", nome="m", categoria="responsivita", larghezze="una_volta", wcag="1.4.4")

    class Group:
        specs = [r1, r10]

    base, narrow = parse_width("1280"), parse_width("320")
    assert r1.wcag_error_at(narrow) and not r1.wcag_error_at(base)
    # 1.4.10 è coperto solo se R1 gira a 320; R10 è collegato a 1.4.4 ma non ne dà errori.
    assert covered_criteria([Group()], [base, narrow], base) == {"1.4.10"}
    assert covered_criteria([Group()], [base], base) == set()


def test_catalog_file(tmp_path):
    specs = load_specs()
    assert list(specs) == [
        "R1", "R2", "R3", "R4a", "R4b", "R5", "R6a", "R6b", "R6c", "R7a", "R7b", "R8", "R9", "R10",
        "U1", "U2", "U3", "U4", "U5", "U6", "U7", "U8", "U9", "U10",
        "T1", "T2", "T3", "T4", "T5", "T6",
    ]
    assert specs["R1"].errore_wcag_a == ("320",) and specs["R1"].wcag == "1.4.10"
    assert specs["R10"].once and specs["U1"].larghezze == "base"
    assert specs["R8"].larghezze == ("812h", "375") and specs["U3"].wcag == "1.4.2"
    assert {s.categoria for s in specs.values() if s.id.startswith("T")} == {"tecnologia"}
    # Ogni misura del catalogo ha la sua implementazione, raggruppate per classe.
    groups = {type(m).__name__: [s.id for s in m.specs] for m in active_measures()}
    assert groups == {
        "LayoutMeasures": ["R1", "R2", "R3"],
        "TextMeasures": ["R4a", "R4b"],
        "ControlSize": ["R5"],
        "ImageMeasures": ["R6a", "R6b", "R6c"],
        "PointerMeasures": ["R7a", "R7b"],
        "FixedCoverage": ["R8"],
        "MainBlock": ["R9", "T2"],
        "MetaViewport": ["R10"],
        "PageEvents": ["U1", "U2"],
        "LoadMeasures": ["U3", "U6", "U7"],
        "EscapeCloses": ["U5"],
        "PageContent": ["U4", "U8", "U9", "U10"],
        "TechMeasures": ["T1", "T3", "T4", "T5", "T6"],
    }
    path = tmp_path / "misure.yaml"
    path.write_text(
        "misure:\n"
        "  - {id: R1, nome: scorrimento_orizzontale_pagina, categoria: responsivita, larghezze: tutte,\n"
        "     unita: px, soglia: '<= 2', wcag: '1.4.10'}\n"
        "  - {id: R10, nome: meta_viewport, categoria: responsivita, larghezze: una_volta}\n",
        encoding="utf-8",
    )
    specs = load_specs(path)
    assert specs["R1"].soglia == "<= 2" and specs["R1"].wcag == "1.4.10"
    assert specs["R10"].once
    path.write_text("misure:\n  - {id: Z, nome: z, categoria: estetica}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="categoria"):
        load_specs(path)
    path.write_text("misure:\n  - {id: Z, nome: z, categoria: usabilita, errore_wcag_a: ['320']}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="wcag"):
        load_specs(path)


# --- con browser -----------------------------------------------------------------


class WindowWidth:
    """Misura di prova: la larghezza interna della finestra al momento della misura."""

    def __init__(self, spec: MeasureSpec) -> None:
        self.specs = [spec]

    def run(self, page, page_url, width, state, specs):
        value = page.evaluate("() => window.innerWidth")
        scrolled = page.evaluate("() => window.scrollY")
        return [s.result(page_url=page_url, larghezza=width.name, stato=state, valore=value,
                         dettaglio={"scrollY": scrolled}) for s in specs]


class Once:
    def __init__(self) -> None:
        self.specs = [MeasureSpec(id="X2", nome="una_volta", categoria="tecnologia", larghezze="una_volta")]

    def run(self, page, page_url, width, state, specs):
        return [s.result(page_url=page_url, larghezza=width.name, stato=state, valore=1, esito=DA_VERIFICARE)
                for s in specs]


class Broken:
    def __init__(self) -> None:
        self.specs = [MeasureSpec(id="X3", nome="guasta", categoria="usabilita", larghezze=("320",))]

    def run(self, page, page_url, width, state, specs):
        raise RuntimeError("misura guasta\nseconda riga")


@pytest.mark.browser
def test_page_is_reloaded_at_each_width(browser_session):
    # Lo script della pagina sceglie il contenuto all'avvio: l'immagine senza alt c'è solo se la
    # pagina si apre già stretta. Ridimensionare la finestra non basterebbe.
    plan = WidthPlan(parse_width("1280"), parse_widths("1280,320"), {"1280", "320"})
    result = check_page(browser_session, page_uri("larghezze.html"), [AxeEngine()], plan=plan)
    assert result.error is None
    assert result.widths == ["1280", "320"]
    assert result.states == ["iniziale"]  # le altre larghezze non aggiungono stati
    image_alt = [f for f in result.findings if f.rule_id == "image-alt"]
    assert [(f.selector, f.width, f.state) for f in image_alt] == [("#solo-stretta", "320", "iniziale")]
    assert {f.width for f in result.findings} <= {"1280", "320"}


@pytest.mark.browser
def test_measures_run_only_where_needed(browser_session):
    plan = WidthPlan(parse_width("1280"), parse_widths("1280,320,375,768"), {"1280"})

    def two_states(page, check):
        check("iniziale")
        page.evaluate("() => window.scrollTo(0, 500)")
        check("in fondo")

    result = check_page(
        browser_session, page_uri("larghezze.html"), [], two_states, plan,
        [WindowWidth(SPEC), Once(), Broken()],
    )
    assert result.error is None
    # 768: niente da eseguire (né axe né misure), quindi la pagina non si riapre.
    assert result.widths == ["1280", "320", "375"]
    rows = [(m.id, m.larghezza, m.stato, m.valore, m.esito) for m in result.measures]
    assert ("X1", "320", "iniziale", 320, OK) in rows
    assert ("X1", "375", "iniziale", 375, OLTRE_SOGLIA) in rows
    assert not [r for r in rows if r[0] == "X1" and r[1] == "1280"]
    # "una_volta": alla base, solo nel primo stato.
    assert [r for r in rows if r[0] == "X2"] == [("X2", "1280", "iniziale", 1, DA_VERIFICARE)]
    [broken] = [m for m in result.measures if m.id == "X3"]
    assert broken.esito == NON_MISURABILE and broken.dettaglio == {"motivo": "misura guasta"}
    # Alle altre larghezze la pagina riparte dall'inizio.
    assert all(m.dettaglio["scrollY"] == 0 for m in result.measures if m.id == "X1")


def test_parser_accepts_the_new_options():
    args = build_parser().parse_args(["x.xlsx", "--larghezze", "tutte", "--larghezze-axe", "320", "--no-html"])
    assert isinstance(args, argparse.Namespace)
    assert (args.larghezze, args.larghezze_axe, args.no_html) == ("tutte", "320", True)
