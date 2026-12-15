"""Larghezze della finestra provate in un solo lancio (docs/catena.md, §4).

La pagina si esplora (stati, clic) alla larghezza di base, quella di ``--viewport``. A ogni
altra larghezza la pagina si riapre già della dimensione giusta, perché molti script leggono la
larghezza solo all'avvio: lì si controlla soltanto lo stato iniziale.

Una larghezza si apre solo se serve: se a quella larghezza non c'è niente da eseguire (né i
motori né una misura), si salta.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Nome, larghezza, altezza e motivo (§4). L'ordine è quello delle uscite.
NAMED: dict[str, tuple[int, int, str]] = {
    "320": (320, 640, "WCAG 1.4.10 Reflow"),
    "375": (375, 812, "telefono"),
    "768": (768, 1024, "tablet verticale"),
    "1024": (1024, 768, "tablet orizzontale, PC piccoli"),
    "1280": (1280, 800, "PC"),
    "1920": (1920, 1080, "LIM, proiettori, schermi grandi"),
    "812h": (812, 375, "telefono in orizzontale"),
}
ALL = "tutte"
DEFAULT_ENGINE_WIDTHS = ("1280", "320")  # axe per default solo qui, per non moltiplicare i tempi


@dataclass(frozen=True)
class Width:
    name: str  # "320", "812h" oppure "1366x768" per una dimensione non in tabella
    width: int
    height: int

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    @property
    def label(self) -> str:
        return f"{self.width}×{self.height}"


def width_for(size: tuple[int, int]) -> Width:
    """Larghezza con il nome della tabella se la dimensione corrisponde, altrimenti "LxA"."""
    for name, (w, h, _) in NAMED.items():
        if (w, h) == tuple(size):
            return Width(name, w, h)
    return Width(f"{size[0]}x{size[1]}", size[0], size[1])


def parse_width(value: str) -> Width:
    value = value.strip().lower()
    if value in NAMED:
        w, h, _ = NAMED[value]
        return Width(value, w, h)
    w, sep, h = value.partition("x")
    if sep and w.isdigit() and h.isdigit() and int(w) > 0 and int(h) > 0:
        return width_for((int(w), int(h)))
    raise ValueError(
        f'larghezza sconosciuta: "{value}". Valori ammessi: {", ".join(NAMED)}, {ALL}, oppure LxA (es. 1366x768)'
    )


def parse_widths(value: str) -> list[Width]:
    """ "tutte" oppure un elenco separato da virgole: "320,375,1280". """
    items = [v for v in value.split(",") if v.strip()]
    if not items:
        raise ValueError("elenco di larghezze vuoto")
    widths: list[Width] = []
    for item in items:
        if item.strip().lower() == ALL:
            found = [parse_width(name) for name in NAMED]
        else:
            found = [parse_width(item)]
        widths += [w for w in found if w not in widths]
    return widths


@dataclass
class WidthPlan:
    """Quali larghezze provare e cosa eseguire a ciascuna.

    ``base``: la larghezza della finestra in cui si aprono le pagine e si esplorano gli stati.
    ``widths``: larghezze richieste per le misure (la base compresa o no).
    ``engine_widths``: nomi delle larghezze a cui girano i motori WCAG (axe).
    """

    base: Width
    widths: list[Width] = field(default_factory=list)
    engine_widths: set[str] = field(default_factory=set)

    @classmethod
    def single(cls, base: Width) -> "WidthPlan":
        """Come prima del §4: una sola larghezza, con i motori."""
        return cls(base=base, widths=[base], engine_widths={base.name})

    def runs_engines(self, width: Width) -> bool:
        return width.name in self.engine_widths

    def others(self) -> list[Width]:
        """Larghezze diverse dalla base, nell'ordine della tabella (prima quelle richieste, poi quelle dei motori)."""
        seen = {self.base.name}
        out = []
        for w in self.widths:
            if w.name not in seen:
                seen.add(w.name)
                out.append(w)
        for name in self.engine_widths:
            if name not in seen:
                seen.add(name)
                out.append(parse_width(name))
        order = list(NAMED)
        return sorted(out, key=lambda w: order.index(w.name) if w.name in order else len(order))

    def all(self) -> list[Width]:
        return [self.base, *self.others()]

    def to_list(self, measures_at: dict[str, list[str]] | None = None) -> list[dict]:
        """Descrizione per lancio.json: per ogni larghezza, se ci girano i motori e quali misure."""
        measures_at = measures_at or {}
        return [
            {
                "nome": w.name,
                "dimensione": f"{w.width}x{w.height}",
                "base": w == self.base,
                "motori_wcag": self.runs_engines(w),
                "misure": measures_at.get(w.name, []),
            }
            for w in self.all()
        ]
