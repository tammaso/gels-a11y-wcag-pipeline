"""Misure R7a e R7b (docs/catena.md, §6): contenuti e comandi che dipendono dal mouse.

- R7a ``contenuti_al_passaggio_mouse``: contenuti che compaiono passando con il mouse (WCAG
  1.4.13; sui touch e sulla LIM il passaggio del mouse non c'è). Due fonti: le regole CSS dei
  fogli leggibili con ``:hover`` seguito da un discendente o da un fratello, che cambiano
  display, visibility, opacity, max-height o transform; gli elementi con ascoltatori
  ``mouseover`` o ``mouseenter`` che non si attivano anche con il focus.
- R7b ``trascinamenti``: elementi che si trascinano (WCAG 2.5.7): ``draggable=true``, o
  ascoltatori ``dragstart``, ``touchstart``, ``pointerdown``/``mousedown`` con un
  ``mousemove``/``pointermove`` (sull'elemento o su tutto il documento), esclusi i campi dei
  moduli.

Gli ascoltatori si leggono con il protocollo CDP di Chrome (``DOMDebugger.getEventListeners``),
che li vede tutti, anche quelli aggiunti dagli script. Non vede quelli che un framework attacca
alla radice del documento e smista da sé (React, delegati di jQuery): sono contati a parte.

Esito ``da_verificare`` se c'è qualcosa: serve un occhio umano. In ogni stato si riportano solo
gli elementi e le regole nuovi (come U1 e U2). Le misure guardano il documento principale.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from a11y_pipeline.measures import DA_VERIFICARE, OK, MeasureSpec, register
from a11y_pipeline.pagejs import script

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from a11y_pipeline.widths import Width

HOVER_EVENTS = ("mouseover", "mouseenter")
FOCUS_EVENTS = ("focus", "focusin")
DRAG_START_EVENTS = ("dragstart", "touchstart")
PRESS_EVENTS = ("pointerdown", "mousedown")
MOVE_EVENTS = ("mousemove", "pointermove")
TRIGGERS = set(HOVER_EVENTS + DRAG_START_EVENTS + PRESS_EVENTS)
RELEVANT = TRIGGERS | set(FOCUS_EVENTS + MOVE_EVENTS)
HOVER_PROPERTIES = ("display", "visibility", "opacity", "max-height", "transform")
MAX_NODES = 2000  # elementi con ascoltatori esaminati al massimo
MAX_LISTED = 20
_GROUP = "a11y-r7"

_PUSH_FN = """function (types) {
  const w = this.ownerDocument.defaultView;
  if (!w.__a11yListeners) Object.defineProperty(w, "__a11yListeners", {value: [], configurable: true});
  w.__a11yListeners.push([this, types]);
}"""

_POINTER_JS = script(r"""
  const listeners = window.__a11yListeners || [];
  delete window.__a11yListeners;
  const global = new Set(cfg.global);  // ascoltatori su window e document
  const has = (types, list) => list.some((t) => types.includes(t));

  // --- R7a: regole CSS con :hover ----------------------------------------------------------
  const splitList = (text) => {  // separa "a, b:is(c, d)" senza spezzare dentro le parentesi
    const parts = []; let depth = 0, start = 0;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (ch === "(" || ch === "[") depth++;
      else if (ch === ")" || ch === "]") depth--;
      else if (ch === "," && depth === 0) { parts.push(text.slice(start, i).trim()); start = i + 1; }
    }
    parts.push(text.slice(start).trim());
    return parts.filter(Boolean);
  };
  const focusLike = (part) => part.replace(/:focus(-within|-visible)?/g, ":hover");
  const exists = (sel) => { try { return document.querySelector(sel); } catch (e) { return null; } };
  const rules = [];
  const seenRules = new Set();
  let unreadable = 0;
  const checkRule = (rule, sheet) => {
    const props = cfg.props.filter((p) => rule.style.getPropertyValue(p));
    if (!props.length) return;
    const parts = splitList(rule.selectorText);
    for (const part of parts) {
      const at = part.indexOf(":hover");
      if (at < 0) continue;
      // Dopo :hover deve esserci un combinatore e un altro elemento: il contenuto che compare.
      const m = part.slice(at + 6).match(/^([^\s>+~]*)\s*([>+~]|\s)\s*(.+)$/);
      if (!m) continue;  // :hover cambia l'elemento stesso (un pulsante che si scurisce)
      const target = (part.slice(0, at) + m[1]).trim() || "*";
      const revealed = `${target} ${m[2].trim()} ${m[3]}`.replace(/::?(before|after|marker|placeholder)\b/g, "");
      const targetEl = exists(target);
      if (!targetEl || !exists(revealed)) continue;  // regola che non riguarda questa pagina
      if (seenRules.has(part)) continue;
      seenRules.add(part);
      rules.push({
        selector: part.slice(0, 200), props, focus: parts.some((p) => p !== part && focusLike(p) === part),
        target: cssPath(targetEl), sheet: sheet.href ? sheet.href.slice(0, 300) : "<style>",
      });
    }
  };
  const walk = (list, sheet) => {
    for (const rule of list) {
      if (rule.selectorText !== undefined && rule.style) {
        try { checkRule(rule, sheet); } catch (e) {}
      }
      if (rule.cssRules) walk(rule.cssRules, sheet);
    }
  };
  for (const sheet of document.styleSheets) {
    let list;
    try { list = sheet.cssRules; } catch (e) { unreadable++; continue; }
    if (list) walk(list, sheet);
  }

  // --- ascoltatori -----------------------------------------------------------------------
  const FIELDS = new Set(["input", "select", "textarea", "button", "option", "label"]);
  const hover = [], drags = [];
  const delegated = new Set();
  const seenDrag = new Set();
  const isRoot = (el) => el === document.body || el === root;
  const globalMove = has([...global], cfg.move)
    || listeners.some(([el, types]) => isRoot(el) && has(types, cfg.move));
  for (const [el, types] of listeners) {
    if (isRoot(el)) {  // ascoltatori sulla radice: smistati da script
      for (const t of types) if (cfg.triggers.includes(t)) delegated.add(t);
      continue;
    }
    if (!(el instanceof Element) || !visible(el)) continue;
    if (has(types, cfg.hover)) {
      hover.push({selector: cssPath(el), events: types.filter((t) => cfg.hover.includes(t)),
                  focus: has(types, cfg.focus) && el.tabIndex >= 0});
    }
    if (FIELDS.has(el.localName)) continue;
    const press = has(types, cfg.press) && (has(types, cfg.move) || globalMove);
    if (has(types, cfg.dragStart) || press) {
      seenDrag.add(el);
      drags.push({selector: cssPath(el), events: types.filter((t) => cfg.triggers.includes(t) || cfg.move.includes(t))});
    }
  }
  for (const el of document.querySelectorAll('[draggable="true"]')) {
    if (seenDrag.has(el) || FIELDS.has(el.localName) || !visible(el)) continue;
    drags.push({selector: cssPath(el), events: ["draggable"]});
  }
  for (const t of global) if (cfg.triggers.includes(t)) delegated.add(t);
  return {rules, unreadable, hover, drags, delegated: [...delegated].sort()};
