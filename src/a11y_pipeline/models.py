"""Formato comune dei risultati, indipendente dal motore di controllo.

Gli esiti usano il vocabolario W3C EARL 1.0 (https://www.w3.org/TR/EARL10-Schema/):
la pipeline produce solo ``failed`` (errore rilevato) e ``cantTell`` (da verificare).
Non produce mai un esito di conformità.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from a11y_pipeline.measures import Measurement


class Outcome(str, Enum):
    """Esiti EARL usati dalla pipeline."""

    FAILED = "failed"
    CANT_TELL = "cantTell"


class ScStatus(str, Enum):
    """Stato di un criterio WCAG nel report riepilogativo."""

    ERRORS = "errori rilevati"
    TO_REVIEW = "da verificare"
    NO_ERRORS = "nessun errore rilevato"
    MANUAL_CHECK = "verifica manuale necessaria"
    NOT_AUTOMATABLE = "non verificabile in automatico"


@dataclass(frozen=True)
class Finding:
    """Un singolo problema rilevato su un elemento, riferito a un criterio WCAG."""

    page_url: str
    state: str
    frame_url: str
    third_party: bool
    engine: str
    engine_version: str
    rule_id: str
    outcome: Outcome
    sc: str
    selector: str
    html: str
    message: str
    help_url: str
    impact: str | None = None
    act_rule_ids: tuple[str, ...] = ()
    width: str | None = None  # larghezza della finestra (§4): "1280", "320"...; None se non nota

    def to_dict(self) -> dict:
        data = asdict(self)
        data["outcome"] = self.outcome.value
        data["act_rule_ids"] = list(self.act_rule_ids)
        return data


class StepOutcome(str, Enum):
    """Esito di un comando provato durante l'esplorazione automatica."""

    CHECKED = "controllato"
    NO_CHANGE = "nessun contenuto nuovo"
    DUPLICATE = "contenuto già controllato"
    ELSEWHERE = "già esplorato su un'altra pagina"
    SAME_PAGE = "già provato in un altro stato"
    NAVIGATES = "porta a un'altra pagina"
    EXCLUDED = "escluso"
    NOT_CLICKABLE = "non cliccabile"
    NOT_REPRODUCIBLE = "stato non riproducibile"
    LIMIT = "non provato: limite raggiunto"
    ERROR = "errore durante l'esplorazione"


@dataclass(frozen=True)
class ExplorationStep:
    """Un comando provato (o saltato) durante l'esplorazione, con la sequenza di clic per arrivarci."""

    path: str
    outcome: StepOutcome
    detail: str = ""

    def to_dict(self) -> dict:
        return {"path": self.path, "outcome": self.outcome.value, "detail": self.detail}


@dataclass(frozen=True)
class ResponseInfo:
    """Risposta principale di un indirizzo: dopo eventuali reindirizzamenti."""

    final_url: str
    http_status: int | None = None
    content_type: str | None = None  # solo il tipo, senza parametri (es. "text/html")
    size_bytes: int | None = None

    FIELDS = ("final_url", "http_status", "content_type", "dimensione_byte")  # chiavi di to_dict()

    @property
    def is_html(self) -> bool:
        """Senza Content-Type (file locali) la pagina si considera HTML."""
        return self.content_type is None or self.content_type in ("text/html", "application/xhtml+xml")

    def to_dict(self) -> dict:
        return {
            "final_url": self.final_url,
            "http_status": self.http_status,
            "content_type": self.content_type,
            "dimensione_byte": self.size_bytes,
        }


@dataclass
class PageResult:
    """Risultato del controllo di una pagina (tutti gli stati e tutti i frame)."""

    url: str
    states: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    steps: list[ExplorationStep] = field(default_factory=list)  # solo con l'esplorazione automatica
    response: ResponseInfo | None = None
    unreachable: bool = False  # la pagina non si è aperta (rete, HTTP 4xx/5xx)
    non_html: bool = False  # video, audio, PDF, immagini...: nessun controllo HTML
    input_ids: list[str] = field(default_factory=list)  # righe del file Excel a cui appartiene
    categoria: str | None = None
    widths: list[str] = field(default_factory=list)  # larghezze a cui è stata controllata (prima la base)
    measures: list["Measurement"] = field(default_factory=list)
    fingerprint: dict | None = None  # impronta del modello (docs/catena.md, §7), nel primo stato
