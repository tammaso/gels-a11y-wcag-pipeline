"""Esplorazione automatica: trova da sola le pagine e gli stati da controllare.

Partendo da uno o più indirizzi, l'esplorazione:

- segue i collegamenti che restano nell'ambito (per default la cartella dell'indirizzo di
  partenza), comprese le "pagine" delle applicazioni a pagina singola (``#/...``);
- in ogni pagina clicca i comandi visibili (pulsanti, menu, schede, caselle, elementi
  cliccabili senza ruolo) e, se compare contenuto nuovo, controlla la pagina in quello stato;
- dagli stati nuovi prova solo i comandi comparsi con l'ultimo clic (quelli dentro un menu o
  una finestra appena aperti), fino alla profondità indicata. Così ogni componente viene visto
  nei suoi stati senza provare tutte le combinazioni.

Non serve dichiarare la struttura del sito, solo le regole: ambito, cosa non cliccare, limiti.
Ogni comando provato o saltato finisce nel report, così si vede cosa è stato visto e cosa no.

Sicurezza: non invia moduli, non clicca comandi con nomi a rischio (esci, elimina, acquista,
invia...), non segue collegamenti fuori dall'ambito e chiude le finestre che si aprono.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Callable
from urllib.parse import urlsplit, urlunsplit

from a11y_pipeline.browser import NotHtml
from a11y_pipeline.models import ExplorationStep, PageResult, StepOutcome
from a11y_pipeline.runner import INITIAL_STATE, check_other_widths, default_plan, page_hooks, scan_state

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from a11y_pipeline.browser import BrowserSession
    from a11y_pipeline.engines import Engine
    from a11y_pipeline.measures import Measure
    from a11y_pipeline.widths import WidthPlan

# Comandi che non vanno mai cliccati in automatico, riconosciuti dal nome accessibile.
RISKY_NAMES = re.compile(
    r"\b(esci|logout|log ?out|sign ?out|disconnett\w*|elimin\w*|cancell\w*|rimuov\w*|svuot\w*|"
    r"delete|remove|acquist\w*|compra|paga|pagamento|buy|pay|checkout|invia|send|submit|"
    r"stampa|print|scarica|download|unsubscribe|disiscriviti)\b",
    re.IGNORECASE,
)

# Collegamenti a documenti da controllare a parte (non sono pagine HTML).
NON_HTML_SUFFIXES = {
    ".pdf", ".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".ods", ".csv", ".ppt", ".pptx",
    ".odp", ".epub", ".zip", ".rar", ".7z", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg",
    ".mp3", ".wav", ".ogg", ".mp4", ".webm", ".mov", ".txt", ".json", ".xml",
}

# Ruoli che rendono un <a href> un comando e non un collegamento a un'altra pagina.
_ACTION_ROLES = {
    "button", "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "switch",
    "checkbox", "radio", "option", "treeitem",
}

CLICK_TIMEOUT_MS = 1_500
MARK_WAIT_MS = 5_000  # attesa massima perché un comando nascosto torni visibile
MARK_RETRY_MS = 250
MAX_REPLAY_WAIT_S = 20.0  # attesa massima prima di ripetere un clic (vedi _Explorer.click_at)

# Elenco dei comandi visibili nel documento principale, nell'ordine del documento.
# Ogni comando è identificato da ruolo, nome accessibile e numero d'ordine tra quelli con lo
# stesso ruolo e nome: così lo si ritrova anche dopo aver ricaricato la pagina.
_ENUMERATE_JS = r"""
function enumerate(cfg) {
  const SEMANTIC = "a[href], button, summary, input[type=checkbox], input[type=radio], " +
    "input[type=button], input[type=submit], input[type=reset], input[type=image], " +
    "[role=button], [role=link], [role=tab], [role=menuitem], [role=menuitemcheckbox], " +
    "[role=menuitemradio], [role=switch], [role=checkbox], [role=radio], [role=option], " +
    "[role=treeitem], [aria-expanded], [aria-haspopup], [onclick]";
  const CONTAINERS = "header, nav, footer, aside, main, section, article, form, dialog, " +
    "[role=dialog], [role=alertdialog], [role=region], [role=navigation], [role=banner], " +
    "[role=contentinfo], [role=complementary], [role=main], [role=menu], [role=toolbar], [role=tabpanel]";
  const TAG_ROLE = {A: "link", BUTTON: "button", SUMMARY: "button"};
  const clean = s => (s || "").replace(/\s+/g, " ").trim();
  const hash = s => {
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193); }
    return (h >>> 0).toString(16);
  };
  const visible = el => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    const s = getComputedStyle(el);
    return s.visibility === "visible" && s.display !== "none" && !el.closest("[inert]");
  };
  const nameOf = el => {
    const ids = clean(el.getAttribute("aria-labelledby"));
    if (ids) {
      const t = clean(ids.split(" ").map(id => document.getElementById(id)?.textContent || "").join(" "));
      if (t) return t;
    }
    const label = clean(el.getAttribute("aria-label"));
    if (label) return label;
    if (el.labels && el.labels.length) {
      const t = clean([...el.labels].map(l => l.textContent).join(" "));
      if (t) return t;
    }
    const text = clean(el.innerText ?? el.textContent);
    if (text) return text;
    const img = el.querySelector("img[alt]");
    if (img && clean(img.alt)) return clean(img.alt);
    return clean(el.getAttribute("title") || el.getAttribute("value") || el.getAttribute("alt"));
  };
  const roleOf = el => {
    const explicit = clean(el.getAttribute("role")).split(" ")[0];
    if (explicit) return explicit;
    if (el.tagName === "INPUT") return ["checkbox", "radio"].includes(el.type) ? el.type : "button";
    return TAG_ROLE[el.tagName] || "generico";
  };
  const submitsForm = el => {
    const form = el.form || el.closest("form");
    if (!form) return false;
    // <form method="dialog"> non invia nulla: chiude la finestra <dialog> che lo contiene.
    const method = (el.getAttribute("formmethod") || form.getAttribute("method") || "").toLowerCase();
    if (method === "dialog") return false;
    if (el.tagName === "BUTTON") return (el.getAttribute("type") || "submit").toLowerCase() !== "button";
    if (el.tagName === "INPUT") return ["submit", "image", "reset"].includes(el.type);
    return false;
  };
  const excludedBy = el => {
    for (const sel of cfg.exclude) if (el.closest(sel)) return sel;
    return null;
  };
  const containerTexts = new Map();
  const containerHash = el => {
    const container = el.closest(CONTAINERS) || document.body;
    if (!containerTexts.has(container)) containerTexts.set(container, hash(clean(container.innerText).slice(0, 5000)));
    return containerTexts.get(container);
  };
  const items = [];
  const seen = new Set();
  const push = (el, kind) => {
    if (seen.has(el)) return;
    seen.add(el);
    if (!visible(el)) return;
    if (el.disabled || el.getAttribute("aria-disabled") === "true") return;
    const html = el.outerHTML.replace(/\sdata-a11y-esplora="[^"]*"/g, "").slice(0, 2000);
    const info = {
      role: roleOf(el), name: nameOf(el).slice(0, 120), tag: el.tagName.toLowerCase(), kind,
      href: el.tagName === "A" && el.hasAttribute("href") ? el.href : null,
      hrefAttr: el.tagName === "A" ? el.getAttribute("href") : null,
      toggles: el.hasAttribute("aria-expanded") || el.hasAttribute("aria-haspopup") || el.hasAttribute("aria-controls"),
      submitsForm: submitsForm(el), excludedBy: excludedBy(el),
      identity: hash(html) + ":" + containerHash(el),
      fresh: !el.__a11yVisto,
    };
    el.__a11yVisto = true;  // per riconoscere, dopo un clic, i comandi appena comparsi
    items.push({el, info});
  };
  for (const el of document.querySelectorAll(SEMANTIC)) push(el, "semantico");
  // Elementi cliccabili senza ruolo (cursore a mano): spesso sono proprio un problema di accessibilità.
  let pointer = 0;
  for (const el of document.body.querySelectorAll("*")) {
    if (pointer >= cfg.pointer) break;
    if (seen.has(el) || el.closest(SEMANTIC) || el.querySelector(SEMANTIC)) continue;
    if (getComputedStyle(el).cursor !== "pointer") continue;
    const parent = el.parentElement;
    if (parent && getComputedStyle(parent).cursor === "pointer") continue;
    if (!visible(el)) continue;
    push(el, "generico");
    pointer++;
  }
  const counts = {};
  for (const item of items) {
    const k = item.info.role + "|" + item.info.name;
    item.info.occurrence = counts[k] = (counts[k] ?? -1) + 1;
  }
  return items;
}
"""

_CANDIDATES_JS = "(cfg) => {" + _ENUMERATE_JS + " return enumerate(cfg).map(item => item.info); }"

_MARK_JS = (
    "([cfg, key]) => {"
    + _ENUMERATE_JS
    + """
  document.querySelectorAll("[data-a11y-esplora]").forEach(e => e.removeAttribute("data-a11y-esplora"));
  const found = enumerate(cfg).find(i =>
    i.info.role === key[0] && i.info.name === key[1] && i.info.occurrence === key[2]);
  if (!found) return false;
  found.el.setAttribute("data-a11y-esplora", "1");
  return true;
}"""
)

_UNMARK_JS = '() => document.querySelectorAll("[data-a11y-esplora]").forEach(e => e.removeAttribute("data-a11y-esplora"))'

# Impronta del contenuto visibile: un elemento per riga, con ruolo, stato ARIA e testo proprio.
# Confrontando le impronte prima e dopo un clic si capisce se è comparso contenuto nuovo.
_TOKENS_JS = r"""() => {
  const ATTRS = ["id", "role", "aria-label", "aria-expanded", "aria-pressed", "aria-checked",
    "aria-selected", "aria-current", "alt", "title", "href", "src"];
  const out = [];
  for (const el of document.body.querySelectorAll("*")) {
    if (el.tagName === "SCRIPT" || el.tagName === "STYLE") continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    if (getComputedStyle(el).visibility !== "visible") continue;
    let own = "";
    for (const n of el.childNodes) if (n.nodeType === 3) own += n.nodeValue;
    own = own.replace(/\s+/g, " ").trim().slice(0, 80);
    out.push(el.tagName + "|" + ATTRS.map(a => el.getAttribute(a) ?? "").join("|") + "|" +
      (el.checked ? "1" : "") + "|" + own);
  }
  return out;
}"""

# Stato salvato dal sito nel browser (preferenze, ultima scheda vista...). Si fotografa alla
# prima apertura di ogni origine e lo si ripristina a ogni riapertura, prima degli script della
# pagina: così un clic (per esempio "Tutto maiuscolo") non resta attivo negli stati successivi.
# I cookie non vengono toccati, per non perdere login e consenso.
_STORAGE_SNAPSHOT_JS = """() => {
  const read = store => { try { return Object.fromEntries(Object.entries(store)); } catch (e) { return null; } };
  return {origin: location.origin, local: read(localStorage), session: read(sessionStorage)};
}"""

_STORAGE_RESTORE_JS = """(snapshots => {
  const s = snapshots[location.origin];
  if (!s) return;
  for (const [name, values] of [["localStorage", s.local], ["sessionStorage", s.session]]) {
    if (!values) continue;
    try {
      const store = window[name];
      store.clear();
      for (const [k, v] of Object.entries(values)) store.setItem(k, v);
    } catch (e) {}
  }
})"""

_INVALID_SELECTORS_JS = """(selectors) => selectors.filter(s => {
  try { document.querySelector(s); return false; } catch (e) { return true; }
})"""


# ---------------------------------------------------------------------------
# Indirizzi e ambito
# ---------------------------------------------------------------------------


def is_route_fragment(fragment: str) -> bool:
    """True per i percorsi delle applicazioni a pagina singola (#/... o #!/...)."""
    return fragment.startswith(("/", "!/"))


def normalize_url(url: str) -> str | None:
    """URL confrontabile: senza frammento, tranne i percorsi #/...; None se non è http(s) o file."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https", "file"):
        return None
    fragment = parts.fragment if is_route_fragment(parts.fragment) else ""
    if fragment in ("/", "!/"):  # la radice dell'applicazione è la pagina stessa
        fragment = ""
    return urlunsplit((scheme, parts.netloc.lower(), parts.path or "/", parts.query, fragment))


def default_scope(url: str) -> str:
    """Cartella dell'indirizzo: https://sito.it/demo/index.html -> https://sito.it/demo/"""
    parts = urlsplit(normalize_url(url) or url)
    path = parts.path if parts.path.endswith("/") else parts.path.rsplit("/", 1)[0] + "/"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def in_scope(url: str, scope: list[str]) -> bool:
    return any(url.startswith(prefix) for prefix in scope)


def is_non_html(url: str) -> bool:
    return PurePosixPath(urlsplit(url).path).suffix.lower() in NON_HTML_SUFFIXES


# ---------------------------------------------------------------------------
# Comandi
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    """Un elemento visibile su cui si può cliccare (o un collegamento da seguire)."""

    role: str
    name: str
    occurrence: int
    tag: str
    kind: str
    href: str | None = None
    href_attr: str | None = None
    toggles: bool = False
    submits_form: bool = False
    excluded_by: str | None = None
    identity: str = ""
    fresh: bool = False

    @classmethod
    def from_js(cls, data: dict) -> "Candidate":
        return cls(
            role=data["role"],
            name=data["name"],
            occurrence=data["occurrence"],
            tag=data["tag"],
            kind=data["kind"],
            href=data.get("href"),
            href_attr=data.get("hrefAttr"),
            toggles=bool(data.get("toggles")),
            submits_form=bool(data.get("submitsForm")),
            excluded_by=data.get("excludedBy"),
            identity=f'{data["role"]}|{data["name"]}|{data.get("identity", "")}',
            fresh=bool(data.get("fresh")),
        )

    @property
    def key(self) -> list:
        return [self.role, self.name, self.occurrence]

    @property
    def label(self) -> str:
        if self.name:
            return self.name
        return f"[{self.role} senza nome n. {self.occurrence + 1}]"

    def classify(self) -> str:
        """'link' (pagina da visitare), 'action' (comando da cliccare) oppure 'ignore'."""
        if self.tag != "a" or self.href_attr is None:
            return "action"
        raw = self.href_attr.strip()
        if self.role in _ACTION_ROLES or self.toggles or raw in ("", "#") or raw.lower().startswith("javascript:"):
            return "action"
        if raw.startswith("#") and not is_route_fragment(raw[1:]):
            return "ignore"  # àncora nella stessa pagina (es. "vai al contenuto")
        return "link"


def _label(path: list[Candidate]) -> str:
    return " → ".join(c.label for c in path)


def _first_line(exc: BaseException) -> str:
    return (str(exc).splitlines() or [type(exc).__name__])[0][:300]


# ---------------------------------------------------------------------------
# Esplorazione
# ---------------------------------------------------------------------------


@dataclass
class ExploreConfig:
    scope: list[str] = field(default_factory=list)  # prefissi; vuoto = cartella di ogni indirizzo di partenza
    max_pages: int = 30
    max_states: int = 150
    max_actions: int = 300
    max_depth: int = 2  # clic consecutivi a partire dal caricamento della pagina
    exclude_selectors: list[str] = field(default_factory=list)
    pointer_candidates: int = 50  # elementi cliccabili senza ruolo da provare per stato

    def limits(self) -> dict:
        return {
            "max_pages": self.max_pages,
            "max_states": self.max_states,
            "max_actions": self.max_actions,
            "max_depth": self.max_depth,
        }


@dataclass
class ExplorationSummary:
    scope: list[str]
    limits: dict
    limit_reached: list[str] = field(default_factory=list)
    pages_checked: int = 0
    states_checked: int = 0
    actions_tried: int = 0
    pages_not_checked: list[dict] = field(default_factory=list)
    non_html_links: list[str] = field(default_factory=list)
    external_links: list[str] = field(default_factory=list)
    per_object: bool = False  # True: ogni oggetto esplorato a sé, con i propri limiti (ingresso da Excel)

    def reach(self, limit: str) -> None:
        if limit not in self.limit_reached:
            self.limit_reached.append(limit)

    def to_dict(self) -> dict:
        return asdict(self)


def merge_summaries(summaries: list[ExplorationSummary], config: ExploreConfig) -> ExplorationSummary:
    """Riepilogo unico delle esplorazioni dei singoli oggetti (i limiti valgono per oggetto)."""
    merged = ExplorationSummary(scope=[], limits=config.limits(), per_object=True)
    for s in summaries:
        for limit in s.limit_reached:
            merged.reach(limit)
        merged.pages_checked += s.pages_checked
        merged.states_checked += s.states_checked
        merged.actions_tried += s.actions_tried
        merged.pages_not_checked.extend(s.pages_not_checked)
        for name in ("scope", "non_html_links", "external_links"):
            items = getattr(merged, name)
            for item in getattr(s, name):
                if item not in items:
                    items.append(item)
    return merged


def explore_site(
    session: "BrowserSession",
    start_urls: list[str],
    engines: list["Engine"],
    config: ExploreConfig | None = None,
    progress: Callable[[str], None] | None = None,
    plan: "WidthPlan | None" = None,
    measures: "list[Measure] | tuple" = (),
) -> tuple[list[PageResult], ExplorationSummary]:
    """Esplora i siti a partire dagli indirizzi indicati e controlla ogni pagina e stato trovati.

    Gli stati si esplorano alla larghezza di base del ``plan``; alle altre larghezze ogni pagina
    trovata si controlla nello stato iniziale (§4).
    """
    config = config or ExploreConfig()
    _validate_selectors(session, config.exclude_selectors)
    scope = [normalize_url(p) or p for p in config.scope] or list(dict.fromkeys(default_scope(u) for u in start_urls))
    summary = ExplorationSummary(scope=scope, limits=config.limits())
    explorer = _Explorer(session, engines, config, scope, summary, progress, plan or default_plan(session), measures)
    for url in start_urls:
        explorer.add_link(url, start=True)
    return explorer.run(), summary


def _validate_selectors(session: "BrowserSession", selectors: list[str]) -> None:
    if not selectors:
        return
    page = session.blank_page()
    try:
        invalid = page.evaluate(_INVALID_SELECTORS_JS, list(selectors))
    finally:
        page.close()
    if invalid:
        raise ValueError(f"Selettori CSS non validi in --non-cliccare: {', '.join(invalid)}")


class _Explorer:
    def __init__(
        self,
        session: "BrowserSession",
        engines: list["Engine"],
        config: ExploreConfig,
        scope: list[str],
        summary: ExplorationSummary,
        progress: Callable[[str], None] | None,
        plan: "WidthPlan",
        measures: "list[Measure] | tuple" = (),
    ) -> None:
        self.session = session
        self.engines = engines
        self.plan = plan
        self.measures = list(measures)
        self.config = config
        self.scope = scope
        self.summary = summary
        self.progress = progress
        self.queue: deque[str] = deque()
        self.known: set[str] = set()
        self.tried: dict[str, str] = {}  # identità del comando -> pagina in cui è stato provato
        self.checked_changes: set[str] = set()  # impronte del contenuto comparso già controllato
        self.page: Page | None = None
        self.settle_ms = session.options.settle_ms
        self.js_config = {"exclude": list(config.exclude_selectors), "pointer": config.pointer_candidates}
        self.storage: dict[str, dict] = {}  # origine -> stato del browser alla prima apertura
        # Secondi dal caricamento in cui ogni comando è stato cliccato la prima volta (per id del
        # comando): ripetendo i clic si rispettano gli stessi tempi, perché molte pagine cambiano
        # da sole nei primi secondi (animazioni iniziali) e lo stato raggiunto dipende dal momento.
        self.click_at: dict[int, tuple[Candidate, float]] = {}  # il comando resta referenziato: id stabile
        self.opened_at = 0.0

    # --- pagine -------------------------------------------------------------

    def add_link(self, url: str | None, start: bool = False) -> None:
        normalized = normalize_url(url or "")
        if normalized is None:
            return  # mailto:, tel:, javascript:...
        # Un indirizzo di partenza si apre comunque: explore_page riconosce il file non HTML dal
        # tipo di contenuto e ne registra la risposta (stato HTTP, tipo, dimensione).
        if is_non_html(normalized) and not start:
            if normalized not in self.summary.non_html_links:
                self.summary.non_html_links.append(normalized)
            return
        if not start and not in_scope(normalized, self.scope):
            if normalized not in self.summary.external_links:
                self.summary.external_links.append(normalized)
            return
        if normalized not in self.known:
            self.known.add(normalized)
            self.queue.append(normalized)

    def run(self) -> list[PageResult]:
        results = []
        try:
            while self.queue:
                url = self.queue.popleft()
                reason = self._page_limit()
                if reason:
                    self.summary.pages_not_checked.append({"url": url, "reason": reason})
                    continue
                self.summary.pages_checked += 1
                if self.progress:
                    self.progress(f"[pagina {self.summary.pages_checked}] {url}")
                result = self.explore_page(url)
                results.append(result)
                if self.progress and result.non_html:
                    self.progress(f"    file non HTML ({result.response.content_type}): nessun controllo")
                elif self.progress and not result.error:
                    self.progress(f"    stati controllati: {len(result.states)} · comandi: {len(result.steps)}")
        finally:
            self._close()
        return results

    def _page_limit(self) -> str | None:
        if self.summary.states_checked >= self.config.max_states:
            self.summary.reach("stati")
            return "limite di stati raggiunto"
        if self.summary.pages_checked >= self.config.max_pages:
            self.summary.reach("pagine")
            return "limite di pagine raggiunto"
        return None

    def _action_limit(self) -> str | None:
        if self.summary.states_checked >= self.config.max_states:
            self.summary.reach("stati")
            return "limite di stati raggiunto"
        if self.summary.actions_tried >= self.config.max_actions:
            self.summary.reach("azioni")
            return "limite di azioni raggiunto"
        return None

    # --- una pagina ---------------------------------------------------------

    def explore_page(self, url: str) -> PageResult:
        result = PageResult(url=url)
        self.click_at.clear()
        try:
            self._open(url)
        except NotHtml as exc:  # riconosciuto dal tipo di contenuto, non dall'estensione
            result.non_html = True
            result.response = exc.info
            if url not in self.summary.non_html_links:
                self.summary.non_html_links.append(url)
            return result
        except Exception as exc:
            result.unreachable = True
            result.response = getattr(exc, "info", None)
            result.error = f"pagina non raggiungibile: {_first_line(exc)}"
            return result
        result.response = self.session.last_response
        result.widths.append(self.plan.base.name)
        try:
            self.known.add(normalize_url(self.page.url) or url)  # eventuale reindirizzamento
            kept = self._scan(result, INITIAL_STATE)
            actions = self._triage(self._candidates(), url, result, [])
        except Exception as exc:  # una pagina che non si apre non deve fermare le altre
            result.error = f"{type(exc).__name__}: {_first_line(exc)}"
            return result

        frontier: deque[tuple[list[Candidate], list[Candidate]]] = deque([([], actions)])
        # Stato in cui si trova la pagina (clic dal caricamento); None se non è noto.
        current: list[Candidate] | None = [] if kept else None
        # Nella stessa pagina un comando con lo stesso ruolo e nome si prova una volta sola: per
        # esempio i segnaposti di una mappa che ricompaiono dopo ogni clic su una tappa.
        tried_here: dict[tuple[str, str], str] = {}
        while frontier:
            path, actions = frontier.popleft()
            for index, cand in enumerate(actions):
                label = _label([*path, cand])
                if path and (cand.role, cand.name) in tried_here:
                    result.steps.append(
                        ExplorationStep(label, StepOutcome.SAME_PAGE, tried_here[(cand.role, cand.name)])
                    )
                    continue
                limit = self._action_limit()
                if limit:
                    result.steps.append(ExplorationStep(label, StepOutcome.LIMIT, limit))
                    continue
                tried_here.setdefault((cand.role, cand.name), label)
                if current != path:
                    try:
                        self._restore(url, path)
                    except Exception as exc:
                        for rest in actions[index:]:
                            result.steps.append(
                                ExplorationStep(_label([*path, rest]), StepOutcome.NOT_REPRODUCIBLE, _first_line(exc))
                            )
                        current = None
                        break
                    current = path
                try:
                    current = self._try(url, result, path, cand, label, frontier)
                except Exception as exc:
                    result.steps.append(ExplorationStep(label, StepOutcome.ERROR, _first_line(exc)))
                    current = None
        # Le altre larghezze: la pagina si riapre (in una scheda a parte) nello stato iniziale.
        check_other_widths(self.session, url, self.engines, self.plan, result, self.measures, self._init_script())
        return result

    def _try(
        self,
        url: str,
        result: PageResult,
        path: list[Candidate],
        cand: Candidate,
        label: str,
        frontier: deque,
    ) -> list[Candidate] | None:
        """Clicca un comando, valuta cosa è cambiato e restituisce lo stato in cui resta la pagina."""
        self.summary.actions_tried += 1
        self.tried.setdefault(cand.identity, url)
        self.click_at[id(cand)] = (cand, time.monotonic() - self.opened_at)
        before_url = normalize_url(self.page.url)
        before = self._tokens()
        pages_before = list(self.page.context.pages)

        note = self._click(cand)
        if note is None:
            result.steps.append(ExplorationStep(label, StepOutcome.NOT_CLICKABLE))
            return path

        def step(outcome: StepOutcome, detail: str = "") -> None:
            result.steps.append(ExplorationStep(label, outcome, "; ".join(d for d in (detail, note) if d)))

        popups = self._close_popups(pages_before)
        after_url = normalize_url(self.page.url)
        if after_url != before_url:
            self.add_link(self.page.url)
            where = after_url or self.page.url
            if after_url and not in_scope(after_url, self.scope):
                where += " (fuori dall'ambito)"
            step(StepOutcome.NAVIGATES, where)
            return None

        after_candidates = self._candidates()
        for c in after_candidates:
            if c.classify() == "link":
                self.add_link(c.href)
        after = self._tokens()
        state = [*path, cand] if after != before else path
        new_content = Counter(after) - Counter(before)

        if not new_content:
            if popups:
                step(StepOutcome.NAVIGATES, "nuova finestra: " + ", ".join(popups))
            else:
                step(StepOutcome.NO_CHANGE)
            return state
        fingerprint = hashlib.sha1("\n".join(sorted(new_content.elements())).encode("utf-8")).hexdigest()
        if fingerprint in self.checked_changes:
            step(StepOutcome.DUPLICATE)
            return state
        if self.summary.states_checked >= self.config.max_states:
            self.summary.reach("stati")
            step(StepOutcome.LIMIT, "limite di stati raggiunto")
            return state
        self.checked_changes.add(fingerprint)
        kept = self._scan(result, label)
        step(StepOutcome.CHECKED)

        if len(path) + 1 < self.config.max_depth:
            fresh = [c for c in after_candidates if c.fresh]
            new_actions = self._triage(fresh, url, result, [*path, cand])
            if new_actions:
                frontier.append(([*path, cand], new_actions))
        return state if kept else None

    def _triage(self, candidates: list[Candidate], url: str, result: PageResult, path: list[Candidate]) -> list[Candidate]:
        """Separa collegamenti (da visitare), comandi da provare e comandi da saltare."""
        actions = []
        for cand in candidates:
            kind = cand.classify()
            if kind == "link":
                self.add_link(cand.href)
                continue
            if kind == "ignore":
                continue
            label = _label([*path, cand])
            if cand.excluded_by:
                result.steps.append(ExplorationStep(label, StepOutcome.EXCLUDED, f"selettore {cand.excluded_by}"))
            elif cand.submits_form:
                result.steps.append(ExplorationStep(label, StepOutcome.EXCLUDED, "invierebbe un modulo"))
            elif RISKY_NAMES.search(cand.name):
                result.steps.append(ExplorationStep(label, StepOutcome.EXCLUDED, "nome a rischio"))
            elif self.tried.get(cand.identity, url) != url:
                result.steps.append(ExplorationStep(label, StepOutcome.ELSEWHERE, self.tried[cand.identity]))
            else:
                actions.append(cand)
        return actions

    # --- browser ------------------------------------------------------------

    def _open(self, url: str) -> None:
        """Apre la pagina con lo stato del browser (localStorage, sessionStorage) di partenza."""
        self._close()
        init_script = self._init_script()
        self.opened_at = time.monotonic()
        self.page = self.session.open(url, init_script, viewport=self.plan.base.size, setup=page_hooks(self.measures))
        try:
            snapshot = self.page.evaluate(_STORAGE_SNAPSHOT_JS)
        except Exception:  # documento non HTML, pagina che cambia indirizzo...
            return
        self.storage.setdefault(snapshot["origin"], {"local": snapshot["local"], "session": snapshot["session"]})

    def _init_script(self) -> str | None:
        """Script che ripristina lo stato del browser di partenza (vedi _STORAGE_RESTORE_JS)."""
        return f"{_STORAGE_RESTORE_JS}({json.dumps(self.storage)})" if self.storage else None

    def _close(self) -> None:
        if self.page is not None:
            try:
                self.page.close()
            except Exception:
                pass
            self.page = None

    def _restore(self, url: str, path: list[Candidate]) -> None:
        """Riapre la pagina e ripete i clic per tornare allo stato indicato."""
        self._open(url)
        for cand in path:
            _, first_click = self.click_at.get(id(cand), (cand, 0.0))
            wait_s = first_click - (time.monotonic() - self.opened_at)
            if wait_s > 0:
                self.page.wait_for_timeout(min(wait_s, MAX_REPLAY_WAIT_S) * 1000)
            if self._click(cand) is None:
                raise RuntimeError(f"comando non ritrovato ripetendo i clic: {cand.label}")

    def _scan(self, result: PageResult, state: str) -> bool:
        """Controlla lo stato attuale. Restituisce False se dopo il controllo la pagina è cambiata.

        Succede con i motori che cambiano la dimensione della finestra (``resizes_page``): un menu
        che si chiude quando la finestra si stringe, per esempio. E con le misure che agiscono
        sulla pagina (``changes_page``): U5 preme Esc per chiudere la finestra aperta. Il comando
        successivo allora riapre la pagina e ripete i clic invece di partire da uno stato sbagliato.
        """
        self.summary.states_checked += 1
        changes = any(getattr(e, "resizes_page", False) for e in self.engines) or any(
            getattr(m, "changes_page", False) for m in self.measures
        )
        if not changes:
            scan_state(self.page, result.url, self.engines, state, result, self.plan, self.measures, exploring=True)
            return True
        before = self._tokens()
        scan_state(self.page, result.url, self.engines, state, result, self.plan, self.measures, exploring=True)
        try:
            return self._tokens() == before
        except Exception:
            return False

    def _candidates(self) -> list[Candidate]:
        return [Candidate.from_js(d) for d in self.page.evaluate(_CANDIDATES_JS, self.js_config)]

    def _tokens(self) -> list[str]:
        return self.page.evaluate(_TOKENS_JS)

    def _click(self, cand: Candidate) -> str | None:
        """Clicca il comando. Restituisce None se non è stato possibile, altrimenti una nota (anche vuota)."""
        # Dopo una riapertura il comando può essere nascosto per un po' (per esempio i segnaposti
        # di una mappa durante l'animazione): si riprova per qualche secondo prima di rinunciare.
        deadline = time.monotonic() + MARK_WAIT_MS / 1000
        while not self.page.evaluate(_MARK_JS, [self.js_config, cand.key]):
            if time.monotonic() >= deadline:
                return None
            self.page.wait_for_timeout(MARK_RETRY_MS)
        target = self.page.locator('[data-a11y-esplora="1"]').first
        note = ""
        try:
            target.click(timeout=CLICK_TIMEOUT_MS)
        except Exception as exc:
            # Elementi che non stanno mai fermi (segnaposti su mappe animate): Playwright aspetta
            # che siano immobili. Si invia direttamente l'evento click, come farebbe l'attivazione
            # da tastiera. Gli elementi coperti da altro restano invece "non cliccabili".
            if "not stable" not in str(exc):
                self._unmark()
                return None
            try:
                target.dispatch_event("click")
            except Exception:
                self._unmark()
                return None
            note = "clic simulato: l'elemento è sempre in movimento"
        self._unmark()
        self.page.wait_for_timeout(self.settle_ms)
        return note

    def _unmark(self) -> None:
        try:
            self.page.evaluate(_UNMARK_JS)
        except Exception:  # la pagina può aver cambiato indirizzo
            pass

    def _close_popups(self, pages_before: list) -> list[str]:
        """Chiude le finestre aperte dal clic e mette in coda i loro indirizzi."""
        urls = []
        for other in self.page.context.pages:
            if other is self.page or other in pages_before:
                continue
            try:
                other.wait_for_load_state("domcontentloaded", timeout=3_000)
            except Exception:
                pass
            urls.append(other.url)
            self.add_link(other.url)
            other.close()
        return urls
