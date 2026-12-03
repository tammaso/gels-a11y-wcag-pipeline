"""Misure di responsività, usabilità e tecnologia (docs/catena.md, §5 e §6).

Una misura non è un errore WCAG: è un'indicazione per il restyling. Le definizioni (nome,
categoria, larghezze, unità, soglia, criterio WCAG collegato) stanno in ``data/misure.yaml``,
così le soglie si cambiano senza toccare il codice. Il modo di misurare sta nelle classi
registrate in ``IMPLEMENTATIONS`` (dal punto 3 del §9).

Ogni risultato (``Measurement``) ha lo stesso formato nel dettaglio degli oggetti e in
``misure.csv``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import yaml

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from a11y_pipeline.widths import Width

# Categorie e fonti
CATEGORIES = ("responsivita", "usabilita", "tecnologia", "modello")
FONTE_WCAG = "wcag"  # errori del catalogo WCAG
FONTE_MISURA = "misura"  # tutto il resto

# Esiti
OK = "ok"
OLTRE_SOGLIA = "oltre_soglia"
DA_VERIFICARE = "da_verificare"  # serve un occhio umano
INDIZIO = "indizio"  # solo tecnologia: segnale tecnico, non giudizio
NON_MISURABILE = "non_misurabile"  # con il motivo in dettaglio["motivo"]
ESITI = (OK, OLTRE_SOGLIA, DA_VERIFICARE, INDIZIO, NON_MISURABILE)

# Larghezze di una misura
ALL_WIDTHS = "tutte"
ONCE = "una_volta"  # una sola volta, alla larghezza di base e nel primo stato (es. meta viewport)
BASE = "base"  # alla larghezza di base, in ogni stato (es. risorse mancanti, errori di script)

MAX_ELEMENTS = 10  # selettori al massimo in "elementi", i più rilevanti

_THRESHOLD = re.compile(r"^\s*(<=|>=|<|>|==)\s*(-?\d+(?:[.,]\d+)?)\s*$")
_RANGE = re.compile(r"^\s*(-?\d+(?:[.,]\d+)?)\s*[-–]\s*(-?\d+(?:[.,]\d+)?)\s*$")


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def evaluate_threshold(threshold: str | None, value: Any) -> str | None:
    """``ok`` o ``oltre_soglia`` per una soglia semplice ("<= 2", ">= 16", "45-90").

    None se la soglia manca o non è di questo tipo: allora l'esito lo decide la misura.
    """
    if threshold is None or not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    match = _THRESHOLD.match(threshold)
    if match:
        op, limit = match.group(1), _number(match.group(2))
        passed = {
            "<=": value <= limit,
            "<": value < limit,
            ">=": value >= limit,
            ">": value > limit,
            "==": value == limit,
        }[op]
        return OK if passed else OLTRE_SOGLIA
    match = _RANGE.match(threshold)
    if match:
        low, high = _number(match.group(1)), _number(match.group(2))
        return OK if low <= value <= high else OLTRE_SOGLIA
    return None


@dataclass(frozen=True)
class MeasureSpec:
    """Definizione di una misura, da ``data/misure.yaml``."""

    id: str
    nome: str
    categoria: str
    descrizione: str = ""
    metodo: str = ""
    larghezze: tuple[str, ...] | str = ALL_WIDTHS  # "tutte", "una_volta", "base" o un elenco di nomi
    unita: str | None = None
    soglia: str | None = None
    wcag: str | None = None
    errore_wcag_a: tuple[str, ...] = ()  # larghezze a cui oltre soglia è anche un errore WCAG (es. R1 a 320)

    @classmethod
    def from_dict(cls, data: dict) -> "MeasureSpec":
        widths = data.get("larghezze", ALL_WIDTHS)
        if isinstance(widths, (list, tuple)):
            widths = tuple(str(w) for w in widths)
        elif widths not in (ALL_WIDTHS, ONCE, BASE):
            raise ValueError(f"misura {data.get('id')}: larghezze deve essere {ALL_WIDTHS}, {ONCE}, {BASE} o un elenco")
        if data.get("categoria") not in CATEGORIES:
            raise ValueError(f"misura {data.get('id')}: categoria sconosciuta {data.get('categoria')!r}")
        soglia = data.get("soglia")
        wcag = data.get("wcag")
        errore_wcag_a = tuple(str(w) for w in data.get("errore_wcag_a") or ())
        if errore_wcag_a and wcag is None:
            raise ValueError(f"misura {data.get('id')}: errore_wcag_a senza il criterio wcag")
        return cls(
            id=str(data["id"]),
            nome=str(data["nome"]),
            categoria=data["categoria"],
            descrizione=str(data.get("descrizione", "")).strip(),
            metodo=str(data.get("metodo", "")).strip(),
            larghezze=widths,
            unita=data.get("unita"),
            soglia=None if soglia is None else str(soglia),
            wcag=None if wcag is None else str(wcag),
            errore_wcag_a=errore_wcag_a,
        )

    @property
    def once(self) -> bool:
        return self.larghezze == ONCE

    def applies_to(self, width: "Width", base: "Width") -> bool:
        """True se la misura si esegue a questa larghezza."""
        if self.larghezze in (ONCE, BASE):
            return width == base
        if self.larghezze == ALL_WIDTHS:
            return True
        return width.name in self.larghezze

    def runs_at(self, width: "Width", base: "Width", first_state: bool) -> bool:
        """True se la misura si esegue a questa larghezza e in questo stato."""
        return self.applies_to(width, base) and (first_state or not self.once)

    def wcag_error_at(self, width: "Width") -> bool:
        """True se a questa larghezza un valore oltre soglia è anche un errore del catalogo WCAG."""
        return width.name in self.errore_wcag_a

    def result(
        self,
        *,
        page_url: str,
        larghezza: str,
        stato: str,
        valore: Any,
        esito: str | None = None,
        elementi: list[str] | None = None,
        dettaglio: dict | None = None,
        fonte: str = FONTE_MISURA,
    ) -> "Measurement":
        """Risultato della misura. Senza ``esito`` lo decide la soglia (se è semplice)."""
        if esito is None:
            esito = evaluate_threshold(self.soglia, valore)
        if esito is None:
            raise ValueError(f"misura {self.id}: esito non indicato e soglia non valutabile ({self.soglia!r})")
        return Measurement(
            id=self.id,
            nome=self.nome,
            categoria=self.categoria,
            fonte=fonte,
            page_url=page_url,
            larghezza=larghezza,
            stato=stato,
            valore=valore,
            unita=self.unita,
            soglia=self.soglia,
            esito=esito,
            wcag=self.wcag,
            elementi=list(elementi or [])[:MAX_ELEMENTS],
            dettaglio=dict(dettaglio or {}),
        )

    def not_measurable(self, *, page_url: str, larghezza: str, stato: str, motivo: str) -> "Measurement":
        return self.result(
            page_url=page_url, larghezza=larghezza, stato=stato, valore=None, esito=NON_MISURABILE,
            dettaglio={"motivo": motivo},
        )


@dataclass(frozen=True)
class Measurement:
    """Una misura su una pagina, a una larghezza, in uno stato."""

    id: str
    nome: str
    categoria: str
    fonte: str
    page_url: str  # pagina misurata (con l'esplorazione un oggetto può averne più di una)
    larghezza: str
    stato: str
    valore: Any
    unita: str | None
    soglia: str | None
    esito: str
    wcag: str | None
    elementi: list[str] = field(default_factory=list)
    dettaglio: dict = field(default_factory=dict)

    FIELDS = (
        "id", "nome", "categoria", "fonte", "pagina", "larghezza", "stato", "valore", "unita",
        "soglia", "esito", "wcag", "elementi", "dettaglio",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "nome": self.nome,
            "categoria": self.categoria,
            "fonte": self.fonte,
            "pagina": self.page_url,
            "larghezza": self.larghezza,
            "stato": self.stato,
            "valore": self.valore,
            "unita": self.unita,
            "soglia": self.soglia,
            "esito": self.esito,
            "wcag": self.wcag,
            "elementi": list(self.elementi),
            "dettaglio": dict(self.dettaglio),
        }

    @property
    def tag(self) -> str:
        """Identificativo con la larghezza, come nel riepilogo: "R1@320"."""
        return f"{self.id}@{self.larghezza}"


class Measure(Protocol):
    """Una o più misure eseguite insieme su una pagina aperta (per esempio R1, R2 e R3, che
    guardano gli stessi elementi).

    La classe si costruisce con le definizioni (``specs``) delle misure che esegue. ``run``
    riceve quelle da eseguire adesso (``runs_at``) e restituisce le misure (``Measurement``) e,
    se una misura è anche un controllo del catalogo WCAG a quella larghezza (``errore_wcag_a``),
    gli errori WCAG (``Finding``).

    Facoltativi:

    - ``attach(page)``, chiamato su ogni pagina nuova prima del caricamento, per ascoltare gli
      eventi (risposte, errori di script) fin dall'inizio;
    - ``exploration_only = True``: la misura gira solo negli stati dell'esplorazione automatica;
    - ``changes_page = True``: la misura agisce sulla pagina (U5 preme Esc), quindi gira dopo
      le altre e l'esplorazione controlla se lo stato è cambiato.
    """

    specs: list[MeasureSpec]

    def run(self, page: "Page", page_url: str, width: "Width", state: str, specs: list[MeasureSpec]) -> list:
        """Esegue le misure ``specs`` sulla pagina nello stato attuale, alla larghezza indicata."""
        ...


def runs_at(measure: Measure, width: "Width", base: "Width", first_state: bool) -> list[MeasureSpec]:
    """Misure del gruppo da eseguire a questa larghezza e in questo stato."""
    return [s for s in measure.specs if s.runs_at(width, base, first_state)]


def covered_criteria(measures: list[Measure], widths: list["Width"], base: "Width") -> set[str]:
    """Criteri WCAG controllati dalle misure (per esempio 1.4.10 se R1 si esegue a 320)."""
    return {
        s.wcag
        for m in measures
        for s in m.specs
        if s.wcag and any(s.wcag_error_at(w) and s.applies_to(w, base) for w in widths)
    }


# id della misura -> classe che la esegue. Una classe può eseguire più misure: viene costruita
# una volta sola con l'elenco delle loro MeasureSpec. Le classi si registrano nei moduli
# elencati in _IMPLEMENTATION_MODULES.
IMPLEMENTATIONS: dict[str, type] = {}
_IMPLEMENTATION_MODULES = (
    "a11y_pipeline.responsive",
    "a11y_pipeline.pointer",
    "a11y_pipeline.usability",
    "a11y_pipeline.technology",
)


def register(*ids: str):
    """Decoratore: ``@register("R1", "R2", "R3")`` sulla classe che esegue quelle misure."""

    def decorate(cls: type) -> type:
        for mid in ids:
            IMPLEMENTATIONS[mid] = cls
        return cls

    return decorate


def _catalog_text(path: str | Path | None) -> str:
    if path is not None:
        return Path(path).read_text(encoding="utf-8")
    return resources.files("a11y_pipeline").joinpath("data/misure.yaml").read_text(encoding="utf-8")


def load_specs(path: str | Path | None = None) -> dict[str, MeasureSpec]:
    """Definizioni delle misure, per id (per default ``data/misure.yaml`` del pacchetto)."""
    if path is None:
        return dict(_default_specs())
    return _parse_specs(_catalog_text(path))


@lru_cache(maxsize=1)
def _default_specs() -> tuple[tuple[str, MeasureSpec], ...]:
    return tuple(_parse_specs(_catalog_text(None)).items())


def _parse_specs(text: str) -> dict[str, MeasureSpec]:
    data = yaml.safe_load(text) or {}
    specs: dict[str, MeasureSpec] = {}
    for item in data.get("misure") or []:
        spec = MeasureSpec.from_dict(item)
        if spec.id in specs:
            raise ValueError(f"misura {spec.id} definita due volte")
        specs[spec.id] = spec
    return specs


def active_measures(specs: dict[str, MeasureSpec] | None = None) -> list[Measure]:
    """Misure eseguibili: quelle del catalogo che hanno un'implementazione, raggruppate per classe."""
    import importlib

    for module in _IMPLEMENTATION_MODULES:
        importlib.import_module(module)
    specs = load_specs() if specs is None else specs
    groups: dict[type, list[MeasureSpec]] = {}
    for mid, spec in specs.items():
        if mid in IMPLEMENTATIONS:
            groups.setdefault(IMPLEMENTATIONS[mid], []).append(spec)
    return [cls(group) for cls, group in groups.items()]
