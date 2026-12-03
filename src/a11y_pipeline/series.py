"""Confronto con il registro delle serie (docs/catena.md, §7).

Il registro (``--serie PERCORSO``, YAML o JSON) lo scrivono gli anelli 2 e 3 quando lavorano la
prima occorrenza di una serie; la consolle lo legge soltanto::

    anno: "2026-27"
    serie:
      - id: S01
        nome: "Linee del tempo - Avventure nell'arte"
        categoria: "Linee del tempo"
        oggetto_riferimento:
          input_id: "SS1 Arte!93"
          url: "https://..."
          dettaglio: "riferimenti/S01.json"   # dettaglio (§5) dell'oggetto di riferimento,
                                               # relativo al file del registro
        impronta: {risorse: [...], struttura: [...], ...}   # facoltativa se c'è il dettaglio

Per ogni oggetto HTML, verso ogni serie: somiglianza delle risorse e della struttura (indice di
Jaccard) e classificazione (``stessa_serie``, ``variante``, ``nuova``) rispetto alla serie più
somigliante, con le soglie di ``data/misure.yaml`` (sezione ``confronto_serie``). Le
``novita`` sono gli errori WCAG e le misure fuori soglia che l'oggetto ha e l'oggetto di
riferimento della serie no.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

import yaml

STESSA_SERIE = "stessa_serie"
VARIANTE = "variante"
NUOVA = "nuova"
NON_CONFRONTATO = "non_confrontato"  # senza registro, o senza impronta
_RANK = {STESSA_SERIE: 2, VARIANTE: 1, NUOVA: 0}

DECIMALS = 3  # cifre delle somiglianze in uscita
_NOVELTY_OUTCOMES = ("oltre_soglia", "da_verificare")  # misure che contano nelle novità


class RegistryError(ValueError):
    """Il registro delle serie non si può usare (file mancante, formato o campi sbagliati)."""


# ---------------------------------------------------------------------------
# Soglie
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Thresholds:
    """Soglie della classificazione (proposte del §7, da tarare sui primi lanci reali)."""

    stessa_serie_struttura: float = 0.90  # con le stesse risorse (hash_risorse uguale)
    variante_risorse: float = 0.50
    variante_struttura: float = 0.70
    seconda_candidata: float = 0.10  # differenza di somiglianza sotto cui si segnala la seconda serie

    @classmethod
    def from_dict(cls, data: dict | None) -> "Thresholds":
        data = data or {}
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"confronto_serie: soglie sconosciute {sorted(unknown)}")
        return cls(**{k: float(v) for k, v in data.items()})

    def to_dict(self) -> dict:
        return asdict(self)


def load_thresholds(path: str | Path | None = None) -> Thresholds:
    """Soglie dalla sezione ``confronto_serie`` di ``data/misure.yaml`` (o del file indicato)."""
    from a11y_pipeline.measures import _catalog_text

    data = yaml.safe_load(_catalog_text(path)) or {}
    return Thresholds.from_dict(data.get("confronto_serie"))


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------


@dataclass
class Series:
    id: str
    nome: str | None
    categoria: str | None
    risorse: frozenset[str]
    struttura: frozenset[str]
    riferimento: dict  # input_id, url, dettaglio (come nel registro)
    reference_detail: dict | None = None  # dettaglio (§5) dell'oggetto di riferimento, se indicato


@dataclass
class Registry:
    path: Path
    anno: str | None
    series: list[Series]

    def info(self, thresholds: Thresholds) -> dict:
        """Per ``lancio.json``."""
        return {
            "file": str(self.path),
            "anno": self.anno,
            "serie": len(self.series),
            "con_dettaglio_di_riferimento": sum(1 for s in self.series if s.reference_detail is not None),
            "soglie": thresholds.to_dict(),
        }


def _read(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise RegistryError(f"file non trovato: {path}") from None
    try:
        return yaml.safe_load(text)  # YAML comprende anche il JSON
    except yaml.YAMLError as exc:
        raise RegistryError(f"{path.name}: formato non valido ({str(exc).splitlines()[0]})") from None


def _string_list(value: Any, where: str) -> frozenset[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RegistryError(f"{where}: deve essere un elenco di testi")
    return frozenset(value)


def load_registry(path: str | Path) -> Registry:
    """Legge e controlla il registro. Solleva ``RegistryError`` con un messaggio comprensibile."""
    path = Path(path).expanduser()
    data = _read(path)
    if not isinstance(data, dict) or not isinstance(data.get("serie"), list):
        raise RegistryError(f"{path.name}: manca l'elenco \"serie\"")
    series: list[Series] = []
    seen: set[str] = set()
    for n, item in enumerate(data["serie"], start=1):
        if not isinstance(item, dict) or not item.get("id"):
            raise RegistryError(f"{path.name}: la serie n. {n} non ha un id")
        sid = str(item["id"])
        if sid in seen:
            raise RegistryError(f"{path.name}: la serie {sid} compare due volte")
        seen.add(sid)
        reference = item.get("oggetto_riferimento") or {}
        if not isinstance(reference, dict):
            raise RegistryError(f"serie {sid}: oggetto_riferimento deve avere input_id, url e dettaglio")
        detail = None
        if reference.get("dettaglio"):
            detail_path = path.parent / str(reference["dettaglio"])
            detail = _read(detail_path)
            if not isinstance(detail, dict) or not isinstance(detail.get("wcag"), list) or not isinstance(
                detail.get("misure"), list
            ):
                raise RegistryError(f"serie {sid}: {reference['dettaglio']} non è un dettaglio di oggetto (§5)")
        # L'impronta della serie: quella del registro, altrimenti quella del dettaglio di riferimento.
        fingerprint = item.get("impronta") or (detail or {}).get("impronta")
        if not isinstance(fingerprint, dict):
            raise RegistryError(f"serie {sid}: manca l'impronta (né nel registro né nel dettaglio di riferimento)")
        series.append(Series(
            id=sid,
            nome=item.get("nome"),
            categoria=item.get("categoria"),
            risorse=_string_list(fingerprint.get("risorse"), f"serie {sid}, impronta.risorse"),
            struttura=_string_list(fingerprint.get("struttura"), f"serie {sid}, impronta.struttura"),
            riferimento=dict(reference),
            reference_detail=detail,
        ))
    anno = data.get("anno")
    return Registry(path=path, anno=None if anno is None else str(anno), series=series)


# ---------------------------------------------------------------------------
# Confronto
# ---------------------------------------------------------------------------


def jaccard(a: frozenset[str] | set[str], b: frozenset[str] | set[str]) -> float | None:
    """Indice di Jaccard; None se entrambi gli insiemi sono vuoti (non c'è niente da confrontare)."""
    if not a and not b:
        return None
    return len(a & b) / len(a | b)


def classify(resources: float | None, structure: float | None, same_resources: bool, t: Thresholds) -> str:
    r, s = resources or 0.0, structure or 0.0
    if same_resources and s >= t.stessa_serie_struttura:
        return STESSA_SERIE
    if r >= t.variante_risorse or s >= t.variante_struttura:
        return VARIANTE
    return NUOVA


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, DECIMALS)


