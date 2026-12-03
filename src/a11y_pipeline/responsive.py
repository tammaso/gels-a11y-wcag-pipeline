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

Le misure guardano il documento principale, non il contenuto degli iframe.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from a11y_pipeline import __version__
from a11y_pipeline.catalog import load_catalog
from a11y_pipeline.measures import DA_VERIFICARE, MAX_ELEMENTS, OK, OLTRE_SOGLIA, MeasureSpec, register
from a11y_pipeline.models import Finding, Outcome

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
