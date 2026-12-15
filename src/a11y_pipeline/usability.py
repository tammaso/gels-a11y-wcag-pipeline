"""Misure di usabilità (docs/catena.md, §6).

Dagli eventi della pagina:

- U1 ``risorse_mancanti``: risposte 4xx/5xx di immagini, script, fogli di stile, audio e video.
- U2 ``errori_script``: eccezioni JavaScript non gestite e messaggi di errore della console.

Gli eventi si ascoltano fin dall'apertura della pagina (``attach``, chiamato prima del
caricamento). A ogni controllo la misura riporta gli eventi nuovi: quelli arrivati dal controllo
precedente e mai visti prima su quella pagina a quella larghezza. Così, quando l'esplorazione
riapre la pagina per raggiungere un altro stato, gli errori del caricamento non si ripetono e
in ogni stato restano quelli causati dai comandi.

Dal caricamento (una volta, alla larghezza di base, prima di ogni azione dell'esplorazione):

- U3 ``avvio_automatico``: audio o video che suonano da soli 3 s dopo il caricamento;
- U6 ``peso_pagina``: byte scaricati fino a quando la rete si ferma (al massimo 10 s dopo il
  caricamento);
- U7 ``tempo_caricamento``: Largest Contentful Paint (e i tempi di ``load`` e
  ``DOMContentLoaded``).

Dal contenuto della pagina (alla larghezza di base, in ogni stato):

- U4 ``comandi_solo_icona``: comandi senza testo visibile;
- U8 ``plugin``: ``object``, ``embed``, ``applet`` e file ``.swf``;
- U9 ``finestre_esterne``: collegamenti con ``target=_blank`` e chiamate a ``window.open``;
- U10 ``giustificato_senza_sillabazione``: blocchi di testo giustificati senza sillabazione.

Negli stati dell'esplorazione automatica:

- U5 ``chiusura_con_esc``: la finestra aperta da un comando si chiude con Esc?
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from a11y_pipeline.measures import NON_MISURABILE, OK, MeasureSpec, register
from a11y_pipeline.pagejs import script

if TYPE_CHECKING:
    from playwright.sync_api import ConsoleMessage, Page, Request, Response

    from a11y_pipeline.widths import Width

RESOURCE_TYPES = {"image", "script", "stylesheet", "media"}  # media: audio e video
MAX_LISTED = 20  # risorse o errori elencati al massimo nel dettaglio
MESSAGE_LENGTH = 300
# Chrome scrive in console anche le risposte 4xx/5xx: sono già in U1 (o sono chiamate di dati).
_NETWORK_MESSAGE = "Failed to load resource"


@register("U1", "U2")
class PageEvents:
    """U1 e U2: ascolta risposte, eccezioni e console di ogni pagina aperta."""

    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs
        self._events: dict[int, list[tuple[str, tuple, dict]]] = {}  # pagina -> (misura, chiave, dati)
        self._read: dict[int, int] = {}  # pagina -> eventi già riportati
        self._seen: dict[tuple[str, str], set] = {}  # (indirizzo, larghezza) -> eventi già riportati

    def attach(self, page: "Page") -> None:
        key = id(page)
        events: list[tuple[str, tuple, dict]] = []
        self._events[key] = events
        self._read[key] = 0

        def on_response(response: "Response") -> None:
            try:
                status = response.status
                kind = response.request.resource_type
            except Exception:
                return
            if status >= 400 and kind in RESOURCE_TYPES:
                events.append(("U1", (response.url, status), {"url": response.url, "stato": status, "tipo": kind}))

        def on_page_error(error: Exception) -> None:
            name = getattr(error, "name", "") or ""
            message = getattr(error, "message", None) or str(error)
            text = (f"{name}: {message}" if name and not message.startswith(name) else message)[:MESSAGE_LENGTH]
            events.append(("U2", ("eccezione", text), {"tipo": "eccezione", "messaggio": text}))

        def on_console(message: "ConsoleMessage") -> None:
            try:
                if message.type != "error":
                    return
                text = message.text[:MESSAGE_LENGTH]
                location = message.location or {}
            except Exception:
                return
            if text.startswith(_NETWORK_MESSAGE):
                return
            data = {"tipo": "console", "messaggio": text}
            if location.get("url"):
                data["origine"] = f"{location['url']}:{location.get('lineNumber', 0) + 1}"
            events.append(("U2", ("console", text), data))

        def on_close(_page: "Page") -> None:
            self._events.pop(key, None)
            self._read.pop(key, None)

        page.on("response", on_response)
        page.on("pageerror", on_page_error)
        page.on("console", on_console)
        page.on("close", on_close)

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        common = {"page_url": page_url, "larghezza": width.name, "stato": state}
        key = id(page)
        if key not in self._events:
            return [
                s.not_measurable(**common, motivo="pagina aperta senza l'ascolto degli eventi")
                for s in specs
            ]
        events = self._events[key]
        new, self._read[key] = events[self._read[key]:], len(events)
        seen = self._seen.setdefault((page_url, width.name), set())
        fresh: dict[str, list[dict]] = {"U1": [], "U2": []}
        for measure_id, event_key, data in new:
            if (measure_id, event_key) in seen:
                continue
            seen.add((measure_id, event_key))
            fresh[measure_id].append(data)

        out = []
        for spec in specs:
            items = fresh.get(spec.id, [])
            name = "risorse" if spec.id == "U1" else "errori"
            out.append(spec.result(**common, valore=len(items), dettaglio={name: items[:MAX_LISTED]}))
        return out


# --- U3, U6, U7: caricamento ------------------------------------------------------------

AUTOPLAY_DELAY_S = 3.0  # U3: audio e video si controllano 3 s dopo il caricamento
NETWORK_IDLE_S = 1.0  # U6: la rete è ferma se per tanto non parte né finisce nessuna richiesta
NETWORK_MAX_S = 10.0  # U6: al massimo fino a 10 s dopo il caricamento
POLL_MS = 200

_AUTOPLAY_JS = """() => Array.from(document.querySelectorAll("audio, video"))
  .filter((m) => !m.paused && !m.ended && m.currentTime > 0 && !m.muted && m.volume > 0
    && (m.webkitAudioDecodedByteCount === undefined || m.webkitAudioDecodedByteCount > 0))
  .map((m) => ({tag: m.localName, src: (m.currentSrc || m.src || "").slice(0, 300),
                secondi: Math.round(m.currentTime * 10) / 10}))"""

_TIMING_JS = """() => new Promise((resolve) => {
  let lcp = null;
  try {
    new PerformanceObserver((list) => { for (const e of list.getEntries()) lcp = e.startTime; })
      .observe({type: "largest-contentful-paint", buffered: true});
  } catch (e) {}
  const nav = performance.getEntriesByType("navigation")[0];
  setTimeout(() => resolve({
    lcp,
    load: nav && nav.loadEventStart > 0 ? nav.loadEventStart : null,
    dcl: nav && nav.domContentLoadedEventStart > 0 ? nav.domContentLoadedEventStart : null,
  }), 100);
})"""


class _Network:
    """Richieste di una pagina dall'apertura in poi."""

    def __init__(self) -> None:
        self.opened = time.monotonic()
        self.load: float | None = None
        self.last = self.opened  # ultima richiesta partita o finita
        self.pending: set["Request"] = set()
        self.finished: list["Request"] = []
        self.failed = 0
        self.cache_disabled = False


