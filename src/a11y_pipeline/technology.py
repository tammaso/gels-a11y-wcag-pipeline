"""Misure di tecnologia e segni di età (docs/catena.md, §6): solo indizi, nessun giudizio.

Dicono come è costruito l'oggetto, non se è bello: servono a stimare il lavoro di restyling.
Esito ``indizio`` se l'indizio c'è, altrimenti ``ok`` (T1 è sempre ``indizio``: descrive i
caratteri usati). Si misurano una volta, alla larghezza di base, nello stato iniziale.

- T1 ``caratteri_usati``: famiglie di caratteri effettive del testo, pesate sui caratteri;
- T3 ``tabelle_di_impaginazione``: tabelle usate per impaginare;
- T4 ``gif_animate``: immagini GIF con più di un fotogramma;
- T5 ``elementi_html_superati``: tag e attributi di presentazione dell'HTML di una volta;
- T6 ``pulsanti_immagine``: comandi fatti con un'immagine (probabile testo dentro l'immagine).

T2 ``contenitore_larghezza_fissa`` sta in ``responsive.py`` con R9 (stesso blocco principale).
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from a11y_pipeline.measures import INDIZIO, MAX_ELEMENTS, OK, MeasureSpec, register
from a11y_pipeline.pagejs import async_script

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from a11y_pipeline.widths import Width

# T1: caratteri di sistema (presenti su quasi tutti i computer, tipici delle pagine di una volta).
SYSTEM_FONTS = ("Times New Roman", "Arial", "Verdana", "Tahoma", "Comic Sans MS", "Trebuchet MS", "Georgia")
GIF_TIMEOUT_MS = 10_000
GIF_MAX = 30  # GIF controllate al massimo per pagina
MAX_LISTED = 20

_TECH_JS = async_script(r"""
  await document.fonts.ready;
  // --- T1: famiglia effettiva di ogni elemento con testo proprio ---------------------------
  const GENERIC = new Set(["serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "math",
    "emoji", "fangsong", "ui-serif", "ui-sans-serif", "ui-monospace", "ui-rounded", "-apple-system",
    "blinkmacsystemfont"]);
  const webFaces = new Map();  // famiglia (minuscolo) -> caricata?
  for (const face of document.fonts) {
    const fam = face.family.replace(/^["']|["']$/g, "").trim().toLowerCase();
    webFaces.set(fam, webFaces.get(fam) || face.status === "loaded");
  }
  const canvas = document.createElement("canvas").getContext("2d");
  const installed = new Map();
  const isInstalled = (fam) => {
    if (!installed.has(fam)) {
      const sample = "mmmmmmmmmmlliWWQ@#0123";
      let found = false;
      for (const fallback of ["monospace", "serif", "sans-serif"]) {
        canvas.font = `72px ${fallback}`;
        const base = canvas.measureText(sample).width;
        canvas.font = `72px "${fam}", ${fallback}`;
        if (canvas.measureText(sample).width !== base) { found = true; break; }
      }
      installed.set(fam, found);
    }
    return installed.get(fam);
  };
  const effective = (list) => {
    for (const raw of list.split(",")) {
      const name = raw.trim().replace(/^["']|["']$/g, "").trim();
      if (!name) continue;
      const key = name.toLowerCase();
      if (GENERIC.has(key)) return {family: name, web: false, generic: true};
      if (webFaces.has(key)) { if (webFaces.get(key)) return {family: name, web: true, generic: false}; continue; }
      if (isInstalled(name)) return {family: name, web: false, generic: false};
    }
    return {family: "(predefinito del browser)", web: false, generic: true};
  };
  const families = {};
  for (const el of allElements()) {
    const n = ownText(el);
    if (!n || !visible(el)) continue;
    const list = getComputedStyle(el).fontFamily;
    const f = effective(list);
    const entry = families[f.family] || (families[f.family] = {chars: 0, web: f.web, generic: f.generic, declared: list});
    entry.chars += n;
  }

  // --- T3: tabelle di impaginazione ------------------------------------------------------
  const BLOCKS = "table, div, p, ul, ol, dl, h1, h2, h3, h4, h5, h6, form, section, article, blockquote, pre";
  const layoutTables = [];
  for (const t of document.querySelectorAll("table")) {
    const role = (t.getAttribute("role") || "").trim().toLowerCase();
    let why = null;
    if (role === "presentation" || role === "none") why = "role=" + role;
    else {
      const cells = Array.from(t.rows).flatMap((r) => Array.from(r.cells));
      const hasHeaders = cells.some((c) => c.localName === "th") || !!t.caption;
      if (!hasHeaders && cells.some((c) => c.querySelector(BLOCKS))) {
        why = cells.some((c) => c.querySelector("table")) ? "tabelle_annidate" : "blocchi_nelle_celle";
      }
    }
    if (why) layoutTables.push({selector: cssPath(t), why});
  }

  // --- T4: candidati GIF -----------------------------------------------------------------
  const gifs = [];
  const seenGif = new Set();
  for (const img of document.images) {
    const src = img.currentSrc || img.src;
    if (!src || seenGif.has(src)) continue;
    let path = src;
    try { path = new URL(src).pathname; } catch (e) {}
    if (/^data:image\/gif/i.test(src) || /\.gif$/i.test(path)) {
      seenGif.add(src);
      gifs.push({selector: cssPath(img), src});
    }
  }

  // --- T5: tag e attributi superati ------------------------------------------------------
  const OLD_TAGS = "font, center, marquee, blink, frameset, frame, big, tt, applet";
  const OLD_ATTRS = ["body", "table", "tr", "td", "th"].flatMap((t) => [`${t}[bgcolor]`, `${t}[align]`]).join(", ");
  const tags = {}, attrs = {}, oldSelectors = [];
  let attrElements = 0;
  for (const el of document.querySelectorAll(OLD_TAGS)) {
    tags[el.localName] = (tags[el.localName] || 0) + 1;
    if (oldSelectors.length < cfg.max) oldSelectors.push(cssPath(el));
  }
  for (const el of document.querySelectorAll(OLD_ATTRS)) {
    attrElements++;
    for (const a of ["bgcolor", "align"]) {
      if (el.hasAttribute(a)) { const k = `${el.localName}[${a}]`; attrs[k] = (attrs[k] || 0) + 1; }
    }
    if (oldSelectors.length < cfg.max) oldSelectors.push(cssPath(el));
  }

  // --- T6: pulsanti fatti con un'immagine ------------------------------------------------
  const imageButtons = [];
  for (const el of document.querySelectorAll('input[type="image"]')) {
    imageButtons.push({selector: cssPath(el), alt: (el.getAttribute("alt") || "").slice(0, 120), tag: "input"});
  }
  for (const el of document.querySelectorAll('a[href], button, [role="button"]')) {
    if (el.textContent.trim()) continue;
    const kids = Array.from(el.children);
    if (kids.length !== 1) continue;
    let img = kids[0];
    if (img.localName === "picture") img = img.querySelector("img");
    if (!img || img.localName !== "img") continue;
    const alt = (img.getAttribute("alt") || "").trim();
    if (alt) imageButtons.push({selector: cssPath(el), alt: alt.slice(0, 120), tag: el.localName});
  }

  return {families, layoutTables, gifs, tags, attrs, attrElements, oldSelectors, imageButtons};
""")


def is_animated_gif(data: bytes) -> bool:
    """Più di un fotogramma: più di un'estensione di controllo grafico (21 F9 04)."""
    return data[:6] in (b"GIF87a", b"GIF89a") and data.count(b"\x21\xF9\x04") > 1


def read_image(page: "Page", src: str) -> bytes:
    """Byte dell'immagine: dati in linea, file locale o richiesta HTTP (con i cookie della pagina)."""
    if src.startswith("data:"):
        header, _, payload = src.partition(",")
        return base64.b64decode(payload) if ";base64" in header else unquote(payload).encode("latin-1")
    parsed = urlparse(src)
    if parsed.scheme == "file":
        return Path(url2pathname(parsed.path)).read_bytes()  # url2pathname decodifica già i %xx
    response = page.context.request.get(src, timeout=GIF_TIMEOUT_MS)
    try:
        if response.status >= 400:
            raise OSError(f"risposta HTTP {response.status}")
        return response.body()
    finally:
        response.dispose()


def _outcome(found: int) -> str:
    return INDIZIO if found else OK


@register("T1", "T3", "T4", "T5", "T6")
class TechMeasures:
    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        data = page.main_frame.evaluate(_TECH_JS, {"max": MAX_ELEMENTS})
        common = {"page_url": page_url, "larghezza": width.name, "stato": state}
        out = []
        for spec in specs:
            if spec.id == "T1":
                out.append(self.fonts(spec, data["families"], common))
            elif spec.id == "T3":
                tables = data["layoutTables"]
                out.append(spec.result(
                    **common, valore=len(tables), esito=_outcome(len(tables)),
                    elementi=[t["selector"] for t in tables],
                    dettaglio={"tabelle": [{"selettore": t["selector"], "motivo": t["why"]} for t in tables[:MAX_LISTED]]},
                ))
            elif spec.id == "T4":
                out.append(self.gifs(spec, page, data["gifs"], common))
            elif spec.id == "T5":
                total = sum(data["tags"].values()) + data["attrElements"]  # elementi, non attributi
                out.append(spec.result(
                    **common, valore=total, esito=_outcome(total), elementi=data["oldSelectors"],
                    dettaglio={"tag": data["tags"], "attributi": data["attrs"]},
                ))
            elif spec.id == "T6":
                items = data["imageButtons"]
                out.append(spec.result(
                    **common, valore=len(items), esito=_outcome(len(items)),
                    elementi=[i["selector"] for i in items],
                    dettaglio={"comandi": [
                        {"selettore": i["selector"], "tag": i["tag"], "alt": i["alt"]} for i in items[:MAX_LISTED]
                    ]},
                ))
        return out

    @staticmethod
    def fonts(spec: MeasureSpec, families: dict, common: dict):
        total = sum(f["chars"] for f in families.values())
        if not total:
            return spec.not_measurable(**common, motivo="nessun testo visibile")
        system = {name.casefold() for name in SYSTEM_FONTS}
        items = sorted(families.items(), key=lambda kv: -kv[1]["chars"])
        listed = [
            {
                "famiglia": name,
                "quota": round(f["chars"] / total * 100, 1),
                "web": f["web"],  # carattere web caricato (document.fonts)
                "sistema": name.casefold() in system,
                "generica": f["generic"],  # famiglia generica (serif, sans-serif...) o predefinita
            }
            for name, f in items
        ]
        return spec.result(
            **common,
            valore=listed[0]["famiglia"],
            esito=INDIZIO,
            dettaglio={
                "famiglie": listed[:MAX_LISTED],
                "quota_caratteri_web": round(sum(i["quota"] for i in listed if i["web"]), 1),
                "quota_caratteri_sistema": round(sum(i["quota"] for i in listed if i["sistema"]), 1),
            },
        )

    @staticmethod
    def gifs(spec: MeasureSpec, page: "Page", candidates: list[dict], common: dict):
        animated, static, unknown = [], [], []
        for item in candidates[:GIF_MAX]:
            try:
                (animated if is_animated_gif(read_image(page, item["src"])) else static).append(item)
            except Exception as exc:
                unknown.append(item | {"motivo": (str(exc).splitlines() or [type(exc).__name__])[0][:200]})
        unknown += [item | {"motivo": "non controllata (troppe GIF)"} for item in candidates[GIF_MAX:]]
        found = animated + unknown  # quelle non controllabili potrebbero essere animate
        src = lambda i: i["src"] if not i["src"].startswith("data:") else i["src"][:60] + "…"  # noqa: E731
        return spec.result(
            **common,
            valore=len(found),
            esito=_outcome(len(found)),
            elementi=[i["selector"] for i in found],
            dettaglio={
                "gif": len(candidates),
                "animate": [src(i) for i in animated[:MAX_LISTED]],
                "ferme": len(static),
                "non_controllate": [{"src": src(i), "motivo": i["motivo"]} for i in unknown[:MAX_LISTED]],
            },
        )
