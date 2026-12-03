"""Impronta del modello con cui è costruito un oggetto HTML (docs/catena.md, §7).

Serve a riconoscere gli oggetti della stessa serie (stesso modello, contenuti diversi):

- ``risorse``: fogli di stile e script dello stesso sito, solo il percorso, ordinati, senza
  parametri e senza le parti che cambiano da una versione all'altra (numeri di versione, hash
  nei nomi dei file). Le risorse che stanno nella cartella della pagina si scrivono relative
  (``./css/stile.css``): due oggetti della stessa serie in cartelle diverse hanno così le
  stesse risorse.
- ``librerie``: nomi e versioni rilevabili dalla pagina (``{"jquery": "1.8.3"}``; ``None`` se
  la libreria c'è ma la versione non si legge).
- ``generatore``: tag ``meta name="generator"`` o segni riconoscibili degli strumenti di
  authoring (Articulate Rise o Storyline, iSpring, Adobe Animate o Captivate, H5P, Hype).
- ``struttura``: coppie genitore>figlio (tag più classi ordinate, senza id e senza classi con
  cifre) fino a 6 livelli sotto body, senza ripetizioni, ordinate.
- ``hash_risorse`` e ``hash_struttura``: per il confronto rapido "identico / non identico".

Si calcola sul documento principale, nel primo stato e alla larghezza di base.
"""

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

if TYPE_CHECKING:
    from playwright.sync_api import Page

MAX_DEPTH = 6  # livelli sotto body
HASH_LENGTH = 16

_FINGERPRINT_JS = r"""(maxDepth) => {
  const out = {page: location.href, resources: [], libraries: {}, generator: null, structure: []};

  for (const l of document.querySelectorAll('link[rel~="stylesheet" i][href]')) out.resources.push(l.href);
  for (const s of document.querySelectorAll("script[src]")) out.resources.push(s.src);

  // Librerie: versione se si legge, altrimenti null.
  const libs = out.libraries;
  const add = (name, get) => {
    try {
      const v = get();
      if (v === undefined || v === false) return;
      libs[name] = (v === true || v === null) ? null : String(v);
    } catch (e) {}
  };
  const w = window;
  add("jquery", () => w.jQuery && w.jQuery.fn && w.jQuery.fn.jquery);
  add("jquery-ui", () => w.jQuery && w.jQuery.ui && (w.jQuery.ui.version || true));
  add("angularjs", () => w.angular && ((w.angular.version && w.angular.version.full) || true));
  add("angular", () => { const e = document.querySelector("[ng-version]"); return e ? e.getAttribute("ng-version") : undefined; });
  add("react", () => w.React ? (w.React.version || true)
    : (document.querySelector("[data-reactroot]") || (document.getElementById("root") || {})._reactRootContainer) ? true : undefined);
  add("vue", () => w.Vue ? (w.Vue.version || true) : document.querySelector("[data-v-app]") ? true : undefined);
  add("bootstrap", () => (w.bootstrap && w.bootstrap.Tooltip && w.bootstrap.Tooltip.VERSION)
    || (w.jQuery && w.jQuery.fn && w.jQuery.fn.tooltip && w.jQuery.fn.tooltip.Constructor
        && w.jQuery.fn.tooltip.Constructor.VERSION) || (w.bootstrap ? true : undefined));
  add("lodash", () => w._ && w._.VERSION && typeof w._.runInContext === "function" ? w._.VERSION : undefined);
  add("underscore", () => w._ && w._.VERSION && typeof w._.runInContext !== "function" ? w._.VERSION : undefined);
  add("backbone", () => w.Backbone && (w.Backbone.VERSION || true));
  add("d3", () => w.d3 && (w.d3.version || true));
  add("leaflet", () => w.L && w.L.version && w.L.map ? w.L.version : undefined);
  add("gsap", () => w.gsap ? (w.gsap.version || true) : w.TweenMax ? (w.TweenMax.version || true) : undefined);
  add("createjs", () => w.createjs && ((w.createjs.EaselJS && w.createjs.EaselJS.version) || true));
  add("h5p", () => w.H5P ? true : undefined);
  add("modernizr", () => w.Modernizr && (w.Modernizr._version || true));
  add("hammer", () => w.Hammer && (w.Hammer.VERSION || true));
  add("swiper", () => w.Swiper ? true : undefined);
  add("three", () => w.THREE && (w.THREE.REVISION || true));
  add("mathjax", () => w.MathJax && (w.MathJax.version || true));
  add("videojs", () => w.videojs && (w.videojs.VERSION || true));
  add("requirejs", () => w.requirejs && (w.requirejs.version || true));
  add("svelte", () => document.querySelector('[class*="svelte-"]') ? true : undefined);

  // Generatore: meta generator o authoring-tool, altrimenti segni degli strumenti di authoring.
  const meta = (name) => {
    const m = Array.from(document.querySelectorAll("meta[name]")).find(m => m.name.trim().toLowerCase() === name);
    return m && (m.getAttribute("content") || "").trim();
  };
  const srcs = out.resources.join("\n");
  const signatures = [
    ["Articulate Rise", () => /\/lib\/rise\//i.test(srcs) || !!w.__RISE__],
    ["Articulate Storyline", () => /story_content|html5\/lib\/scripts/i.test(srcs) || !!w.globalProvideData],
    ["iSpring", () => /ispring/i.test(srcs) || !!w.ispring || !!w.iSpring],
    ["Adobe Animate", () => !!w.AdobeAn],
    ["Adobe Captivate", () => /CPM\.js|CPXHRLoader/i.test(srcs) || !!(w.cp && w.cp.model)],
    ["H5P", () => !!w.H5P || !!document.querySelector(".h5p-content, .h5p-iframe")],
    ["Tumult Hype", () => /hype_generated_script/i.test(srcs) || !!w.HYPE],
  ];
  out.generator = meta("generator") || meta("authoring-tool") || null;
  if (!out.generator) {
    for (const [name, test] of signatures) {
      try { if (test()) { out.generator = name; break; } } catch (e) {}
    }
  }

  // Struttura: coppie genitore>figlio fino a maxDepth livelli sotto body.
  const SKIP = new Set(["script", "style", "noscript", "template", "link", "meta"]);
  const label = (el) => {
    const classes = Array.from(el.classList).filter(c => !/\d/.test(c)).sort();
    return [el.localName, ...classes].join(".");
  };
  const pairs = new Set();
  const walk = (el, lbl, depth) => {
    if (depth >= maxDepth || el.localName === "svg") return;
    for (const child of el.children) {
      if (SKIP.has(child.localName)) continue;
      const cl = label(child);
      pairs.add(lbl + ">" + cl);
      walk(child, cl, depth + 1);
    }
  };
  if (document.body) walk(document.body, "body", 0);
  out.structure = Array.from(pairs);
  return out;
}"""