@register("U3", "U6", "U7")
class LoadMeasures:
    """U3, U6 e U7: si misurano sulla pagina appena aperta, dopo aver atteso il caricamento.

    La cache del browser è disattivata (protocollo CDP di Chrome): il peso e i tempi sono quelli
    di una prima visita, e non dipendono dagli oggetti controllati prima nello stesso lancio.
    """

    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs
        self._pages: dict[int, _Network] = {}

    def attach(self, page: "Page") -> None:
        key = id(page)
        net = _Network()
        self._pages[key] = net
        try:
            cdp = page.context.new_cdp_session(page)
            cdp.send("Network.enable")
            cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
            net.cache_disabled = True
        except Exception:  # browser senza CDP: si misura con la cache
            pass

        def on_request(request: "Request") -> None:
            net.pending.add(request)
            net.last = time.monotonic()

        def on_finished(request: "Request") -> None:
            net.pending.discard(request)
            net.finished.append(request)
            net.last = time.monotonic()

        def on_failed(request: "Request") -> None:
            net.pending.discard(request)
            net.failed += 1
            net.last = time.monotonic()

        def on_load(_page: "Page") -> None:
            if net.load is None:
                net.load = time.monotonic()

        def on_close(_page: "Page") -> None:
            self._pages.pop(key, None)

        page.on("request", on_request)
        page.on("requestfinished", on_finished)
        page.on("requestfailed", on_failed)
        page.on("load", on_load)
        page.on("close", on_close)

    def wait(self, page: "Page", net: _Network, specs: list[MeasureSpec]) -> None:
        """Attende 3 s dal caricamento (U3, U7) e, per U6, che la rete si fermi (al massimo 10 s)."""
        ids = {s.id for s in specs}
        load = net.load or net.opened
        min_wait = AUTOPLAY_DELAY_S if ids & {"U3", "U7"} else 0.0
        while True:
            now = time.monotonic()
            if now >= load + min_wait and (
                "U6" not in ids or now - net.last >= NETWORK_IDLE_S or now >= load + NETWORK_MAX_S
            ):
                return
            page.wait_for_timeout(POLL_MS)

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        common = {"page_url": page_url, "larghezza": width.name, "stato": state}
        net = self._pages.get(id(page))
        if net is None:
            return [s.not_measurable(**common, motivo="pagina aperta senza l'ascolto della rete") for s in specs]
        self.wait(page, net, specs)
        out = []
        for spec in specs:
            if spec.id == "U3":
                out.append(self.autoplay(spec, page, common))
            elif spec.id == "U6":
                out.append(self.weight(spec, net, common))
            elif spec.id == "U7":
                out.append(self.timing(spec, page, common))
        return out

    @staticmethod
    def autoplay(spec: MeasureSpec, page: "Page", common: dict):
        playing: list[dict] = []
        for frame in page.frames:
            try:
                found = frame.evaluate(_AUTOPLAY_JS)
            except Exception:  # frame chiuso o non raggiungibile
                continue
            for item in found:
                if frame != page.main_frame:
                    item["frame"] = frame.url[:300]
                playing.append(item)
        return spec.result(**common, valore=len(playing), dettaglio={"in_riproduzione": playing[:MAX_LISTED]})

    @staticmethod
    def weight(spec: MeasureSpec, net: _Network, common: dict):
        total = 0
        unknown = 0
        by_type: dict[str, dict[str, int]] = {}
        for request in list(net.finished):
            try:
                sizes = request.sizes()
                size = max(0, sizes["responseBodySize"]) + max(0, sizes["responseHeadersSize"])
            except Exception:
                size = 0
                unknown += 1
            entry = by_type.setdefault(request.resource_type, {"richieste": 0, "byte": 0})
            entry["richieste"] += 1
            entry["byte"] += size
            total += size
        pending: dict[str, int] = {}
        for request in list(net.pending):
            pending[request.resource_type] = pending.get(request.resource_type, 0) + 1
        detail = {
            "richieste": len(net.finished),
            "per_tipo": dict(sorted(by_type.items(), key=lambda kv: -kv[1]["byte"])),
            # Ancora in corso quando si misura (di solito audio e video in streaming): non contano.
            "in_corso": pending,
            "non_riuscite": net.failed,
            "cache_disattivata": net.cache_disabled,
        }
        if unknown:
            detail["dimensione_sconosciuta"] = unknown
        return spec.result(**common, valore=total, esito=OK, dettaglio=detail)  # soglia da decidere

    @staticmethod
    def timing(spec: MeasureSpec, page: "Page", common: dict):
        data = page.main_frame.evaluate(_TIMING_JS)
        detail = {
            "load_ms": None if data["load"] is None else round(data["load"]),
            "domcontentloaded_ms": None if data["dcl"] is None else round(data["dcl"]),
        }
        if data["lcp"] is None:
            detail["motivo"] = "Largest Contentful Paint non disponibile"
            return spec.result(**common, valore=None, esito=NON_MISURABILE, dettaglio=detail)
        return spec.result(**common, valore=round(data["lcp"]), dettaglio=detail)


