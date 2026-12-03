"""Motore "reflow": la pagina a 320 px di larghezza scorre in orizzontale? (WCAG 1.4.10)

Nessuna regola di axe-core misura il Reflow. Questo motore porta la finestra a 320×256 px
(come uno zoom al 400% su uno schermo 1280×1024, il riferimento del criterio), misura la
pagina e poi rimette la finestra com'era.

- La pagina scorre in orizzontale: errore sugli elementi che escono dallo schermo. Se
  l'elemento è un'immagine, una carta, un video, una tabella o un iframe l'esito è invece
  "da verificare": il criterio esclude i contenuti che hanno bisogno di due dimensioni.
- Un componente scorre in orizzontale al suo interno (una tabella, una linea del tempo...):
  "da verificare", per lo stesso motivo.
- La pagina non scorre ma un elemento esce dal bordo e resta tagliato: "da verificare",
  perché una parte del contenuto potrebbe non essere raggiungibile.

Misura soltanto: sovrapposizioni, testi tagliati dentro i componenti e leggibilità restano
da guardare a mano. Controlla il documento principale, non il contenuto degli iframe.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from a11y_pipeline import __version__
from a11y_pipeline.models import Finding, Outcome

if TYPE_CHECKING:
    from playwright.sync_api import Page

SC = "1.4.10"
HELP_URL = "https://www.w3.org/WAI/WCAG22/Understanding/reflow.html"
MAX_ELEMENTS = 20  # elementi elencati al massimo per tipo di problema e per stato

_MEASURE_JS = """(cfg) => {
  const root = document.documentElement;
  const body = document.body;
  const vw = root.clientWidth;
  const scroller = document.scrollingElement || root;
  const contentWidth = Math.max(scroller.scrollWidth, body ? body.scrollWidth : 0);

  // La pagina si lascia scorrere in orizzontale? Lo stile della finestra viene da <html> oppure,
  // se <html> lo lascia "visible", da <body>. Con hidden/clip l'utente non può scorrere (uno
  // script sì, quindi la prova con scrollTo vale solo negli altri casi).
  const rootOverflow = getComputedStyle(root).overflowX;
  const viewportOverflow = rootOverflow !== "visible" || !body ? rootOverflow : getComputedStyle(body).overflowX;
  let pageScroll = 0;
  if (viewportOverflow !== "hidden" && viewportOverflow !== "clip") {
    const x0 = window.scrollX, y0 = window.scrollY;
    window.scrollTo(1e7, y0);
    pageScroll = window.scrollX;
    window.scrollTo(x0, y0);
  }

  const TWO_D = new Set(["img", "svg", "canvas", "video", "table", "iframe", "object", "embed", "picture", "map"]);
  const FIELDS = new Set(["input", "textarea", "select"]);

  const visible = (el) => {
    const s = getComputedStyle(el);
    if (s.display === "none" || s.visibility === "hidden" || s.visibility === "collapse" || +s.opacity === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const sticksOut = (r) => r.right > vw + cfg.tolerance || r.left < -cfg.tolerance;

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
      tag: el.localName,
      role: el.getAttribute("role") || "",
      left: Math.round(r.left), right: Math.round(r.right), width: Math.round(r.width),
    }, extra || {});
  };

  // Un elemento "esce dallo schermo" per colpa sua se esce, se il genitore resta dentro
  // (altrimenti il colpevole è il genitore) e se nessun antenato lo taglia o lo fa scorrere.
  // Gli elementi fissi non allargano la pagina e non contano.
  const causesOverflow = (el) => {
    if (!visible(el) || !sticksOut(el.getBoundingClientRect())) return false;
    const parent = el.parentElement;
    if (parent && parent !== root && sticksOut(parent.getBoundingClientRect()) && visible(parent)) return false;
    for (let a = el; a && a !== root; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.position === "fixed") return false;
      if (a !== el && a !== body && s.overflowX !== "visible") return false;
    }
    return true;
  };

  const outside = [];
  const containers = [];
  let outsideTotal = 0, containersTotal = 0;
  const all = [root, ...(body ? [body, ...body.querySelectorAll("*")] : root.querySelectorAll("*"))];
  for (const el of all) {
    if (el !== root && el !== body && !FIELDS.has(el.localName)) {
      const s = getComputedStyle(el);
      if ((s.overflowX === "auto" || s.overflowX === "scroll") && el.clientWidth > 0
          && el.scrollWidth > el.clientWidth + cfg.tolerance && visible(el)) {
        containersTotal++;
        if (containers.length < cfg.max) containers.push(describe(el, {scrollWidth: el.scrollWidth, clientWidth: el.clientWidth}));
      }
    }
    if (causesOverflow(el)) {
      const r = el.getBoundingClientRect();
      if (pageScroll > cfg.tolerance) {
        // La pagina scorre verso destra: la allargano solo gli elementi che escono a destra.
        if (r.right <= vw + cfg.tolerance) continue;
      } else if (r.left >= vw || r.right <= 0) {
        // Pagina che non scorre: contano solo gli elementi tagliati dal bordo, non quelli del
        // tutto fuori dallo schermo (di solito menu nascosti a lato).
        continue;
      }
      outsideTotal++;
      if (outside.length < cfg.max) {
        const twoD = TWO_D.has(el.localName) || ["img", "application", "grid", "treegrid"].includes(el.getAttribute("role"));
        outside.push(describe(el, {twoD}));
      }
    }
  }
  return {viewportWidth: vw, contentWidth, pageScroll, outside, outsideTotal, containers, containersTotal};
}"""


class ReflowEngine:
    """Controllo del criterio 1.4.10 Reflow a 320×256 px (motore di questo progetto)."""

    name = "reflow"
    resizes_page = True  # cambia la dimensione della finestra durante il controllo

    def __init__(self, width: int = 320, height: int = 256, settle_ms: int = 500, tolerance: int = 1) -> None:
        self.width = width
        self.height = height
        self.settle_ms = settle_ms
        self.tolerance = tolerance
        self._warnings: list[str] = []

    @property
    def version(self) -> str:
        return __version__

    def run_options(self) -> dict:
        return {"viewport": f"{self.width}x{self.height}"}

    def covered_criteria(self) -> set[str]:
        return {SC}

    def pop_warnings(self) -> list[str]:
        warnings, self._warnings = self._warnings, []
        return warnings

    def scan(self, page: "Page", page_url: str, state: str) -> list[Finding]:
        original = page.viewport_size
        try:
            page.set_viewport_size({"width": self.width, "height": self.height})
            page.wait_for_timeout(self.settle_ms)
            data = page.main_frame.evaluate(_MEASURE_JS, {"tolerance": self.tolerance, "max": MAX_ELEMENTS})
        except Exception as exc:  # documento non HTML, pagina che cambia indirizzo...
            self._warnings.append(f"controllo a {self.width} px non eseguito: {str(exc).splitlines()[0]}")
            return []
        finally:
            if original:
                try:
                    page.set_viewport_size(original)
                    page.wait_for_timeout(self.settle_ms)
                except Exception:
                    pass
        return self.findings_from(data, page_url=page_url, state=state, frame_url=page.url)

    def findings_from(self, data: dict, *, page_url: str, state: str, frame_url: str) -> list[Finding]:
        """Converte la misura nel formato comune (una riga per elemento)."""
        size = f"{self.width}×{self.height} px"
        content = data["contentWidth"]
        scrolls = data["pageScroll"] > self.tolerance

        def finding(rule_id: str, outcome: Outcome, item: dict, message: str) -> Finding:
            return Finding(
                page_url=page_url,
                state=state,
                frame_url=frame_url,
                third_party=False,
                engine=self.name,
                engine_version=self.version,
                rule_id=rule_id,
                outcome=outcome,
                sc=SC,
                selector=item["selector"],
                html=item["html"],
                message=message,
                help_url=HELP_URL,
                impact="serious" if outcome is Outcome.FAILED else None,
                width=f"{self.width}x{self.height}",
            )

        def position(item: dict) -> str:
            return f"va da {item['left']} a {item['right']} px (larghezza {item['width']} px)"

        findings: list[Finding] = []
        if scrolls:
            intro = (
                f"A {size} (come uno zoom al 400%) la pagina scorre in orizzontale: "
                f"il contenuto è largo {content} px invece di {data['viewportWidth']}."
            )
            for item in data["outside"]:
                if item["twoD"]:
                    findings.append(finding(
                        "reflow-contenuto-bidimensionale", Outcome.CANT_TELL, item,
                        f"{intro} Questo elemento esce dallo schermo: {position(item)}. È ammesso solo se il "
                        "contenuto ha bisogno di due dimensioni per essere capito (carte geografiche, immagini "
                        "da esplorare, tabelle di dati, giochi); altrimenti è un errore.",
                    ))
                else:
                    findings.append(finding(
                        "reflow-scorrimento-pagina", Outcome.FAILED, item,
                        f"{intro} Questo elemento esce dallo schermo: {position(item)}.",
                    ))
            if not data["outside"]:
                findings.append(finding(
                    "reflow-scorrimento-pagina", Outcome.FAILED,
                    {"selector": "html", "html": "<html>"},
                    f"{intro} Non è stato possibile individuare l'elemento che la allarga.",
                ))
        else:
            for item in data["outside"]:
                findings.append(finding(
                    "reflow-contenuto-tagliato", Outcome.CANT_TELL, item,
                    f"A {size} questo elemento esce dal bordo dello schermo ({position(item)}) e la pagina "
                    "non scorre: la parte oltre il bordo potrebbe non essere raggiungibile. Verificare che "
                    "non si perdano contenuti o funzioni.",
                ))
        for item in data["containers"]:
            findings.append(finding(
                "reflow-scorrimento-componente", Outcome.CANT_TELL, item,
                f"A {size} questo componente scorre in orizzontale al suo interno (contenuto largo "
                f"{item['scrollWidth']} px, visibili {item['clientWidth']} px). È ammesso solo se il contenuto "
                "ha bisogno di due dimensioni (carte, linee del tempo, tabelle di dati); altrimenti il "
                "testo dovrebbe andare a capo.",
            ))

        for label, total, shown in (
            ("elementi che escono dallo schermo", data["outsideTotal"], len(data["outside"])),
            ("componenti che scorrono in orizzontale", data["containersTotal"], len(data["containers"])),
        ):
            if total > shown:
                self._warnings.append(f"controllo a {self.width} px: {total} {label}, elencati i primi {shown}")
        return findings