""")


def read_listeners(page: "Page") -> list[str] | None:
    """Mette in ``window.__a11yListeners`` gli elementi con ascoltatori interessanti, con i tipi.

    Restituisce i tipi degli ascoltatori su window e document, o None se il CDP non c'è.
    """
    try:
        cdp = page.context.new_cdp_session(page)
    except Exception:  # browser senza CDP
        return None
    try:
        def object_id(expression: str) -> str:
            return cdp.send("Runtime.evaluate", {"expression": expression, "objectGroup": _GROUP})["result"]["objectId"]

        global_types: set[str] = set()
        for listener in cdp.send("DOMDebugger.getEventListeners", {"objectId": object_id("window")})["listeners"]:
            global_types.add(listener["type"])
        by_node: dict[int, set[str]] = {}
        document = object_id("document")
        for listener in cdp.send(
            "DOMDebugger.getEventListeners", {"objectId": document, "depth": -1, "pierce": True}
        )["listeners"]:
            if listener["type"] in RELEVANT and listener.get("backendNodeId") is not None:
                by_node.setdefault(listener["backendNodeId"], set()).add(listener["type"])
        nodes = [(n, t) for n, t in by_node.items() if t & TRIGGERS or t & set(MOVE_EVENTS)][:MAX_NODES]
        for node, types in nodes:
            try:
                obj = cdp.send("DOM.resolveNode", {"backendNodeId": node, "objectGroup": _GROUP})["object"]
            except Exception:  # nodo sparito nel frattempo
                continue
            if obj.get("className", "").endswith("Document"):
                global_types |= types
                continue
            cdp.send("Runtime.callFunctionOn", {
                "objectId": obj["objectId"], "functionDeclaration": _PUSH_FN,
                "arguments": [{"value": sorted(types)}],
            })
        return sorted(global_types)
    finally:
        try:
            cdp.send("Runtime.releaseObjectGroup", {"objectGroup": _GROUP})
            cdp.detach()
        except Exception:
            pass


@register("R7a", "R7b")
class PointerMeasures:
    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs
        self._seen: dict[tuple[str, str], set] = {}  # (indirizzo, larghezza) -> elementi e regole già riportati

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        global_types = read_listeners(page)
        data = page.main_frame.evaluate(_POINTER_JS, {
            "global": global_types or [], "props": list(HOVER_PROPERTIES), "hover": list(HOVER_EVENTS),
            "focus": list(FOCUS_EVENTS), "press": list(PRESS_EVENTS), "move": list(MOVE_EVENTS),
            "dragStart": list(DRAG_START_EVENTS), "triggers": sorted(TRIGGERS),
        })
        seen = self._seen.setdefault((page_url, width.name), set())

        def fresh(kind: str, items: list[dict], key: str) -> list[dict]:
            out = []
            for item in items:
                if (kind, item[key]) not in seen:
                    seen.add((kind, item[key]))
                    out.append(item)
            return out

        rules = fresh("regola", data["rules"], "selector")
        hover = fresh("passaggio", data["hover"], "selector")
        drags = fresh("trascinamento", data["drags"], "selector")
        common = {"page_url": page_url, "larghezza": width.name, "stato": state}
        out = []
        for spec in specs:
            if spec.id == "R7a":
                out.append(self.hover_content(spec, rules, hover, data, global_types, common))
            elif spec.id == "R7b":
                out.append(self.dragging(spec, drags, data, global_types, common))
        return out

    @staticmethod
    def hover_content(spec, rules, hover, data, global_types, common):
        # Contano quelle che non si attivano anche con il focus; nel dettaglio ci sono tutte.
        rules_only = [r for r in rules if not r["focus"]]
        hover_only = [h for h in hover if not h["focus"]]
        value = len(rules_only) + len(hover_only)
        return spec.result(
            **common,
            valore=value,
            esito=DA_VERIFICARE if value else OK,
            elementi=[r["target"] for r in rules_only] + [h["selector"] for h in hover_only],
            dettaglio={
                "regole_css": [
                    {"selettore": r["selector"], "proprieta": r["props"], "anche_con_focus": r["focus"],
                     "elemento": r["target"], "foglio": r["sheet"]}
                    for r in rules[:MAX_LISTED]
                ],
                "ascoltatori": None if global_types is None else [
                    {"selettore": h["selector"], "eventi": h["events"], "anche_con_focus": h["focus"]}
                    for h in hover[:MAX_LISTED]
                ],
                "fogli_non_leggibili": data["unreadable"],  # di altri domini: le regole non si vedono
                "ascoltatori_sulla_radice": [t for t in data["delegated"] if t in HOVER_EVENTS],
            },
        )

    @staticmethod
    def dragging(spec, drags, data, global_types, common):
        value = len(drags)
        return spec.result(
            **common,
            valore=value,
            esito=DA_VERIFICARE if value else OK,
            elementi=[d["selector"] for d in drags],
            dettaglio={
                "elementi": [{"selettore": d["selector"], "eventi": d["events"]} for d in drags[:MAX_LISTED]],
                "ascoltatori_letti": global_types is not None,  # senza CDP solo draggable=true
                "ascoltatori_sulla_radice": [t for t in data["delegated"] if t not in HOVER_EVENTS],
            },
        )