# --- U4, U8, U9, U10: contenuto della pagina --------------------------------------------

JUSTIFIED_MIN_CHARS = 200  # U10: blocchi di testo con almeno tanti caratteri
ICON_FONT_PATTERN = r"icon|awesome|material|symbol|glyph|fontello|dashicons|feather"

# U9: conta le chiamate a window.open (in ogni documento della pagina, prima dei suoi script).
_WINDOW_OPEN_INIT = """(() => {
  const original = window.open;
  const calls = [];
  Object.defineProperty(window, "__a11yWindowOpen", {value: calls, enumerable: false});
  window.open = function (url) {
    try { calls.push(String(url === undefined ? "" : url).slice(0, 300)); } catch (e) {}
    return original.apply(this, arguments);
  };
})();"""

_WINDOW_OPEN_JS = "() => window.__a11yWindowOpen ? Array.from(window.__a11yWindowOpen) : null"

_CONTENT_JS = script(r"""
  const COMMANDS = 'a[href], button, summary, [role="button"], [role="link"], [onclick], '
    + 'input[type="button"], input[type="submit"], input[type="reset"], input[type="image"]';
  const ICON_FONT = new RegExp(cfg.iconFont, "i");
  const LETTERS = /[\p{L}\p{N}]/u;
  const visibleText = (el) => {
    if (el.localName === "input") return el.type !== "image" && LETTERS.test(el.value || "");
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!LETTERS.test(n.textContent)) continue;
      const p = n.parentElement;
      if (!p || !visible(p) || ICON_FONT.test(getComputedStyle(p).fontFamily)) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      const r = range.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1 || r.right <= 0) continue;  // anche text-indent: -9999px
      if (srOnly(p)) continue;
      return true;
    }
    return false;
  };
  const kind = (el) => {
    if (el.localName === "input" && el.type === "image") return "immagine";
    if (el.querySelector("img, picture, canvas")) return "immagine";
    if (el.querySelector("svg")) return "svg";
    if (ICON_FONT.test(getComputedStyle(el).fontFamily) || /[-]/.test(el.textContent)) return "icona";
    for (const d of [el, ...el.querySelectorAll("*")]) {
      if (ICON_FONT.test(getComputedStyle(d).fontFamily)) return "icona";
      for (const pseudo of ["::before", "::after"]) {
        const c = getComputedStyle(d, pseudo).content;
        if (c && c !== "none" && c !== "normal" && c !== '""') return "icona";
      }
      if (getComputedStyle(d).backgroundImage !== "none") return "immagine_di_sfondo";
    }
    // Solo simboli senza lettere né cifre ("+", "×", "☰"...), o testo per i lettori di schermo.
    if (el.textContent.replace(/[\p{L}\p{N}\s]/gu, "")) return "simbolo";
    return "altro";
  };
  const name = (el) => (el.getAttribute("aria-label") || el.getAttribute("title")
    || (el.querySelector("img[alt]") || {}).alt || el.getAttribute("alt") || "").trim().slice(0, 120);

  const commands = [];
  if (cfg.icons) {
    const all = Array.from(document.querySelectorAll(COMMANDS));
    const set = new Set(all);
    for (const el of all) {
      if (!visible(el)) continue;
      let nested = false;
      for (let a = el.parentElement; a; a = a.parentElement) if (set.has(a)) { nested = true; break; }
      if (nested || visibleText(el)) continue;
      commands.push({selector: cssPath(el), kind: kind(el), name: name(el)});
    }
  }

  const plugins = [];
  if (cfg.plugins) {
    for (const el of document.querySelectorAll("object, embed, applet")) {
      plugins.push({selector: cssPath(el), tag: el.localName, type: el.getAttribute("type") || "",
                    src: (el.getAttribute("data") || el.getAttribute("src") || el.getAttribute("code") || "").slice(0, 300)});
    }
    for (const el of document.querySelectorAll("[src], [href], [data], param[value]")) {
      if (el.closest("object, embed, applet")) continue;
      const v = el.getAttribute("src") || el.getAttribute("href") || el.getAttribute("data") || el.getAttribute("value") || "";
      if (/\.swf(?:[?#]|$)/i.test(v.trim())) plugins.push({selector: cssPath(el), tag: el.localName, type: "", src: v.slice(0, 300)});
    }
  }

  const blank = [];
  if (cfg.windows) {
    for (const el of document.querySelectorAll("a[target], area[target]")) {
      if (el.getAttribute("target").trim().toLowerCase() === "_blank") {
        blank.push({selector: cssPath(el), href: (el.getAttribute("href") || "").slice(0, 300)});
      }
    }
  }

  const justified = [];
  if (cfg.justified) {
    for (const el of leafTextBlocks(cfg.blockChars)) {
      const s = getComputedStyle(el);
      if (s.textAlign === "justify" && s.hyphens !== "auto") justified.push(cssPath(el));
    }
  }
  return {commands, plugins, blank, justified};
""")