def _same_category(a: str | None, b: str | None) -> bool | None:
    if not a or not b:
        return None
    return a.strip().casefold() == b.strip().casefold()


def novelties(wcag: list[dict], measures: list[dict], reference: dict) -> list[dict]:
    """Errori WCAG (stesso ``rule_id`` e selettore) e misure fuori soglia (stesso ``id`` e
    larghezza) che l'oggetto ha e l'oggetto di riferimento no. Contenuti propri soltanto."""
    known_wcag = {(g.get("rule_id"), g.get("selettore")) for g in reference["wcag"] if not g.get("third_party")}
    known_measures = {
        (m.get("id"), m.get("larghezza")) for m in reference["misure"] if m.get("esito") in _NOVELTY_OUTCOMES
    }
    out: list[dict] = []
    seen: set[tuple] = set()
    for g in wcag:
        key = (g["rule_id"], g["selettore"])
        if g["third_party"] or key in known_wcag or key in seen:
            continue
        seen.add(key)
        out.append({"fonte": "wcag", "rule_id": g["rule_id"], "selettore": g["selettore"], "wcag": g["wcag"],
                    "esito": g["esito"]})
    for m in measures:
        key = (m["id"], m["larghezza"])
        if m["esito"] not in _NOVELTY_OUTCOMES or key in known_measures or key in seen:
            continue
        seen.add(key)
        out.append({"fonte": "misura", "id": m["id"], "larghezza": m["larghezza"], "esito": m["esito"]})
    return out


def compare(
    fingerprint: dict | None,
    categoria: str | None,
    wcag: list[dict],
    measures: list[dict],
    registry: Registry,
    thresholds: Thresholds,
) -> dict:
    """``confronto_serie`` di un oggetto HTML (``wcag`` e ``measures`` come nel dettaglio, §5)."""
    if fingerprint is None:
        return {"classificazione": NON_CONFRONTATO, "motivo": "impronta non calcolata"}
    resources = frozenset(fingerprint.get("risorse") or ())
    structure = frozenset(fingerprint.get("struttura") or ())
    candidates = []
    for index, series in enumerate(registry.series):
        r = jaccard(resources, series.risorse)
        s = jaccard(structure, series.struttura)
        # Stesse risorse = stesso hash_risorse (l'hash è calcolato sull'elenco ordinato).
        kind = classify(r, s, resources == series.risorse, thresholds)
        key = (_RANK[kind], (r or 0.0) + (s or 0.0), s or 0.0, -index)
        candidates.append((key, series, kind, r, s))
    # Nessuna serie con qualcosa in comune (o registro vuoto): nuova, senza serie candidata.
    if not any((c[3] or 0.0) + (c[4] or 0.0) > 0 for c in candidates):
        return {
            "serie": None, "classificazione": NUOVA, "somiglianza_risorse": None, "somiglianza_struttura": None,
            "seconda_candidata": None, "risorse_in_piu": [], "risorse_in_meno": [], "categoria_diversa": None,
            "novita": None,
        }
    candidates.sort(key=lambda c: c[0], reverse=True)
    _, best, kind, r, s = candidates[0]
    second = None
    if len(candidates) > 1:
        _, other, _, r2, s2 = candidates[1]
        close = all(round(abs((x or 0.0) - (y or 0.0)), 6) < thresholds.seconda_candidata for x, y in ((r, r2), (s, s2)))
        if close:
            second = {"serie": other.id, "somiglianza_risorse": _round(r2), "somiglianza_struttura": _round(s2)}
    same = _same_category(categoria, best.categoria)
    # Le novità hanno senso solo verso una serie a cui l'oggetto appartiene, e se c'è il dettaglio
    # dell'oggetto di riferimento.
    news = None
    if kind != NUOVA and best.reference_detail is not None:
        news = novelties(wcag, measures, best.reference_detail)
    return {
        "serie": best.id,
        "classificazione": kind,
        "somiglianza_risorse": _round(r),
        "somiglianza_struttura": _round(s),
        "seconda_candidata": second,
        "risorse_in_piu": sorted(resources - best.risorse),
        "risorse_in_meno": sorted(best.risorse - resources),
        "categoria_diversa": None if same is None else not same,
        "novita": news,
    }