# Numeri di versione nei nomi dei file: jquery-1.8.3.min.js, bootstrap.3.3.7.css, d3.v5.js
_VERSION = re.compile(r"[-_.@](?:v?\d+(?:\.\d+){1,3}|v\d+)(?=[-_.~])", re.IGNORECASE)
# Hash nei nomi dei file: app.3f2a9c1b.js, main-0a1b2c3d4e.css, index-DWBZRyHj.css (Vite, Rollup)
_HASH = re.compile(r"[-_.~]([0-9a-z]{6,})(?=[-_.~])", re.IGNORECASE)
_HEX = re.compile(r"[0-9a-f]+", re.IGNORECASE)
# Cartelle che sono solo una versione: /js/3.2.1/, /v2/
_VERSION_DIR = re.compile(r"^v?\d+(?:\.\d+)+$|^v\d+$", re.IGNORECASE)


def _is_hash(token: str) -> bool:
    """Esadecimale con almeno una cifra (6+), oppure 8+ caratteri con lettere e cifre o con
    maiuscole e minuscole mescolate a caso (DWBZRyHj sì, TweenMax no)."""
    digits = any(ch.isdigit() for ch in token)
    if _HEX.fullmatch(token):
        return digits
    if len(token) < 8:
        return False
    upper = sum(ch.isupper() for ch in token)
    lower = sum(ch.islower() for ch in token)
    return (digits and upper + lower > 0) or (upper >= 3 and lower >= 1)


def _strip_hash(match: re.Match) -> str:
    return "" if _is_hash(match.group(1)) else match.group(0)


def clean_file_name(name: str) -> str:
    """Toglie dal nome del file i numeri di versione e gli hash."""
    name = _VERSION.sub("", name)
    return _HASH.sub(_strip_hash, name)


def _directory(path: str) -> str:
    return path[: path.rfind("/") + 1] if "/" in path else "/"


def resource_path(url: str, page_url: str) -> str | None:
    """Percorso normalizzato di una risorsa dello stesso sito della pagina, altrimenti None."""
    res, page = urlsplit(url), urlsplit(page_url)
    if res.scheme not in ("http", "https", "file") or res.scheme != page.scheme:
        return None
    if (res.hostname or "") != (page.hostname or ""):
        return None
    path = unquote(res.path) or "/"
    folder = _directory(unquote(page.path))
    relative = folder != "/" and path.startswith(folder)
    if relative:
        path = path[len(folder):]
    parts = path.split("/")
    parts = ["*" if _VERSION_DIR.match(p) else p for p in parts[:-1]] + [clean_file_name(parts[-1])]
    path = "/".join(parts)
    return "./" + path if relative else path


def _hash(items: list[str]) -> str:
    return hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()[:HASH_LENGTH]


def fingerprint_from(data: dict) -> dict:
    """Impronta dai dati raccolti nella pagina (separata per poterla provare senza browser)."""
    resources = sorted({p for u in data["resources"] if (p := resource_path(u, data["page"]))})
    structure = sorted(set(data["structure"]))
    return {
        "risorse": resources,
        "librerie": dict(sorted(data["libraries"].items())),
        "generatore": data["generator"],
        "struttura": structure,
        "hash_risorse": _hash(resources),
        "hash_struttura": _hash(structure),
    }


def take_fingerprint(page: "Page") -> dict:
    """Impronta del modello della pagina aperta (documento principale)."""
    return fingerprint_from(page.main_frame.evaluate(_FINGERPRINT_JS, MAX_DEPTH))