@register("U4", "U8", "U9", "U10")
class PageContent:
    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs

    def attach(self, page: "Page") -> None:
        if any(s.id == "U9" for s in self.specs):
            page.add_init_script(_WINDOW_OPEN_INIT)

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        ids = {s.id for s in specs}
        data = page.main_frame.evaluate(_CONTENT_JS, {
            "icons": "U4" in ids, "plugins": "U8" in ids, "windows": "U9" in ids, "justified": "U10" in ids,
            "iconFont": ICON_FONT_PATTERN, "blockChars": JUSTIFIED_MIN_CHARS,
        })
        common = {"page_url": page_url, "larghezza": width.name, "stato": state}
        out = []
        for spec in specs:
            if spec.id == "U4":
                out.append(self.icon_only(spec, data["commands"], common))
            elif spec.id == "U8":
                items = data["plugins"]
                out.append(spec.result(
                    **common, valore=len(items), elementi=[p["selector"] for p in items],
                    dettaglio={"elementi": [
                        {"selettore": p["selector"], "tag": p["tag"], "tipo": p["type"], "file": p["src"]}
                        for p in items[:MAX_LISTED]
                    ]},
                ))
            elif spec.id == "U9":
                out.append(self.new_windows(spec, data["blank"], self.window_open_calls(page), common))
            elif spec.id == "U10":
                items = data["justified"]
                out.append(spec.result(**common, valore=len(items), elementi=items, dettaglio={"blocchi": len(items)}))
        return out

    @staticmethod
    def icon_only(spec: MeasureSpec, items: list[dict], common: dict):
        kinds: dict[str, int] = {}
        for c in items:
            kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
        return spec.result(
            **common, valore=len(items), esito=OK,  # indicazione
            elementi=[c["selector"] for c in items],
            dettaglio={"per_tipo": kinds, "comandi": [
                {"selettore": c["selector"], "tipo": c["kind"], "nome": c["name"]} for c in items[:MAX_LISTED]
            ]},
        )

    @staticmethod
    def new_windows(spec: MeasureSpec, links: list[dict], calls: list[str] | None, common: dict):
        detail = {
            "collegamenti_target_blank": len(links),
            "chiamate_window_open": None if calls is None else len(calls),
            "collegamenti": [{"selettore": x["selector"], "href": x["href"]} for x in links[:MAX_LISTED]],
        }
        if calls:
            detail["window_open"] = calls[:MAX_LISTED]
        return spec.result(
            **common, valore=len(links) + len(calls or []), esito=OK,  # indicazione
            elementi=[x["selector"] for x in links], dettaglio=detail,
        )

    @staticmethod
    def window_open_calls(page: "Page") -> list[str] | None:
        """Chiamate a window.open in tutti i documenti della pagina; None se non si possono contare."""
        calls: list[str] = []
        counted = False
        for frame in page.frames:
            try:
                found = frame.evaluate(_WINDOW_OPEN_JS)
            except Exception:
                continue
            if found is not None:
                counted = True
                calls += found
        return calls if counted else None


