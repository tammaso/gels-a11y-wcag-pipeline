"""Misure di usabilità U1 e U2 (docs/catena.md, §6), dagli eventi della pagina.

- U1 ``risorse_mancanti``: risposte 4xx/5xx di immagini, script, fogli di stile, audio e video.
- U2 ``errori_script``: eccezioni JavaScript non gestite e messaggi di errore della console.

Gli eventi si ascoltano fin dall'apertura della pagina (``attach``, chiamato prima del
caricamento). A ogni controllo la misura riporta gli eventi nuovi: quelli arrivati dal controllo
precedente e mai visti prima su quella pagina a quella larghezza. Così, quando l'esplorazione
riapre la pagina per raggiungere un altro stato, gli errori del caricamento non si ripetono e
in ogni stato restano quelli causati dai comandi.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from a11y_pipeline.measures import MeasureSpec, register

if TYPE_CHECKING:
    from playwright.sync_api import ConsoleMessage, Page, Response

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
