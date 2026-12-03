"""Funzioni JavaScript comuni alle misure che si eseguono nella pagina.

``script(body)`` restituisce una funzione ``(cfg) => {...}`` per ``frame.evaluate`` con, prima
del corpo, queste funzioni:

- ``root``, ``body``, ``vw``, ``vh``: documento e dimensioni della finestra;
- ``visible(el)``: visibile (non display:none, visibility:hidden, opacity:0 anche negli
  antenati) e con dimensioni maggiori di zero;
- ``cssPath(el)``: selettore CSS univoco (id se c'è, altrimenti tag e :nth-of-type);
- ``ownText(el)``: caratteri dei nodi di testo figli diretti (senza spazi iniziali e finali);
- ``srOnly(el)``: testo per i soli lettori di schermo (ritagliato o grande al massimo 1 px);
- ``allElements()``: body e tutti i suoi discendenti, esclusi script, style e simili;
- ``leafTextBlocks(min)``: blocchi di testo visibili (non per i soli lettori di schermo) con
  almeno ``min`` caratteri che non contengono altri blocchi con testo (paragrafi, voci di
  elenco, celle...).
"""

from __future__ import annotations

HELPERS = r"""
  const root = document.documentElement;
  const body = document.body;
  const vw = root.clientWidth;
  const vh = root.clientHeight || window.innerHeight;
  const NOT_CONTENT = new Set(["script", "style", "noscript", "template", "link", "meta", "title", "head"]);
  const BLOCKY = new Set(["block", "list-item", "table-cell", "flow-root", "table-caption"]);
  const visible = (el) => {
    if (el.checkVisibility && !el.checkVisibility({
      checkOpacity: true, checkVisibilityCSS: true, opacityProperty: true, visibilityProperty: true,
    })) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const cssPath = (el) => {
    if (el === root) return "html";
    const parts = [];
    while (el && el.nodeType === 1 && el !== root) {
      if (el.id && document.querySelectorAll("#" + CSS.escape(el.id)).length === 1) {
        parts.unshift("#" + CSS.escape(el.id));
        break;
      }
      let part = el.localName;
      const parent = el.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter((c) => c.localName === el.localName);
        if (same.length > 1) part += `:nth-of-type(${same.indexOf(el) + 1})`;
      }
      parts.unshift(part);
      el = parent;
    }
    return parts.join(" > ");
  };
  const ownText = (el) => {
    let n = 0;
    for (const c of el.childNodes) if (c.nodeType === 3) n += c.textContent.trim().length;
    return n;
  };
  // Testo nascosto ai vedenti, per i lettori di schermo: l'elemento o un antenato è ritagliato
  // (clip, clip-path) o grande al massimo 1 px con overflow nascosto. Un contenitore alto 0 px
  // con overflow visibile (i controlli di una mappa, per esempio) lascia vedere il contenuto.
  const srOnly = (el) => {
    for (let a = el; a && a !== body && a !== root; a = a.parentElement) {
      const s = getComputedStyle(a);
      if ((s.position === "absolute" || s.position === "fixed") && s.clip && s.clip !== "auto") return true;
      if (s.clipPath && s.clipPath.startsWith("inset(50%")) return true;
      const r = a.getBoundingClientRect();
      if ((r.width <= 1 || r.height <= 1) && (s.overflowX !== "visible" || s.overflowY !== "visible")) return true;
    }
    return false;
  };
  const allElements = () => body
    ? [body, ...body.querySelectorAll("*")].filter((el) => !NOT_CONTENT.has(el.localName) && !el.closest("svg, math"))
    : [];
  const textLength = (el) => (el.innerText || "").replace(/\s+/g, " ").trim().length;
  const leafTextBlocks = (min) => allElements().filter((el) => {
    if (!BLOCKY.has(getComputedStyle(el).display) || textLength(el) < min || !visible(el) || srOnly(el)) return false;
    for (const d of el.querySelectorAll("*")) {
      if (BLOCKY.has(getComputedStyle(d).display) && textLength(d) > 0) return false;
    }
    return true;
  });
  const median = (values) => {
    if (!values.length) return null;
    const s = [...values].sort((a, b) => a - b);
    const m = Math.floor(s.length / 2);
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  };
"""


def script(body: str, args: str = "cfg") -> str:
    """Funzione JavaScript ``(cfg) => {...}`` con le funzioni comuni prima del corpo."""
    return f"({args}) => {{\n{HELPERS}\n{body}\n}}"


def async_script(body: str, args: str = "cfg") -> str:
    """Come ``script``, ma la funzione è ``async`` (il corpo può usare ``await``)."""
    return f"async ({args}) => {{\n{HELPERS}\n{body}\n}}"


# Le immagini sono caricate (§4: per le misure sulle immagini attendere img.complete). Quelle con
# loading=lazy fuori dallo schermo non si caricano finché non si scorre: non si aspettano.
IMAGES_READY_JS = """() => Array.from(document.images).every((i) => i.complete || i.loading === "lazy")"""
IMAGES_TIMEOUT_MS = 5_000
IMAGES_MARGIN_MS = 200


def wait_for_images(page) -> bool:
    """Attende che le immagini siano caricate (con un margine). False se non lo sono in tempo."""
    try:
        page.main_frame.wait_for_function(IMAGES_READY_JS, timeout=IMAGES_TIMEOUT_MS)
    except Exception:
        return False
    page.wait_for_timeout(IMAGES_MARGIN_MS)
    return True