# --- U5: chiusura con Esc --------------------------------------------------------------

WINDOW_SHARE = 0.3  # un elemento fisso nuovo che copre più di così è una finestra
ESC_WAIT_MS = 1_000  # tempo concesso alla finestra per chiudersi (animazioni)
_ESC_MARK = "data-a11y-esc"

_WINDOWS_JS = script(r"""
  // Finestre: role=dialog o alertdialog, <dialog open>, aria-modal=true; elementi fissi che
  // coprono più di cfg.share della finestra. Si segnano con un attributo per ritrovarle dopo Esc.
  for (const el of document.querySelectorAll(`[${cfg.mark}]`)) el.removeAttribute(cfg.mark);
  const dialogs = Array.from(document.querySelectorAll(
    'dialog[open], [role="dialog"], [role="alertdialog"], [aria-modal="true"]')).filter(visible);
  const outer = (list) => list.filter((el) => !list.some((o) => o !== el && o.contains(el)));
  const fixed = outer(allElements().filter((el) => {
    if (getComputedStyle(el).position !== "fixed" || !visible(el)) return false;
    const r = el.getBoundingClientRect();
    const w = Math.max(0, Math.min(vw, r.right) - Math.max(0, r.left));
    const h = Math.max(0, Math.min(vh, r.bottom) - Math.max(0, r.top));
    return w * h / (vw * vh) > cfg.share;
  }));
  const items = [];
  // Tutte, anche una dentro l'altra: la finestra aperta dal comando può stare dentro una già
  // aperta all'inizio (la scheda di un atlante e, dentro, il visore dell'immagine).
  for (const el of dialogs) {
    const kind = el.localName === "dialog" ? "dialog" : el.getAttribute("role") === "alertdialog" ? "alertdialog"
      : el.getAttribute("role") === "dialog" ? "role_dialog" : "aria_modal";
    items.push({el, kind});
  }
  for (const el of fixed) {
    if (!items.some((i) => i.el === el)) items.push({el, kind: "elemento_fisso"});
  }
  return items.map((item, index) => {
    item.el.setAttribute(cfg.mark, String(index));
    return {index, kind: item.kind, selector: cssPath(item.el)};
  });
""")

