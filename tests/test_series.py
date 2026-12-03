"""Confronto con il registro delle serie (docs/catena.md, §7)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from a11y_pipeline.series import (
    NON_CONFRONTATO,
    NUOVA,
    STESSA_SERIE,
    VARIANTE,
    Registry,
    RegistryError,
    Series,
    Thresholds,
    classify,
    compare,
    jaccard,
    load_registry,
    load_thresholds,
    novelties,
)

from .conftest import FIXTURES, PAGES, serve_directory
from .test_excel import browser_args, make_xlsx, run_cli

REGISTRY = FIXTURES / "serie" / "registro.yaml"
T = Thresholds()


def series(sid, risorse, struttura, categoria=None, detail=None) -> Series:
    return Series(id=sid, nome=None, categoria=categoria, risorse=frozenset(risorse),
                  struttura=frozenset(struttura), riferimento={}, reference_detail=detail)


def registry(*items: Series) -> Registry:
    return Registry(path=Path("registro.yaml"), anno="2026-27", series=list(items))


def fingerprint(risorse, struttura) -> dict:
    return {"risorse": list(risorse), "struttura": list(struttura)}


STRUCTURE = [f"div.a>p.x{n}" for n in "abcdefghij"]  # 10 coppie


# --- somiglianze e classificazione ------------------------------------------------------


def test_jaccard():
    assert jaccard({"a", "b"}, {"b", "c"}) == pytest.approx(1 / 3)
    assert jaccard({"a"}, set()) == 0.0
    assert jaccard(set(), set()) is None  # niente da confrontare: né 0 né 1


@pytest.mark.parametrize(
    "resources, structure, same, expected",
    [
        (1.0, 0.95, True, STESSA_SERIE),
        (1.0, 0.90, True, STESSA_SERIE),
        (1.0, 0.85, True, VARIANTE),  # stesse risorse, struttura un po' diversa
        (0.9, 0.95, False, VARIANTE),  # risorse diverse: mai stessa_serie
        (0.5, 0.10, False, VARIANTE),
        (0.1, 0.70, False, VARIANTE),
        (0.4, 0.60, False, NUOVA),
        (None, 0.95, True, STESSA_SERIE),  # nessuna risorsa da nessuna parte
        (None, None, True, NUOVA),
    ],
)
def test_classification(resources, structure, same, expected):
    assert classify(resources, structure, same, T) == expected


def test_thresholds_come_from_the_catalog(tmp_path):
    assert load_thresholds() == Thresholds()
    path = tmp_path / "misure.yaml"
    path.write_text("confronto_serie:\n  variante_risorse: 0.6\n", encoding="utf-8")
    assert load_thresholds(path).variante_risorse == 0.6 and load_thresholds(path).seconda_candidata == 0.10
    path.write_text("confronto_serie:\n  stessa: 0.6\n", encoding="utf-8")
    with pytest.raises(ValueError, match="sconosciute"):
        load_thresholds(path)


def test_comparison_with_the_most_similar_series():
    reg = registry(
        series("S01", ["./a.css", "/c/lib.js"], STRUCTURE, categoria="Linee del tempo"),
        series("S02", ["./b.css"], STRUCTURE[:3]),
    )
    # Stesse risorse, una coppia di struttura in più su 10: stessa serie.
    result = compare(fingerprint(["/c/lib.js", "./a.css"], STRUCTURE + ["div.a>img"]), "linee del tempo ",
                     [], [], reg, T)
    assert (result["serie"], result["classificazione"]) == ("S01", STESSA_SERIE)
    assert (result["somiglianza_risorse"], result["somiglianza_struttura"]) == (1.0, 0.909)
    assert result["risorse_in_piu"] == [] and result["risorse_in_meno"] == []
    assert result["categoria_diversa"] is False  # maiuscole e spazi non contano
    assert result["seconda_candidata"] is None
    assert result["novita"] is None  # senza dettaglio dell'oggetto di riferimento

    # Una risorsa in più: variante, con l'elenco delle differenze.
    variant = compare(fingerprint(["./a.css", "/c/lib.js", "./nuovo.js"], STRUCTURE), "Gallerie", [], [], reg, T)
    assert (variant["serie"], variant["classificazione"]) == ("S01", VARIANTE)
    assert variant["risorse_in_piu"] == ["./nuovo.js"] and variant["categoria_diversa"] is True

    # Niente in comune con nessuna serie: nuova, senza serie candidata.
    new = compare(fingerprint(["./x.css"], ["body>main"]), None, [], [], reg, T)
    assert (new["serie"], new["classificazione"], new["somiglianza_struttura"]) == (None, NUOVA, None)
    assert compare(fingerprint([], []), None, [], [], registry(), T)["classificazione"] == NUOVA

    # Senza impronta non si confronta.
    assert compare(None, None, [], [], reg, T) == {"classificazione": NON_CONFRONTATO,
                                                    "motivo": "impronta non calcolata"}


def test_second_candidate_when_two_series_are_close():
    reg = registry(series("S01", ["./a.css"], STRUCTURE[:8]), series("S02", ["./a.css"], STRUCTURE[2:]))
    result = compare(fingerprint(["./a.css"], STRUCTURE[:9]), None, [], [], reg, T)
    # S01: 8/9 = 0,889; S02: 7/10 = 0,7. Differenza 0,19: nessuna ambiguità.
    assert result["serie"] == "S01" and result["seconda_candidata"] is None
    reg = registry(series("S01", ["./a.css"], STRUCTURE[:8]), series("S02", ["./a.css"], STRUCTURE[1:9]))
    result = compare(fingerprint(["./a.css"], STRUCTURE[:9]), None, [], [], reg, T)
    # 8/9 per entrambe: a pari merito vale l'ordine del registro, e la seconda si segnala.
    assert result["serie"] == "S01"
    assert result["seconda_candidata"] == {"serie": "S02", "somiglianza_risorse": 1.0, "somiglianza_struttura": 0.889}


def wcag_group(rule, selector, esito="failed", third_party=False, sc="1.1.1") -> dict:
    return {"rule_id": rule, "selettore": selector, "esito": esito, "third_party": third_party, "wcag": sc}


def measure(mid, width, esito, state="iniziale") -> dict:
    return {"id": mid, "larghezza": width, "esito": esito, "stato": state}


def test_novelties_against_the_reference_object():
    reference = {
        "wcag": [wcag_group("image-alt", "#a img"), wcag_group("frame-title", "iframe", third_party=True)],
        "misure": [measure("R1", "320", "oltre_soglia"), measure("R3", "375", "ok")],
    }
    wcag = [
        wcag_group("image-alt", "#a img"),  # c'era già
        wcag_group("image-alt", "#b img"),  # stesso errore, altro elemento: novità
        wcag_group("color-contrast", "#a img", "cantTell", sc="1.4.3"),  # altro errore, stesso elemento
        wcag_group("frame-title", "iframe", third_party=True),  # di terzi: non conta
    ]
    measures = [
        measure("R1", "320", "oltre_soglia"),  # c'era già
        measure("R1", "375", "oltre_soglia"),
        measure("R1", "375", "oltre_soglia", state="Menu"),  # stessa misura e larghezza: una volta
        measure("R3", "375", "da_verificare"),  # nel riferimento era ok
        measure("U1", "1280", "ok"),
    ]
    assert novelties(wcag, measures, reference) == [
        {"fonte": "wcag", "rule_id": "image-alt", "selettore": "#b img", "wcag": "1.1.1", "esito": "failed"},
        {"fonte": "wcag", "rule_id": "color-contrast", "selettore": "#a img", "wcag": "1.4.3", "esito": "cantTell"},
        {"fonte": "misura", "id": "R1", "larghezza": "375", "esito": "oltre_soglia"},
        {"fonte": "misura", "id": "R3", "larghezza": "375", "esito": "da_verificare"},
    ]
    # Le novità si cercano solo verso una serie a cui l'oggetto appartiene.
    reg = registry(series("S01", ["./a.css"], STRUCTURE, detail=reference))
    same = compare(fingerprint(["./a.css"], STRUCTURE), None, wcag, measures, reg, T)
    assert len(same["novita"]) == 4
    new = compare(fingerprint(["./b.css"], STRUCTURE[:3]), None, wcag, measures, reg, T)
    assert new["classificazione"] == NUOVA and new["novita"] is None


# --- registro ----------------------------------------------------------------------------


def test_registry_file():
    reg = load_registry(REGISTRY)
    assert reg.anno == "2026-27" and [s.id for s in reg.series] == ["S01", "S02"]
    s01, s02 = reg.series
    # S01: impronta presa dal dettaglio dell'oggetto di riferimento.
    assert s01.risorse == {"./css/stile.css", "/serie/comune/libreria.min.js"} and len(s01.struttura) == 9
    assert s01.reference_detail["input_id"] == "Oggetti!2" and s01.categoria == "Linee del tempo"
    assert s02.reference_detail is None and s02.risorse == {"./stile.css"}
    info = reg.info(Thresholds())
    assert info["serie"] == 2 and info["con_dettaglio_di_riferimento"] == 1
    assert info["soglie"]["stessa_serie_struttura"] == 0.9


@pytest.mark.parametrize(
    "content, files, message",
    [
        ("anno: x\n", {}, "manca l'elenco"),
        ("serie:\n  - nome: senza id\n", {}, "non ha un id"),
        ("serie:\n  - {id: S1, impronta: {risorse: [], struttura: []}}\n"
         "  - {id: S1, impronta: {risorse: [], struttura: []}}\n", {}, "due volte"),
        ("serie:\n  - {id: S1}\n", {}, "manca l'impronta"),
        ("serie:\n  - {id: S1, impronta: {risorse: a.css, struttura: []}}\n", {}, "elenco di testi"),
        ("serie:\n  - {id: S1, oggetto_riferimento: {dettaglio: manca.json}}\n", {}, "non trovato"),
        ("serie:\n  - {id: S1, oggetto_riferimento: {dettaglio: d.json}}\n", {"d.json": '{"a": 1}'},
         "non è un dettaglio"),
        ("serie: [\n", {}, "formato non valido"),
    ],
)
def test_registry_errors(tmp_path, content, files, message):
    path = tmp_path / "registro.yaml"
    path.write_text(content, encoding="utf-8")
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    with pytest.raises(RegistryError, match=message):
        load_registry(path)
    with pytest.raises(RegistryError, match="non trovato"):
        load_registry(tmp_path / "altro.yaml")


def test_series_option_needs_an_excel_file(capsys):
    from a11y_pipeline.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["pagina.html", "--serie", str(REGISTRY)])
    assert exc.value.code == 2 and "--serie" in capsys.readouterr().err


def test_wrong_registry_stops_the_launch(tmp_path, capsys):
    from .test_excel import XLSX

    code, _, err = run_cli([XLSX, "--serie", tmp_path / "manca.yaml", "-o", tmp_path / "out"], capsys)
    assert code == 2 and "Registro delle serie" in err and "non trovato" in err
    assert not (tmp_path / "out").exists()  # fermato prima di aprire il browser


# --- lancio completo ---------------------------------------------------------------------


def read_csv(path) -> dict[str, dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {r["input_id"]: r for r in csv.DictReader(handle)}


@pytest.mark.browser
def test_launch_with_the_series_registry(axe_path, tmp_path, capsys):
    server, base = serve_directory(PAGES)
    try:
        path = make_xlsx(tmp_path / "oggetti.xlsx", [
            (f"{base}/serie/uno/index.html", "Linee del tempo"),  # l'oggetto di riferimento di S01
            (f"{base}/serie/due/index.html", "Gallerie"),  # stessa serie, con due novità
            (f"{base}/serie/altro/index.html", "Schede"),  # S02, senza dettaglio di riferimento
            (f"{base}/reflow-corretta.html", "Schede"),  # nessuna serie
        ])
        out = tmp_path / "out"
        code, stdout, err = run_cli([path, "--serie", REGISTRY, "--larghezze", "1280", *browser_args(out)], capsys)
    finally:
        server.shutdown()
    assert code == 1, err  # il contrasto di serie/due è un errore WCAG
    assert "Registro delle serie: registro.yaml, anno 2026-27, 2 serie." in err
    assert "Serie: stessa_serie: 3 · nuova: 1 · oggetti con novità: 1" in stdout

    rows = read_csv(out / "riepilogo.csv")
    summary = {k: (r["serie"], r["classificazione"], r["somiglianza_risorse"], r["somiglianza_struttura"],
                   r["novita"]) for k, r in rows.items()}
    assert summary == {
        "Oggetti!2": ("S01", STESSA_SERIE, "1.0", "1.0", "0"),
        "Oggetti!3": ("S01", STESSA_SERIE, "1.0", "1.0", "2"),
        "Oggetti!4": ("S02", STESSA_SERIE, "1.0", "1.0", ""),  # senza dettaglio: novità non calcolate
        "Oggetti!5": ("", NUOVA, "", "", ""),
    }

    detail = json.loads((out / "oggetti" / "Oggetti_3.json").read_text("utf-8"))
    comparison = detail["confronto_serie"]
    assert comparison["categoria_diversa"] is True and comparison["seconda_candidata"] is None
    assert comparison["novita"] == [
        {"fonte": "wcag", "rule_id": "color-contrast", "selettore": "#e > p", "wcag": "1.4.3", "esito": "failed"},
        {"fonte": "misura", "id": "U1", "larghezza": "1280", "esito": "oltre_soglia"},
    ]
    launch = json.loads((out / "lancio.json").read_text("utf-8"))
    assert launch["registro_serie"]["file"].endswith("registro.yaml")
    assert launch["registro_serie"]["anno"] == "2026-27" and launch["registro_serie"]["serie"] == 2
