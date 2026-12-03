"""Sessione del browser (Playwright): apre le pagine come le vedrebbe un utente."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from types import TracebackType
from typing import Callable, Sequence

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, Response, sync_playwright

from a11y_pipeline.models import ResponseInfo

PROBE_TIMEOUT_MS = 15_000


class PageNotOpened(Exception):
    """La pagina non si apre: errore di rete, tempo scaduto o risposta HTTP 4xx/5xx."""

    def __init__(self, message: str, info: ResponseInfo | None = None) -> None:
        super().__init__(message)
        self.info = info


class NotHtml(Exception):
    """L'indirizzo è un file che non è una pagina HTML (video, audio, PDF, immagine...)."""

    def __init__(self, info: ResponseInfo) -> None:
        super().__init__(f"file non HTML ({info.content_type or 'tipo sconosciuto'})")
        self.info = info


def _mime(headers: dict[str, str]) -> str | None:
    value = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    return value or None


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _response_info(response: Response | None, final_url: str) -> ResponseInfo:
    if response is None:  # file locale o pagina già aperta
        return ResponseInfo(final_url=final_url)
    headers = response.headers
    info = ResponseInfo(
        final_url=final_url,
        http_status=response.status,
        content_type=_mime(headers),
        size_bytes=_int(headers.get("content-length")),
    )
    if info.is_html:  # solo per le pagine: il corpo di un video in riproduzione non finisce mai di arrivare
        try:
            info = replace(info, size_bytes=len(response.body()))
        except Exception:  # corpo non disponibile (reindirizzamento...)
            pass
    return info


@dataclass
class BrowserOptions:
    viewport: tuple[int, int] = (1280, 800)
    channel: str | None = None  # es. "chrome" per usare Google Chrome installato
    headless: bool = True
    storage_state: str | None = None  # sessione salvata (login) da riusare
    settle_ms: int = 500  # attesa dopo il caricamento, per gli script della pagina
    timeout_ms: int = 30_000
    clicks: list[str] = field(default_factory=list)  # selettori da cliccare prima del controllo


def parse_viewport(value: str) -> tuple[int, int]:
    width, _, height = value.lower().partition("x")
    return int(width), int(height)


class BrowserSession:
    """Usare come context manager: ``with BrowserSession(opts) as session: ...``."""

    def __init__(self, options: BrowserOptions | None = None) -> None:
        self.options = options or BrowserOptions()
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._probes: dict[str, ResponseInfo | None] = {}
        self.last_response: ResponseInfo | None = None  # risposta principale dell'ultima pagina aperta

    def __enter__(self) -> "BrowserSession":
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            channel=self.options.channel,
            headless=self.options.headless,
            # Audio e video possono partire da soli anche con l'audio attivo, come per chi ha già
            # visitato il sito: altrimenti l'avvio automatico (U3) non si vedrebbe mai.
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        width, height = self.options.viewport
        self._context = self._browser.new_context(
            viewport={"width": width, "height": height},
            # Permette di iniettare il motore anche nelle pagine con Content-Security-Policy.
            bypass_csp=True,
            storage_state=self.options.storage_state,
        )
        self._context.set_default_timeout(self.options.timeout_ms)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._context:
            self._context.close()
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    def blank_page(self) -> Page:
        """Pagina vuota, senza attese né clic: utile per controlli preliminari."""
        assert self._context is not None, "Usare BrowserSession come context manager"
        return self._context.new_page()

    def probe(self, url: str) -> ResponseInfo | None:
        """Richiesta HEAD (una volta per indirizzo): tipo di contenuto, stato e dimensione.

        Serve a riconoscere i file non HTML senza aprirli nel browser (un video può pesare
        centinaia di MB, un PDF fa partire un download). None se il server non risponde alla
        richiesta HEAD o se l'indirizzo non è http(s): decide allora la risposta del browser.
        """
        assert self._context is not None, "Usare BrowserSession come context manager"
        if not url.startswith(("http://", "https://")):
            return None
        if url not in self._probes:
            info = None
            try:
                response = self._context.request.head(url, timeout=PROBE_TIMEOUT_MS)
                try:
                    if response.status < 400:
                        info = ResponseInfo(
                            final_url=response.url,
                            http_status=response.status,
                            content_type=_mime(response.headers),
                            size_bytes=_int(response.headers.get("content-length")),
                        )
                finally:
                    response.dispose()
            except Exception:
                info = None
            self._probes[url] = info
        return self._probes[url]

    def open(
        self,
        url: str,
        init_script: str | None = None,
        viewport: tuple[int, int] | None = None,
        setup: Sequence[Callable[[Page], None]] = (),
    ) -> Page:
        """Apre la pagina, attende il caricamento e chiude banner/popup indicati nelle opzioni.

        ``init_script`` viene eseguito in ogni documento della pagina prima dei suoi script.
        ``viewport``: dimensione della finestra già al caricamento (per default quella delle
        opzioni), perché molti script leggono la larghezza solo all'avvio.
        ``setup``: funzioni chiamate sulla pagina nuova prima del caricamento (per esempio per
        ascoltare risposte ed errori di script fin dall'inizio).
        Solleva ``NotHtml`` per i file che non sono pagine HTML e ``PageNotOpened`` se la pagina
        non si apre o risponde con un errore HTTP. La risposta principale resta in ``last_response``.
        """
        assert self._context is not None, "Usare BrowserSession come context manager"
        self.last_response = None
        probe = self.probe(url)
        if probe is not None and not probe.is_html:
            self.last_response = probe
            raise NotHtml(probe)
        page = self._context.new_page()
        if viewport is not None and tuple(viewport) != tuple(self.options.viewport):
            page.set_viewport_size({"width": viewport[0], "height": viewport[1]})
        for hook in setup:
            hook(page)
        if init_script:
            page.add_init_script(init_script)
        navigations: list[Response] = []  # risposte del documento principale, anche se diventa un download

        def on_response(r: Response) -> None:
            try:
                if r.request.is_navigation_request() and r.frame == page.main_frame:
                    navigations.append(r)
            except Exception:
                pass

        page.on("response", on_response)
        try:
            response = page.goto(url, wait_until="load")
            page.remove_listener("response", on_response)
        except Exception as exc:
            final = navigations[-1] if navigations else None
            info = _response_info(final, final.url) if final else probe
            page.close()
            if info is not None and not info.is_html:  # il server ha mandato un file da scaricare
                self.last_response = info
                raise NotHtml(info) from exc
            self.last_response = info
            raise PageNotOpened((str(exc).splitlines() or [type(exc).__name__])[0][:300], info) from exc
        info = _response_info(response, page.url)
        self.last_response = info
        if not info.is_html:
            page.close()
            raise NotHtml(info)
        if info.http_status is not None and info.http_status >= 400:
            page.close()
            raise PageNotOpened(f"risposta HTTP {info.http_status}", info)
        if self.options.settle_ms:
            page.wait_for_timeout(self.options.settle_ms)
        for selector in self.options.clicks:
            locator = page.locator(selector).first
            try:
                locator.click(timeout=2_000)
            except Exception:  # il banner può non esserci: non è un errore
                continue
            page.wait_for_timeout(200)
        return page
