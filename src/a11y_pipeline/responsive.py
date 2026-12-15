"""Misure di responsività R1, R2, R3 e R10 (docs/catena.md, §6).

R1, R2 e R3 guardano gli stessi elementi e si misurano con un solo passaggio sulla pagina:

- R1 ``scorrimento_orizzontale_pagina``: di quanti px la pagina è più larga della finestra.
  A 320 px è anche il controllo del criterio WCAG 1.4.10 (Reflow): la pagina che scorre in
  orizzontale è un errore sugli elementi che la allargano, salvo i contenuti che hanno bisogno
  di due dimensioni (immagini, carte, tabelle, linee del tempo...), che restano da verificare.
- R2 ``scorrimenti_interni``: componenti che scorrono in orizzontale al loro interno,
  classificati in tabelle, componenti orizzontali (linee del tempo, caroselli, carte...) e non
  classificati (da guardare).
- R3 ``elementi_fuori_schermo``: elementi visibili tagliati dal bordo della finestra.

R10 ``meta_viewport``: il tag ``<meta name="viewport">`` (assente, larghezza fissa, zoom bloccato).

Dal punto 5 del §9:

- R4a ``corpo_testo`` e R4b ``lunghezza_righe``: dimensione del testo e caratteri per riga;
- R5 ``dimensione_comandi``: comandi sotto 24×24 px (e 44×44);
- R6a ``immagini_ingrandite``, R6b ``immagini_deformate``, R6c ``media_non_adattivi``;
- R8 ``copertura_elementi_fissi``: quota della finestra coperta da elementi fissi;
- R9 ``larghezza_contenuto_schermi_grandi`` e T2 ``contenitore_larghezza_fissa``: larghezza del
  blocco di contenuto principale.

Le misure guardano il documento principale, non il contenuto degli iframe.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from a11y_pipeline import __version__
from a11y_pipeline.catalog import load_catalog
from a11y_pipeline.measures import (
    DA_VERIFICARE,
    INDIZIO,
    MAX_ELEMENTS,
    OK,
    OLTRE_SOGLIA,
    MeasureSpec,
    register,
)
from a11y_pipeline.models import Finding, Outcome
from a11y_pipeline.pagejs import async_script, script, wait_for_images

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from a11y_pipeline.widths import Width

ENGINE = "misure"  # nome del "motore" negli errori WCAG prodotti dalle misure
TOLERANCE = 2  # px: sotto questa differenza non è scorrimento (arrotondamenti)
COMPONENT_WORDS = ("timeline", "carousel", "slider", "swiper", "slick", "map", "mappa")

_LAYOUT_JS = r"""(cfg) => {
  const root = document.documentElement;
  const body = document.body;
  const vw = root.clientWidth;
  const tol = cfg.tolerance;
  const contentWidth = Math.max(root.scrollWidth, body ? body.scrollWidth : 0);

  // L'utente può scorrere in orizzontale? Lo stile della finestra viene da <html> oppure, se
  // <html> lo lascia "visible", da <body>. Con hidden/clip no (uno script sì: la prova con
  // scrollTo vale solo negli altri casi).
  const rootOverflow = getComputedStyle(root).overflowX;
  const viewportOverflow = rootOverflow !== "visible" || !body ? rootOverflow : getComputedStyle(body).overflowX;
  let pageScroll = 0;
  if (viewportOverflow !== "hidden" && viewportOverflow !== "clip") {
    const x0 = window.scrollX, y0 = window.scrollY;
    window.scrollTo({left: 1e7, top: y0, behavior: "instant"});
    pageScroll = window.scrollX;
    window.scrollTo({left: x0, top: y0, behavior: "instant"});
  }

  const TWO_D = new Set(["img", "svg", "canvas", "video", "table", "iframe", "object", "embed", "picture", "map"]);
  const TWO_D_ROLES = new Set(["img", "application", "grid", "treegrid"]);
  const FIELDS = new Set(["input", "textarea", "select"]);
  const COMPONENT = cfg.words.flatMap(w =>
    [`[class*="${w}" i]`, `[id*="${w}" i]`, `[aria-roledescription*="${w}" i]`]).join(",");

  const hidden = (s) => s.display === "none" || s.visibility === "hidden" || s.visibility === "collapse"
    || +s.opacity === 0;
  const visible = (el) => {
    if (hidden(getComputedStyle(el))) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const sticksOut = (r) => r.right > vw + tol || r.left < -tol;
  const fullyOutside = (r) => r.right <= 0 || r.left >= vw;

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
  const describe = (el, extra) => {
    const r = el.getBoundingClientRect();
    return Object.assign({
      selector: cssPath(el),
      html: el.cloneNode(false).outerHTML.slice(0, 300),
      left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width),
    }, extra || {});
  };
  // Contenuto che ha bisogno di due dimensioni: immagini, carte, tabelle, componenti orizzontali
  // (anche dentro un componente), o un involucro con un solo figlio di questo tipo. Un blocco
  // che contiene anche altro (testo, comandi) non lo è, anche se dentro c'è una carta.
  const twoD = (el) => TWO_D.has(el.localName) || TWO_D_ROLES.has(el.getAttribute("role"))
    || !!el.closest(COMPONENT) || (el.children.length === 1 && twoD(el.children[0]));

  // Antenati (esclusi <html> e <body>, il cui overflow vale per la finestra): fisso? tagliato o
  // scorrevole? nascosto con opacity:0?
  const ancestry = (el) => {
    let fixed = false, clipped = false, transparent = false;
    for (let a = el; a && a !== root; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.position === "fixed") fixed = true;
      if (+s.opacity === 0) transparent = true;
      if (a !== el && a !== body && s.overflowX !== "visible") clipped = true;
    }
    return {fixed, clipped, transparent};
  };

  const culprits = [];   // R1: elementi che allargano la pagina (o, se non scorre, tagliati dal bordo)
  const outside = [];    // R3: elementi tagliati dal bordo della finestra
  let culpritsTotal = 0, outsideTotal = 0, fullyOutsideTotal = 0;
  const containers = []; // R2
  let containersTotal = 0;
  const scrolls = pageScroll > tol;
  const all = body ? [body, ...body.querySelectorAll("*")] : [];
  for (const el of all) {
    if (el !== body && !FIELDS.has(el.localName)) {
      const s = getComputedStyle(el);
      if ((s.overflowX === "auto" || s.overflowX === "scroll") && el.clientWidth > 0
          && el.scrollWidth > el.clientWidth + tol && visible(el)) {
        containersTotal++;
        if (containers.length < cfg.max) {
          const kind = el.querySelector("table") ? "tabella"
            : (el.closest(COMPONENT) || el.querySelector(COMPONENT)) ? "componente_orizzontale" : "non_classificato";
          containers.push(describe(el, {kind, scrollWidth: el.scrollWidth, clientWidth: el.clientWidth}));
        }
      }
    }
    if (el === body || !visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (!sticksOut(r)) continue;
    // Conta solo l'elemento più esterno che esce: se esce anche il genitore, la causa è lui.
    const parent = el.parentElement;
    if (parent && parent !== body && parent !== root && visible(parent) && sticksOut(parent.getBoundingClientRect())) continue;
    const a = ancestry(el);
    if (a.transparent || a.clipped) continue;
    if (fullyOutside(r)) {
      fullyOutsideTotal++;  // di solito menu nascosti a lato o testi per i lettori di schermo
    } else {
      outsideTotal++;
      if (outside.length < cfg.max) outside.push(describe(el));
    }
    if (a.fixed) continue;  // gli elementi fissi non allargano la pagina
    const widens = scrolls ? r.right > vw + tol : !fullyOutside(r);
    if (widens) {
      culpritsTotal++;
      if (culprits.length < cfg.max) culprits.push(describe(el, {twoD: twoD(el), overshoot: Math.round(r.right - vw)}));
    }
  }
  culprits.sort((x, y) => y.overshoot - x.overshoot);
  return {viewportWidth: vw, contentWidth, pageScroll, culprits, culpritsTotal, outside, outsideTotal,
          fullyOutsideTotal, containers, containersTotal};
}"""

_VIEWPORT_JS = """() => Array.from(document.querySelectorAll("meta[name]"))
  .filter(m => m.name.trim().toLowerCase() === "viewport")
  .map(m => m.getAttribute("content") || "")"""


def _selectors(items: list[dict]) -> list[str]:
    return [i["selector"] for i in items][:MAX_ELEMENTS]


@register("R1", "R2", "R3")
class LayoutMeasures:
    """R1, R2 e R3 con un solo passaggio sulla pagina."""

    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        data = page.main_frame.evaluate(
            _LAYOUT_JS, {"tolerance": TOLERANCE, "max": 50, "words": list(COMPONENT_WORDS)}
        )
        out: list = []
        for spec in specs:
            common = {"page_url": page_url, "larghezza": width.name, "stato": state}
            if spec.id == "R1":
                measurement = self.page_scroll(spec, data, common)
                out.append(measurement)
                if measurement.esito == OLTRE_SOGLIA and spec.wcag_error_at(width):
                    out += reflow_findings(spec, data, page_url=page_url, state=state, frame_url=page.url, width=width)
            elif spec.id == "R2":
                out.append(self.inner_scroll(spec, data, common))
            elif spec.id == "R3":
                out.append(self.off_screen(spec, data, common))
        return out

    @staticmethod
    def page_scroll(spec: MeasureSpec, data: dict, common: dict):
        value = data["contentWidth"] - data["viewportWidth"]
        culprits = data["culprits"]
        return spec.result(
            **common,
            valore=value,
            elementi=_selectors(culprits) if value > TOLERANCE else [],
            dettaglio={
                "larghezza_contenuto": data["contentWidth"],
                "larghezza_finestra": data["viewportWidth"],
                "scorre": data["pageScroll"] > TOLERANCE,  # False: la pagina è più larga ma non si può scorrere
                "elementi_totali": data["culpritsTotal"] if value > TOLERANCE else 0,
                "elementi": [
                    {"selettore": c["selector"], "sporge_px": c["overshoot"], "bidimensionale": c["twoD"]}
                    for c in culprits[:MAX_ELEMENTS]
                ] if value > TOLERANCE else [],
            },
        )

    @staticmethod
    def inner_scroll(spec: MeasureSpec, data: dict, common: dict):
        containers = data["containers"]
        unclassified = [c for c in containers if c["kind"] == "non_classificato"]
        counts: dict[str, int] = {}
        for c in containers:
            counts[c["kind"]] = counts.get(c["kind"], 0) + 1
        return spec.result(
            **common,
            valore=data["containersTotal"],
            esito=DA_VERIFICARE if unclassified else OK,
            elementi=_selectors(unclassified + [c for c in containers if c["kind"] != "non_classificato"]),
            dettaglio={
                "per_classificazione": counts,
                "contenitori": [
                    {
                        "selettore": c["selector"],
                        "classificazione": c["kind"],
                        "larghezza_contenuto": c["scrollWidth"],
                        "larghezza_visibile": c["clientWidth"],
                    }
                    for c in containers[:MAX_ELEMENTS]
                ],
            },
        )

    @staticmethod
    def off_screen(spec: MeasureSpec, data: dict, common: dict):
        return spec.result(
            **common,
            valore=data["outsideTotal"],
            esito=OK if data["outsideTotal"] == 0 else DA_VERIFICARE,
            elementi=_selectors(data["outside"]),
            dettaglio={
                "elementi": [
                    {"selettore": o["selector"], "da_px": o["left"], "a_px": o["right"]}
                    for o in data["outside"][:MAX_ELEMENTS]
                ],
                # Del tutto fuori dallo schermo: di solito menu nascosti a lato o testi per i
                # lettori di schermo. Non contano nel valore.
                "del_tutto_fuori": data["fullyOutsideTotal"],
            },
        )


def reflow_findings(
    spec: MeasureSpec, data: dict, *, page_url: str, state: str, frame_url: str, width: "Width"
) -> list[Finding]:
    """Errori del criterio WCAG 1.4.10 (Reflow) quando R1 è oltre soglia a 320 px."""
    criterion = load_catalog().get(spec.wcag)
    help_url = criterion.url if criterion else ""
    size = f"{width.width}×{width.height} px"

    def finding(rule_id: str, outcome: Outcome, item: dict, message: str) -> Finding:
        return Finding(
            page_url=page_url,
            state=state,
            frame_url=frame_url,
            third_party=False,
            engine=ENGINE,
            engine_version=__version__,
            rule_id=rule_id,
            outcome=outcome,
            sc=spec.wcag,
            selector=item["selector"],
            html=item["html"],
            message=message,
            help_url=help_url,
            impact="serious" if outcome is Outcome.FAILED else None,
            width=width.name,
        )

    def position(item: dict) -> str:
        return f"va da {item['left']} a {item['right']} px (larghezza {item['width']} px)"

    findings: list[Finding] = []
    culprits = data["culprits"][:MAX_ELEMENTS]
    if data["pageScroll"] > TOLERANCE:
        intro = (
            f"A {size} la pagina scorre in orizzontale: il contenuto è largo {data['contentWidth']} px "
            f"invece di {data['viewportWidth']}."
        )
        for item in culprits:
            if item["twoD"]:
                findings.append(finding(
                    "reflow-contenuto-bidimensionale", Outcome.CANT_TELL, item,
                    f"{intro} Questo elemento esce dallo schermo: {position(item)}. È ammesso solo se il "
                    "contenuto ha bisogno di due dimensioni per essere capito (carte geografiche, immagini da "
                    "esplorare, tabelle di dati, linee del tempo, giochi); altrimenti è un errore.",
                ))
            else:
                findings.append(finding(
                    "reflow-scorrimento-pagina", Outcome.FAILED, item,
                    f"{intro} Questo elemento esce dallo schermo: {position(item)}.",
                ))
        if not culprits:
            findings.append(finding(
                "reflow-scorrimento-pagina", Outcome.FAILED, {"selector": "html", "html": "<html>"},
                f"{intro} Non è stato possibile individuare l'elemento che la allarga.",
            ))
    else:
        for item in culprits:
            findings.append(finding(
                "reflow-contenuto-tagliato", Outcome.CANT_TELL, item,
                f"A {size} questo elemento esce dal bordo dello schermo ({position(item)}) e la pagina non "
                "scorre: la parte oltre il bordo potrebbe non essere raggiungibile. Verificare che non si "
                "perdano contenuti o funzioni.",
            ))
    return findings


# --- R10 -------------------------------------------------------------------------------

_SPLIT = re.compile(r"[,;]")


def viewport_problems(contents: list[str]) -> tuple[str | None, list[str]]:
    """Contenuto del tag che vale (l'ultimo) e problemi: assente, larghezza, zoom bloccato."""
    if not contents:
        return None, ["assente"]
    content = contents[-1]
    props: dict[str, str] = {}
    for part in _SPLIT.split(content):
        key, _, value = part.partition("=")
        if key.strip():
            props[key.strip().lower()] = value.strip().lower()
    problems = []
    width = props.get("width")
    if width is None:
        problems.append("larghezza_non_indicata")
    elif width != "device-width":
        problems.append("larghezza_fissa")
    zoom_locked = props.get("user-scalable") in ("no", "0")
    try:
        zoom_locked |= float(props.get("maximum-scale", "10")) < 2
    except ValueError:
        pass
    if zoom_locked:
        problems.append("zoom_bloccato")
    return content, problems


@register("R10")
class MetaViewport:
    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        contents = page.main_frame.evaluate(_VIEWPORT_JS)
        content, problems = viewport_problems(contents)
        return [
            spec.result(
                page_url=page_url,
                larghezza=width.name,
                stato=state,
                valore=content,
                esito=OLTRE_SOGLIA if problems else OK,
                dettaglio={"problemi": problems, "tag": len(contents)},
            )
            for spec in specs
        ]


def _common(page_url: str, width: "Width", state: str) -> dict:
    return {"page_url": page_url, "larghezza": width.name, "stato": state}


# --- R4a, R4b: testo --------------------------------------------------------------------

BODY_TEXT_MIN_CHARS = 20  # R4a: elementi con almeno tanti caratteri di testo proprio
SMALL_TEXT_PX = 14  # R4a: quota di caratteri sotto questa dimensione
LINE_BLOCK_MIN_CHARS = 200  # R4b: blocchi di testo con almeno tanti caratteri
CHAR_WIDTH_RATIO = 0.5  # R4b: larghezza media di un carattere rispetto alla dimensione del testo

_TEXT_JS = script(r"""
  const sizes = [];   // [dimensione, caratteri] degli elementi con testo proprio
  const small = [];   // selettori di quelli sotto cfg.small px
  for (const el of allElements()) {
    const n = ownText(el);
    if (n < cfg.minChars || !visible(el) || srOnly(el)) continue;
    const size = parseFloat(getComputedStyle(el).fontSize);
    sizes.push([size, n]);
    if (size < cfg.small && small.length < cfg.max) small.push(cssPath(el));
  }
  const lines = [];
  if (cfg.lines) {
    for (const el of leafTextBlocks(cfg.blockChars)) {
      const s = getComputedStyle(el);
      const width = el.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
      const size = parseFloat(s.fontSize);
      if (width > 0 && size > 0) lines.push([width / (size * cfg.ratio), cssPath(el)]);
    }
  }
  return {sizes, small, lines};
""")


def weighted_median(pairs: list[tuple[float, float]]) -> float | None:
    """Mediana dei valori pesati: il valore a cui si arriva a metà del peso totale."""
    pairs = sorted((v, w) for v, w in pairs if w > 0)
    total = sum(w for _, w in pairs)
    if not total:
        return None
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if acc >= total / 2:
            return value
    return pairs[-1][0]


def median(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


@register("R4a", "R4b")
class TextMeasures:
    """R4a (dimensione del testo) e R4b (caratteri per riga) con un solo passaggio."""

    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        data = page.main_frame.evaluate(_TEXT_JS, {
            "minChars": BODY_TEXT_MIN_CHARS, "small": SMALL_TEXT_PX, "max": MAX_ELEMENTS,
            "lines": any(s.id == "R4b" for s in specs), "blockChars": LINE_BLOCK_MIN_CHARS,
            "ratio": CHAR_WIDTH_RATIO,
        })
        common = _common(page_url, width, state)
        out = []
        for spec in specs:
            if spec.id == "R4a":
                out.append(self.body_text(spec, data, common))
            elif spec.id == "R4b":
                out.append(self.line_length(spec, data, common))
        return out

    @staticmethod
    def body_text(spec: MeasureSpec, data: dict, common: dict):
        sizes = data["sizes"]
        if not sizes:
            return spec.not_measurable(**common, motivo=f"nessun elemento con almeno {BODY_TEXT_MIN_CHARS} caratteri di testo")
        total = sum(n for _, n in sizes)
        below = sum(n for size, n in sizes if size < SMALL_TEXT_PX)
        value = weighted_median([(size, n) for size, n in sizes])
        return spec.result(
            **common,
            valore=round(value, 1),
            elementi=data["small"],
            dettaglio={
                "minimo": round(min(size for size, _ in sizes), 1),
                f"quota_sotto_{SMALL_TEXT_PX}": round(below / total * 100, 1),
                "elementi_con_testo": len(sizes),
                "caratteri": total,
            },
        )

    @staticmethod
    def line_length(spec: MeasureSpec, data: dict, common: dict):
        lines = data["lines"]
        if not lines:
            return spec.not_measurable(**common, motivo=f"nessun blocco con almeno {LINE_BLOCK_MIN_CHARS} caratteri")
        value = median([cpl for cpl, _ in lines])
        low, high = _range(spec.soglia)
        outside = [sel for cpl, sel in sorted(lines, key=lambda x: -abs(x[0] - value)) if not low <= cpl <= high]
        return spec.result(
            **common,
            valore=round(value),
            elementi=outside,
            dettaglio={
                "blocchi": len(lines),
                "minimo": round(min(cpl for cpl, _ in lines)),
                "massimo": round(max(cpl for cpl, _ in lines)),
                "fuori_intervallo": len(outside),
            },
        )


def _range(threshold: str | None) -> tuple[float, float]:
    """Estremi di una soglia "45-90" (per elencare gli elementi fuori)."""
    match = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*[-–]\s*(\d+(?:[.,]\d+)?)\s*$", threshold or "")
    if not match:
        return float("-inf"), float("inf")
    return float(match.group(1).replace(",", ".")), float(match.group(2).replace(",", "."))


# --- R5: dimensione dei comandi ---------------------------------------------------------

TARGET_MIN_PX = 24  # WCAG 2.5.8
TARGET_TOUCH_PX = 44  # consigliato per il touch

_CONTROLS_JS = script(r"""
  const STRONG = 'a[href], button, input:not([type="hidden"]), select, [role="button"], [onclick]';
  const inlineInText = (el) => {
    // Link dentro il testo (eccezione "inline" del 2.5.8): in riga, in un blocco con altro testo.
    if (el.localName !== "a" || getComputedStyle(el).display !== "inline") return false;
    let block = el.parentElement;
    while (block && block !== body && !BLOCKY.has(getComputedStyle(block).display)) block = block.parentElement;
    return !!block && textLength(block) > textLength(el) + 1;
  };
  const strong = new Set();
  for (const el of allElements()) if (el !== body && el.matches(STRONG)) strong.add(el);
  const pointerTop = (el) => {
    if (getComputedStyle(el).cursor !== "pointer") return false;
    const p = el.parentElement;
    return !p || getComputedStyle(p).cursor !== "pointer";
  };
  const insideStrong = (el) => {
    for (let a = el.parentElement; a && a !== body; a = a.parentElement) if (strong.has(a)) return true;
    return false;
  };
  const out = [];
  for (const el of allElements()) {
    if (el === body || !visible(el)) continue;
    const isStrong = strong.has(el);
    if (!isStrong && !pointerTop(el)) continue;
    if (insideStrong(el)) continue;  // un pulsante dentro un link, un elemento dentro un pulsante
    if (!isStrong && el.querySelector(STRONG)) continue;  // un contenitore cliccabile con dentro i comandi
    if (inlineInText(el)) continue;
    let r = el.getBoundingClientRect();
    let left = r.left, top = r.top, right = r.right, bottom = r.bottom;
    // Caselle di spunta e pulsanti di opzione: conta anche l'etichetta, che si può cliccare.
    if (el.localName === "input" && (el.type === "checkbox" || el.type === "radio") && el.labels) {
      for (const label of el.labels) {
        if (!visible(label)) continue;
        const l = label.getBoundingClientRect();
        left = Math.min(left, l.left); top = Math.min(top, l.top);
        right = Math.max(right, l.right); bottom = Math.max(bottom, l.bottom);
      }
    }
    out.push({w: Math.round((right - left) * 10) / 10, h: Math.round((bottom - top) * 10) / 10,
              selector: cssPath(el)});
  }
  return out;
""")


@register("R5")
class ControlSize:
    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        controls = page.main_frame.evaluate(_CONTROLS_JS, {})
        small = [c for c in controls if min(c["w"], c["h"]) < TARGET_MIN_PX]
        small.sort(key=lambda c: min(c["w"], c["h"]))
        touch = [c for c in controls if min(c["w"], c["h"]) < TARGET_TOUCH_PX]
        return [
            spec.result(
                **_common(page_url, width, state),
                valore=len(small),
                elementi=[c["selector"] for c in small],
                dettaglio={
                    "comandi": len(controls),
                    f"sotto_{TARGET_TOUCH_PX}": len(touch),
                    "piu_piccoli": [
                        {"selettore": c["selector"], "larghezza": c["w"], "altezza": c["h"]}
                        for c in small[:MAX_ELEMENTS]
                    ],
                },
            )
            for spec in specs
        ]


# --- R6a, R6b, R6c: immagini e media ----------------------------------------------------

IMAGE_MIN_RENDERED_PX = 150  # R6a: immagini rese larghe almeno così
SPACER_PX = 10  # immagini con un lato naturale più piccolo: distanziatori, si ignorano
ENLARGED_RATIO = 1.3  # R6a: oltre, l'immagine è ingrandita
MIN_NATURAL_SIDE = 450  # R6a: lato maggiore naturale minimo
HIGH_DENSITY_RATIO = 0.67  # R6a: oltre, l'immagine non è nitida sugli schermi ad alta densità
MEDIA_SELECTOR = "video, iframe, object, embed, canvas"

_IMAGES_JS = async_script(r"""
  const images = [];
  for (const img of document.images) {
    if (!visible(img) || !img.complete || !img.naturalWidth || !img.naturalHeight) continue;
    let nw = img.naturalWidth, nh = img.naturalHeight;
    // Con srcset le dimensioni naturali sono divise per la densità dichiarata (2x...): per i
    // pixel veri si ricarica l'immagine scelta (è già nella cache).
    if (img.srcset || (img.parentElement && img.parentElement.localName === "picture")) {
      try {
        const probe = new Image();
        probe.src = img.currentSrc || img.src;
        await probe.decode();
        nw = probe.naturalWidth; nh = probe.naturalHeight;
      } catch (e) {}
    }
    if (Math.min(nw, nh) < cfg.spacer) continue;
    images.push({rw: img.width, rh: img.height, nw, nh, fit: getComputedStyle(img).objectFit,
                 selector: cssPath(img), src: (img.currentSrc || img.src).slice(0, 300)});
  }
  const media = [];
  for (const el of document.querySelectorAll(cfg.media)) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width > vw + cfg.tolerance) media.push({selector: cssPath(el), tag: el.localName, width: Math.round(r.width)});
  }
  return {images, media, viewportWidth: vw};
""")


@register("R6a", "R6b", "R6c")
class ImageMeasures:
    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        ready = True
        if any(s.id in ("R6a", "R6b") for s in specs):
            ready = wait_for_images(page)
        data = page.main_frame.evaluate(_IMAGES_JS, {
            "spacer": SPACER_PX, "media": MEDIA_SELECTOR, "tolerance": TOLERANCE,
        })
        common = _common(page_url, width, state)
        out = []
        for spec in specs:
            if spec.id == "R6a":
                out.append(self.enlarged(spec, data, common, ready))
            elif spec.id == "R6b":
                out.append(self.distorted(spec, data, common, ready))
            elif spec.id == "R6c":
                out.append(self.media(spec, data, common))
        return out

    @staticmethod
    def enlarged(spec: MeasureSpec, data: dict, common: dict, ready: bool):
        checked = []
        for i in data["images"]:
            if i["rw"] < IMAGE_MIN_RENDERED_PX:
                continue
            ratio = max(i["rw"] / i["nw"], i["rh"] / i["nh"])
            side = max(i["nw"], i["nh"])
            checked.append({
                "selettore": i["selector"], "src": i["src"], "resa": f"{i['rw']}×{i['rh']}",
                "naturale": f"{i['nw']}×{i['nh']}", "rapporto": round(ratio, 2), "lato_maggiore": side,
                "ingrandita": ratio > ENLARGED_RATIO, "piccola": side < MIN_NATURAL_SIDE,
            })
        failing = [c for c in checked if c["ingrandita"] or c["piccola"]]
        failing.sort(key=lambda c: -c["rapporto"])
        detail = {
            "immagini": len(checked),
            "ingrandite": sum(c["ingrandita"] for c in checked),
            "piccole": sum(c["piccola"] for c in checked),
            "non_nitide_alta_densita": sum(c["rapporto"] > HIGH_DENSITY_RATIO for c in checked),
            "elenco": failing[:MAX_ELEMENTS],
        }
        if not ready:
            detail["immagini_non_caricate"] = True
        return spec.result(**common, valore=len(failing), elementi=[c["selettore"] for c in failing], dettaglio=detail)

    @staticmethod
    def distorted(spec: MeasureSpec, data: dict, common: dict, ready: bool):
        items = []
        for i in data["images"]:
            if i["fit"] != "fill" or not i["rw"] or not i["rh"]:
                continue
            deformation = abs((i["rw"] / i["rh"]) / (i["nw"] / i["nh"]) - 1) * 100
            items.append((deformation, i))
        items.sort(key=lambda x: -x[0])
        value = round(items[0][0]) if items else 0
        high = _limit(spec.soglia)
        over = [(d, i) for d, i in items if d > high]
        detail = {
            "immagini": len(items),
            "deformate": [
                {"selettore": i["selector"], "src": i["src"], "resa": f"{i['rw']}×{i['rh']}",
                 "naturale": f"{i['nw']}×{i['nh']}", "deformazione": round(d, 1)}
                for d, i in over[:MAX_ELEMENTS]
            ],
        }
        if not ready:
            detail["immagini_non_caricate"] = True
        return spec.result(**common, valore=value, elementi=[i["selector"] for _, i in over], dettaglio=detail)

    @staticmethod
    def media(spec: MeasureSpec, data: dict, common: dict):
        media = sorted(data["media"], key=lambda m: -m["width"])
        return spec.result(
            **common,
            valore=len(media),
            elementi=[m["selector"] for m in media],
            dettaglio={
                "larghezza_finestra": data["viewportWidth"],
                "elementi": [{"selettore": m["selector"], "tag": m["tag"], "larghezza": m["width"]}
                             for m in media[:MAX_ELEMENTS]],
            },
        )


def _limit(threshold: str | None) -> float:
    """Limite di una soglia "<= 5" (per elencare gli elementi oltre)."""
    match = re.match(r"^\s*<=?\s*(\d+(?:[.,]\d+)?)\s*$", threshold or "")
    return float(match.group(1).replace(",", ".")) if match else float("inf")


# --- R8: elementi fissi -----------------------------------------------------------------

FULL_SCREEN_SHARE = 0.9  # un elemento fisso che copre almeno così è l'impaginazione, non una barra
GRID = 60  # punti per lato per calcolare l'area coperta dall'unione dei rettangoli

_FIXED_JS = script(r"""
  const fixed = allElements().filter((el) => {
    const p = getComputedStyle(el).position;
    return (p === "fixed" || p === "sticky") && visible(el);
  });
  const set = new Set(fixed);
  const rects = [], full = [];
  for (const el of fixed) {
    let nested = false;
    for (let a = el.parentElement; a; a = a.parentElement) if (set.has(a)) { nested = true; break; }
    if (nested) continue;  // dentro un altro elemento fisso: conta già quello
    const r = el.getBoundingClientRect();
    const left = Math.max(0, r.left), top = Math.max(0, r.top);
    const right = Math.min(vw, r.right), bottom = Math.min(vh, r.bottom);
    if (right <= left || bottom <= top) continue;
    const share = (right - left) * (bottom - top) / (vw * vh);
    const item = {selector: cssPath(el), position: getComputedStyle(el).position,
                  share: Math.round(share * 1000) / 10, left, top, right, bottom};
    (share >= cfg.full ? full : rects).push(item);
  }
  let covered = 0;
  for (let i = 0; i < cfg.grid; i++) {
    for (let j = 0; j < cfg.grid; j++) {
      const x = (i + 0.5) * vw / cfg.grid, y = (j + 0.5) * vh / cfg.grid;
      if (rects.some((r) => x >= r.left && x < r.right && y >= r.top && y < r.bottom)) covered++;
    }
  }
  return {share: covered / (cfg.grid * cfg.grid), rects, full};
""")


@register("R8")
class FixedCoverage:
    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        data = page.main_frame.evaluate(_FIXED_JS, {"full": FULL_SCREEN_SHARE, "grid": GRID})
        rects = sorted(data["rects"], key=lambda r: -r["share"])
        return [
            spec.result(
                **_common(page_url, width, state),
                valore=round(data["share"] * 100, 1),
                elementi=[r["selector"] for r in rects],
                dettaglio={
                    "elementi": [{"selettore": r["selector"], "posizione": r["position"], "quota": r["share"]}
                                 for r in rects[:MAX_ELEMENTS]],
                    # Elementi fissi grandi quanto la finestra: l'impaginazione dell'oggetto (o uno
                    # sfondo), non una barra che copre il contenuto. Non contano nel valore.
                    "a_tutto_schermo": [r["selector"] for r in data["full"][:MAX_ELEMENTS]],
                },
            )
            for spec in specs
        ]


# --- R9, T2: blocco di contenuto principale ---------------------------------------------

MAIN_BLOCK_MIN_HEIGHT = 0.5  # si scende nel figlio più grande finché è alto almeno metà del genitore
FIXED_CONTAINER_RANGE = (760, 1030)  # T2: larghezze tipiche dei contenitori fissi
T2_WIDTHS = ("1280", "1920")

_MAIN_BLOCK_JS = script(r"""
  // Il blocco di contenuto principale: da body si scende nel figlio con l'area più grande,
  // finché è alto almeno metà del genitore; ci si ferma al primo più stretto del genitore.
  if (!body) return null;
  let el = body;
  let r = el.getBoundingClientRect();
  for (;;) {
    let best = null, bestArea = 0;
    for (const c of el.children) {
      if (NOT_CONTENT.has(c.localName) || !visible(c)) continue;
      const cr = c.getBoundingClientRect();
      const area = cr.width * cr.height;
      if (area > bestArea) { best = c; bestArea = area; }
    }
    if (!best) break;
    const br = best.getBoundingClientRect();
    if (br.height < cfg.minHeight * r.height) break;
    const narrower = br.width < r.width - cfg.tolerance;
    el = best; r = br;
    if (narrower) break;
  }
  return {width: Math.round(r.width), selector: cssPath(el), viewportWidth: vw};
""")


@register("R9", "T2")
class MainBlock:
    """R9 (a 1920) e T2 (confronto tra 1280 e 1920: si emette alla seconda delle due larghezze)."""

    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs
        self._widths: dict[str, dict[str, dict]] = {}  # indirizzo -> larghezza -> blocco
        self._emitted: set[str] = set()  # indirizzi per cui T2 è già stata emessa

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        block = page.main_frame.evaluate(_MAIN_BLOCK_JS, {"tolerance": TOLERANCE, "minHeight": MAIN_BLOCK_MIN_HEIGHT})
        common = _common(page_url, width, state)
        out = []
        for spec in specs:
            if block is None:
                if spec.id == "R9":
                    out.append(spec.not_measurable(**common, motivo="pagina senza body"))
                continue
            if spec.id == "R9":
                out.append(spec.result(
                    **common,
                    valore=round(block["width"] / block["viewportWidth"] * 100, 1),
                    esito=OK,  # indicazione, nessuna soglia per ora
                    elementi=[block["selector"]],
                    dettaglio={"larghezza_px": block["width"], "larghezza_finestra": block["viewportWidth"],
                               "selettore": block["selector"]},
                ))
            elif spec.id == "T2":
                out += self.fixed_container(spec, block, page_url, width, common)
        return out

    def fixed_container(self, spec: MeasureSpec, block: dict, page_url: str, width: "Width", common: dict) -> list:
        seen = self._widths.setdefault(page_url, {})
        if width.name in seen or page_url in self._emitted:
            return []  # già misurata a questa larghezza (altri stati): conta lo stato iniziale
        seen[width.name] = block
        if not all(w in seen for w in T2_WIDTHS):
            return []
        self._emitted.add(page_url)
        a, b = (seen[w]["width"] for w in T2_WIDTHS)
        low, high = FIXED_CONTAINER_RANGE
        fixed = abs(a - b) <= TOLERANCE and low <= a <= high and low <= b <= high
        return [spec.result(
            **common,
            valore=b,
            esito=INDIZIO if fixed else OK,
            elementi=[seen[T2_WIDTHS[-1]]["selector"]] if fixed else [],
            dettaglio={f"larghezza_a_{w}": seen[w]["width"] for w in T2_WIDTHS}
            | {f"selettore_a_{w}": seen[w]["selector"] for w in T2_WIDTHS},
        )]
