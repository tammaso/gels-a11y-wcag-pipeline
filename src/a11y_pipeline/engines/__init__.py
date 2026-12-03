"""Motori di controllo.

Ogni motore implementa la stessa interfaccia (``Engine``), così aggiungerne uno nuovo
(per esempio IBM Equal Access) non richiede modifiche al resto della pipeline.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol
from urllib.parse import urlparse

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from a11y_pipeline.models import Finding


class Engine(Protocol):
    name: str

    @property
    def version(self) -> str | None: ...

    def scan(self, page: "Page", page_url: str, state: str) -> list["Finding"]:
        """Controlla la pagina nello stato attuale, in tutti i suoi frame."""
        ...

    # Facoltativi:
    #   covered_criteria() -> set[str]  criteri che il motore controlla davvero; senza
    #                                   nessun motore che lo copre, un criterio di fascia 1
    #                                   resta "verifica manuale necessaria" nel report
    #   pop_warnings() -> list[str]     avvisi da riportare nel report
    #   run_options() -> dict           opzioni da riportare nel report
    #   resizes_page = True             il motore cambia la dimensione della finestra


def origin(url: str) -> str | None:
    """Origine (schema + host) di un URL; None per about:blank/about:srcdoc."""
    parsed = urlparse(url)
    if parsed.scheme in ("about", "data", "blob", ""):
        return None
    if parsed.scheme == "file":
        return "file://"
    return f"{parsed.scheme}://{parsed.netloc}"


def is_third_party(frame_url: str, page_url: str) -> bool:
    """True se il frame ha un'origine diversa da quella della pagina (contenuto di terzi)."""
    frame_origin = origin(frame_url)
    return frame_origin is not None and frame_origin != origin(page_url)


def get_engine(name: str, **options) -> Engine:
    if name == "axe":
        from a11y_pipeline.engines.axe import AxeEngine

        return AxeEngine(**options)
    if name == "reflow":
        raise ValueError(
            "il motore reflow non c'è più: il criterio 1.4.10 lo controlla la misura R1 a 320 px. "
            "Usa --reflow (aggiunge la larghezza 320) oppure --larghezze"
        )
    raise ValueError(f"Motore sconosciuto: {name!r}. Disponibili: axe")