_CLOSED_JS = script(r"""
  // Per ogni finestra segnata: true se è chiusa (tolta dalla pagina o non più visibile).
  return cfg.indexes.map((i) => {
    const el = document.querySelector(`[${cfg.mark}="${i}"]`);
    return !el || !visible(el);
  });
""")

_UNMARK_JS = f"""() => {{ for (const el of document.querySelectorAll("[{_ESC_MARK}]")) el.removeAttribute("{_ESC_MARK}"); }}"""


@register("U5")
class EscapeCloses:
    """U5: negli stati dell'esplorazione che mostrano una finestra, Esc la chiude?

    Gira solo durante l'esplorazione automatica (``exploration_only``), che dopo il controllo
    riapre la pagina e ripete i clic se Esc ha cambiato lo stato (``changes_page``); con uno
    scenario scritto a mano chiudere la finestra lo interromperebbe. Nello stato iniziale si
    annotano le finestre e gli elementi fissi grandi già presenti: non li ha aperti un comando.
    Se lo stato non mostra finestre, la misura non dà risultati.
    """

    exploration_only = True
    changes_page = True

    def __init__(self, specs: list[MeasureSpec]) -> None:
        self.specs = specs
        self._initial: dict[tuple[str, str], set[str]] = {}  # (indirizzo, larghezza) -> elementi fissi grandi

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        from a11y_pipeline.runner import INITIAL_STATE

        windows = page.main_frame.evaluate(_WINDOWS_JS, {"share": WINDOW_SHARE, "mark": _ESC_MARK})
        key = (page_url, width.name)
        if state == INITIAL_STATE:
            self._initial[key] = {w["selector"] for w in windows}
            page.main_frame.evaluate(_UNMARK_JS)
            return []
        # Le finestre già aperte nello stato iniziale non le ha aperte il comando.
        known = self._initial.get(key, set())
        windows = [w for w in windows if w["selector"] not in known]
        if not windows:
            page.main_frame.evaluate(_UNMARK_JS)
            return []
        indexes = [w["index"] for w in windows]
        page.keyboard.press("Escape")
        closed = [False] * len(windows)
        waited = 0
        while True:
            closed = page.main_frame.evaluate(_CLOSED_JS, {"indexes": indexes, "mark": _ESC_MARK})
            if any(closed) or waited >= ESC_WAIT_MS:
                break
            page.wait_for_timeout(100)
            waited += 100
        try:
            page.main_frame.evaluate(_UNMARK_JS)
        except Exception:
            pass
        closes = any(closed)
        common = {"page_url": page_url, "larghezza": width.name, "stato": state}
        return [
            spec.result(
                **common,
                valore=0 if closes else 1,  # 1 = la finestra resta aperta
                elementi=[] if closes else [w["selector"] for w in windows],
                dettaglio={"finestre": [
                    {"selettore": w["selector"], "tipo": w["kind"], "chiusa": c} for w, c in zip(windows, closed)
                ]},
            )
            for spec in specs
        ]
