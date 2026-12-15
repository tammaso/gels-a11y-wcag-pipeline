"""Impronta del modello (docs/catena.md, §7)."""

from __future__ import annotations

import pytest

from a11y_pipeline.fingerprint import clean_file_name, fingerprint_from, resource_path
from a11y_pipeline.runner import check_page

from .conftest import page_uri

PAGE = "https://www.esempio.it/edizioni/arte/93/index.html"


@pytest.mark.parametrize(
    "name, cleaned",
    [
        ("jquery-1.8.3.min.js", "jquery.min.js"),
        ("jquery.1.8.3.js", "jquery.js"),
        ("jquery-ui-1.12.1.custom.min.js", "jquery-ui.custom.min.js"),
        ("d3.v5.min.js", "d3.min.js"),
        ("app.3f2a9c1b.js", "app.js"),
        ("main-0a1b2c3d4e.css", "main.css"),
        ("bootstrap.min.css", "bootstrap.min.css"),
        ("es5-shim.js", "es5-shim.js"),
        ("decade-facade.css", "decade-facade.css"),  # lettere esadecimali senza cifre: non è un hash
        ("index-DWBZRyHj.css", "index.css"),  # Vite
        ("index-T1Zqig9U.js", "index.js"),
        ("plugin-TweenMax.min.js", "plugin-TweenMax.min.js"),  # una parola, non un hash
        ("bootstrap-datepicker.js", "bootstrap-datepicker.js"),
    ],
)
def test_versions_and_hashes_are_removed_from_file_names(name, cleaned):
    assert clean_file_name(name) == cleaned


@pytest.mark.parametrize(
    "url, path",
    [
        # Nella cartella della pagina: relativo, così due oggetti della stessa serie coincidono.
        ("https://www.esempio.it/edizioni/arte/93/css/stile.css?v=3", "./css/stile.css"),
        ("https://www.esempio.it/edizioni/comune/js/3.2.1/jquery-3.2.1.min.js", "/edizioni/comune/js/*/jquery.min.js"),
        ("https://www.esempio.it/edizioni/comune/v2/app.js#x", "/edizioni/comune/*/app.js"),
        ("https://cdn.altro.com/lib.js", None),  # altro sito
        ("data:text/javascript,1", None),
    ],
)
def test_resource_paths(url, path):
    assert resource_path(url, PAGE) == path


def test_fingerprint_is_sorted_and_hashed():
    data = {
        "page": PAGE,
        "resources": [f"{PAGE[:-10]}js/b.js", f"{PAGE[:-10]}css/a.css", f"{PAGE[:-10]}js/b.js?v=2"],
        "libraries": {"jquery": "1.8.3"},
        "generator": None,
        "structure": ["div.x>p", "body>div.x", "body>div.x"],
    }
    first = fingerprint_from(data)
    assert first["risorse"] == ["./css/a.css", "./js/b.js"]
    assert first["struttura"] == ["body>div.x", "div.x>p"]
    assert len(first["hash_risorse"]) == len(first["hash_struttura"]) == 16
    shuffled = dict(data, resources=list(reversed(data["resources"])), structure=list(reversed(data["structure"])))
    assert fingerprint_from(shuffled) == first


@pytest.mark.browser
def test_same_template_same_fingerprint(browser_session):
    def fingerprint(name):
        result = check_page(browser_session, page_uri(f"serie/{name}/index.html"), [])
        assert result.error is None
        return result.fingerprint

    uno, due, altro = fingerprint("uno"), fingerprint("due"), fingerprint("altro")
    # Stesso modello, contenuti e cartelle diversi (e parametri diversi nei collegamenti).
    assert uno["risorse"] == due["risorse"] and uno["hash_risorse"] == due["hash_risorse"]
    assert uno["risorse"][0] == "./css/stile.css"
    assert uno["risorse"][1].endswith("/serie/comune/libreria.min.js")
    assert uno["struttura"] == due["struttura"] and uno["hash_struttura"] == due["hash_struttura"]
    assert {"body>div.pagina", "div.linea>div.tappa", "div.tappa>h2"} <= set(uno["struttura"])
    assert not [p for p in uno["struttura"] if "#" in p or "tappa-" in p or "oggetto" in p]  # né id né classi con cifre
    assert uno["librerie"] == {"jquery": "1.2.3"} and uno["generatore"] == "Generatore di prova 2.0"
    # Modello diverso.
    assert altro["hash_risorse"] != uno["hash_risorse"] and altro["hash_struttura"] != uno["hash_struttura"]
    assert altro["risorse"] == ["./stile.css"] and altro["librerie"] == {}
    assert altro["generatore"] == "Adobe Animate"  # riconosciuto da un segno, senza meta generator
