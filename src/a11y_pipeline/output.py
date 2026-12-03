"""Uscita strutturata di un lancio con un file Excel (docs/catena.md, §5).

Il lettore è Claude, nell'anello 2 della catena: prima legge il riepilogo (una riga per riga
del file Excel), poi il dettaglio dei soli oggetti che lo richiedono. Per questo ci sono pochi
file per tutto il lancio e un file di dettaglio per oggetto:

    lancio.json            schema, versioni, ingresso, larghezze, opzioni, conteggi, durata
    riepilogo.csv          una riga per ogni riga del file Excel
    misure.csv             una riga per oggetto × misura × larghezza × stato
    oggetti/<foglio>_<riga>.json   dettaglio di un oggetto
    report.html            report WCAG per il controllo a occhio (si può escludere)

La struttura è un contratto con gli anelli successivi: ogni modifica si segnala aumentando
``SCHEMA_VERSION``.
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from a11y_pipeline import __version__
from a11y_pipeline.catalog import load_catalog, sort_key
from a11y_pipeline.excel import ERRORE, OK, ExcelInput, ExcelTarget, outcome_of
from a11y_pipeline.measures import DA_VERIFICARE, OLTRE_SOGLIA, Measurement
from a11y_pipeline.models import Outcome, PageResult, ResponseInfo
from a11y_pipeline.series import NON_CONFRONTATO, Registry, Thresholds, compare

SCHEMA_VERSION = 1
HTML_SNIPPET = 300  # caratteri del frammento HTML di un errore
OBJECTS_DIR = "oggetti"
DEFAULT_ROOT = Path("uscite")

RIEPILOGO_COLUMNS = (
    "input_id", "foglio", "riga", "url", "final_url", "categoria", "nascosta", "esito_ingresso",
    "http_status", "content_type", "dimensione_byte", "serie", "classificazione",
    "somiglianza_risorse", "somiglianza_struttura", "wcag_errori", "wcag_da_verificare",
    "misure_oltre_soglia", "misure_da_verificare", "novita", "stati", "durata_s", "uguale_a",
    "file_dettaglio", "errore",
)
MISURE_COLUMNS = ("input_id", *Measurement.FIELDS)

_NOT_ALLOWED = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class ObjectResult:
    """Un oggetto analizzato: un URL del file Excel, anche se compare in più righe."""

    target: ExcelTarget
    results: list[PageResult]  # la pagina dell'URL e, con l'esplorazione, le altre pagine trovate
    exploration: Any = None  # ExplorationSummary dell'oggetto, con --esplora
    durata_s: float = 0.0
    comparison: dict | None = None  # confronto con il registro delle serie (§7), con --serie

    @property
    def input_id(self) -> str:
        """La riga analizzata davvero: la prima in cui compare l'URL."""
        return self.target.input_ids[0]

    @property
    def main(self) -> PageResult | None:
        return self.results[0] if self.results else None

    @property
    def outcome(self) -> str:
        return outcome_of(self.main)

    @property
    def analysed_html(self) -> bool:
        """True se la pagina si è aperta come HTML (anche se poi c'è stato un errore)."""
        return self.outcome in (OK, ERRORE) and self.main is not None


# ---------------------------------------------------------------------------
# Cartella di uscita
# ---------------------------------------------------------------------------


def default_out_dir(excel_path: str | Path, now: datetime, root: Path = DEFAULT_ROOT) -> Path:
    """``uscite/<AAAA-MM-GG_hhmm>_<nome del file Excel>``; se esiste già, con _2, _3..."""
    name = f"{now:%Y-%m-%d_%H%M}_{safe_name(Path(excel_path).stem)}"
    candidate = root / name
    n = 2
    while candidate.exists():
        candidate = root / f"{name}_{n}"
        n += 1
    return candidate


def holds_a_launch(folder: Path) -> bool:
    """True se la cartella contiene già i risultati di un lancio."""
    objects = folder / OBJECTS_DIR
    return (folder / "lancio.json").exists() or (objects.is_dir() and any(objects.iterdir()))


def safe_name(text: str) -> str:
    """Nome di file senza i caratteri non ammessi (Windows compreso)."""
    return _NOT_ALLOWED.sub("_", text).rstrip(" .") or "_"


def object_file(input_id: str) -> str:
    """Percorso del dettaglio, relativo alla cartella del lancio: "SS1 Arte!93" -> "oggetti/SS1 Arte_93.json"."""
    sheet, _, row = input_id.rpartition("!")
    return f"{OBJECTS_DIR}/{safe_name(f'{sheet}_{row}')}.json"


# ---------------------------------------------------------------------------
# Contenuti
# ---------------------------------------------------------------------------


def group_wcag(results: list[PageResult]) -> list[dict]:
    """Errori WCAG raggruppati: lo stesso problema in più stati o larghezze è un errore solo."""
    catalog = load_catalog()
    groups: dict[tuple, dict] = {}
    for result in results:
        for f in result.findings:
            key = (f.page_url, f.frame_url, f.engine, f.rule_id, f.selector, f.sc, f.outcome)
            group = groups.get(key)
            if group is None:
                criterion = catalog.get(f.sc)
                group = groups[key] = {
                    "fonte": "wcag",
                    "rule_id": f.rule_id,
                    "wcag": f.sc,
                    "esito": f.outcome.value,
                    "selettore": f.selector,
                    "html": f.html[:HTML_SNIPPET],
                    "messaggio": f.message,
                    "impatto": f.impact,
                    "third_party": f.third_party,
                    "pagina": f.page_url,
                    "frame_url": f.frame_url,
                    "stati": [],
                    "larghezze": [],
                    "livello": criterion.level if criterion else None,
                    "fascia": criterion.tier if criterion else None,
                    "en301549_v3": criterion.en301549_v3 if criterion else None,
                    "obbligatorio_oggi": criterion.legally_required_now if criterion else None,
                    "motore": f.engine,
                    "versione_motore": f.engine_version,
                    "regole_act": list(f.act_rule_ids),
                    "aiuto": f.help_url,
                }
            if f.state not in group["stati"]:
                group["stati"].append(f.state)
            if f.width and f.width not in group["larghezze"]:
                group["larghezze"].append(f.width)
    return sorted(groups.values(), key=lambda g: (g["pagina"], sort_key(g["wcag"]), g["rule_id"], g["selettore"]))


def wcag_counts(groups: list[dict]) -> dict:
    """Errori e casi da verificare nei contenuti propri; quelli di terzi a parte."""
    own = [g for g in groups if not g["third_party"]]
    return {
        "errori": sum(1 for g in own if g["esito"] == Outcome.FAILED.value),
        "da_verificare": sum(1 for g in own if g["esito"] == Outcome.CANT_TELL.value),
        "di_terzi": len(groups) - len(own),
    }


def _tags(measures: list[Measurement], esito: str) -> str:
    return " ".join(dict.fromkeys(m.tag for m in measures if m.esito == esito))


def _response(result: PageResult | None) -> dict:
    if result is None or result.response is None:
        return dict.fromkeys(ResponseInfo.FIELDS)
    return result.response.to_dict()


def _page_detail(result: PageResult, explored: bool) -> dict:
    detail = {
        "url": result.url,
        **_response(result),
        "esito": outcome_of(result),
        "errore": result.error,
        "stati": list(result.states),
        "larghezze": list(result.widths),
        "avvisi": list(result.warnings),
    }
    if explored:
        detail["comandi"] = [
            {"percorso": s.path, "esito": s.outcome.value, "dettaglio": s.detail} for s in result.steps
        ]
    return detail


def _exploration_detail(summary) -> dict:
    limits = summary.limits
    return {
        "ambito": list(summary.scope),
        "limiti": {
            "pagine": limits["max_pages"],
            "stati": limits["max_states"],
            "comandi": limits["max_actions"],
            "profondita": limits["max_depth"],
        },
        "limiti_raggiunti": list(summary.limit_reached),
        "pagine_controllate": summary.pages_checked,
        "stati_controllati": summary.states_checked,
        "comandi_provati": summary.actions_tried,
        "pagine_non_controllate": [{"url": p["url"], "motivo": p["reason"]} for p in summary.pages_not_checked],
        "collegamenti_non_html": list(summary.non_html_links),
        "collegamenti_esterni": list(summary.external_links),
    }


def _measures(obj: ObjectResult) -> list[dict]:
    return [m.to_dict() for r in obj.results for m in r.measures]


def compare_objects(objects: list[ObjectResult], registry: Registry, thresholds: Thresholds) -> None:
    """Confronta ogni oggetto HTML con il registro delle serie (``ObjectResult.comparison``)."""
    for obj in objects:
        if obj.analysed_html:
            obj.comparison = compare(
                obj.main.fingerprint, obj.target.categoria, group_wcag(obj.results), _measures(obj),
                registry, thresholds,
            )


def _comparison(obj: ObjectResult) -> dict | None:
    """``confronto_serie``: null per i file non HTML e le pagine che non si aprono."""
    if not obj.analysed_html:
        return None
    return obj.comparison if obj.comparison is not None else {"classificazione": NON_CONFRONTATO}


def object_detail(obj: ObjectResult, excel: ExcelInput) -> dict:
    """Contenuto di ``oggetti/<foglio>_<riga>.json``."""
    row = next(r for r in excel.rows if r.input_id == obj.input_id)
    main = obj.main
    groups = group_wcag(obj.results)
    return {
        "schema_version": SCHEMA_VERSION,
        "input_id": obj.input_id,
        "foglio": row.foglio,
        "riga": row.riga,
        "input_ids": list(obj.target.input_ids),
        "categoria": row.categoria,
        "nascosta": row.nascosta,
        "url": row.url,
        **_response(main),
        "esito_ingresso": obj.outcome,
        "errore": main.error if main else "URL non analizzato",
        "durata_s": round(obj.durata_s, 1),
        # Per i file non HTML e le pagine che non si aprono: null, non zero (non sono stati analizzati).
        "impronta": main.fingerprint if main else None,  # della prima pagina, nello stato iniziale
        "confronto_serie": _comparison(obj),
        "wcag_conteggi": wcag_counts(groups) if obj.analysed_html else None,
        "misure": _measures(obj),
        "wcag": groups,
        "pagine": [_page_detail(r, obj.exploration is not None) for r in obj.results],
        "esplorazione": _exploration_detail(obj.exploration) if obj.exploration is not None else None,
    }


def summary_rows(excel: ExcelInput, objects: list[ObjectResult]) -> list[dict]:
    """Righe di ``riepilogo.csv``: una per ogni riga del file Excel, anche con problemi di ingresso."""
    by_url = {o.target.url: o for o in objects}
    rows = []
    for row in excel.rows:
        entry: dict = dict.fromkeys(RIEPILOGO_COLUMNS)
        entry.update(
            input_id=row.input_id,
            foglio=row.foglio,
            riga=row.riga,
            url=row.url,
            categoria=row.categoria,
            nascosta=row.nascosta,
            esito_ingresso=row.esito,
            uguale_a=row.uguale_a,
        )
        obj = by_url.get(row.url) if row.esito == OK else None
        if row.esito == OK and obj is None:
            entry.update(esito_ingresso=ERRORE, errore="URL non analizzato")
        elif obj is not None:
            entry.update(_analysis_columns(obj))
            if row.uguale_a:  # il risultato vale anche qui, ma la pagina è stata analizzata una volta
                entry["durata_s"] = None
        rows.append(entry)
    return rows


def _analysis_columns(obj: ObjectResult) -> dict:
    main = obj.main
    response = _response(main)
    columns = {
        "final_url": response["final_url"],
        "esito_ingresso": obj.outcome,
        "http_status": response["http_status"],
        "content_type": response["content_type"],
        "dimensione_byte": response["dimensione_byte"],
        "durata_s": round(obj.durata_s, 1),
        "file_dettaglio": object_file(obj.input_id),
        "errore": main.error if main else "URL non analizzato",
    }
    if obj.analysed_html:
        counts = wcag_counts(group_wcag(obj.results))
        measures = [m for r in obj.results for m in r.measures]
        comparison = _comparison(obj)
        news = comparison.get("novita")
        columns.update(
            serie=comparison.get("serie"),
            classificazione=comparison["classificazione"],
            somiglianza_risorse=comparison.get("somiglianza_risorse"),
            somiglianza_struttura=comparison.get("somiglianza_struttura"),
            novita=None if news is None else len(news),
            wcag_errori=counts["errori"],
            wcag_da_verificare=counts["da_verificare"],
            misure_oltre_soglia=_tags(measures, OLTRE_SOGLIA),
            misure_da_verificare=_tags(measures, DA_VERIFICARE),
            stati=sum(len(r.states) for r in obj.results),
        )
    return columns


def measure_rows(objects: list[ObjectResult]) -> list[dict]:
    """Righe di ``misure.csv``, con ``input_id`` in prima colonna."""
    return [
        {"input_id": obj.input_id, **m.to_dict()}
        for obj in objects
        for r in obj.results
        for m in r.measures
    ]


def launch_info(
    *,
    started: datetime,
    finished: datetime,
    excel: ExcelInput,
    rows: list[dict],
    objects: list[ObjectResult],
    engines: list[dict],
    widths: list[dict],
    measures: list[str],
    options: dict,
    html: bool,
    registry: dict | None = None,
) -> dict:
    """Contenuto di ``lancio.json``. ``registry``: descrizione del registro delle serie usato."""
    axe = next((e.get("version") for e in engines if e.get("name") == "axe-core"), None)
    return {
        "schema_version": SCHEMA_VERSION,
        "consolle": {"nome": "gels-a11y-wcag-pipeline", "versione": __version__},
        "axe_core": axe,
        "motori": [{"nome": e["name"], "versione": e.get("version"), "opzioni": e.get("options", {})} for e in engines],
        "inizio": started.isoformat(timespec="seconds"),
        "fine": finished.isoformat(timespec="seconds"),
        "durata_s": round((finished - started).total_seconds(), 1),
        "ingresso": {
            "file": str(excel.path),
            "foglio": excel.foglio,
            "riga_intestazione": excel.header_row,
            "colonna_url": excel.url_column,
            "colonna_categoria": excel.category_column,
            "righe_ignorate": list(excel.ignored_rows),
        },
        "registro_serie": registry,  # --serie (§7); null senza registro
        "larghezze": widths,
        "misure": measures,
        "opzioni": options,
        "oggetti": {
            "righe": len(rows),
            "url_analizzati": len(objects),
            "url_ripetuti": sum(1 for r in rows if r["uguale_a"]),
            "esiti": dict(Counter(r["esito_ingresso"] for r in rows).most_common()),
        },
        "file": {
            "riepilogo": "riepilogo.csv",
            "misure": "misure.csv",
            "oggetti": f"{OBJECTS_DIR}/",
            "report": "report.html" if html else None,
        },
    }


# ---------------------------------------------------------------------------
# Scrittura
# ---------------------------------------------------------------------------


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return value


def write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    """CSV in UTF-8 (senza BOM), separatore virgola, virgolette solo quando servono."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="raise")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _cell(row.get(k)) for k in columns})


def write_json(data: dict, path: Path) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_outputs(
    out_dir: Path,
    excel: ExcelInput,
    objects: list[ObjectResult],
    launch: dict,
    rows: list[dict],
    html: str | None = None,
) -> None:
    """Scrive la cartella del lancio. ``lancio.json`` per ultimo: se c'è, il lancio è completo."""
    objects_dir = out_dir / OBJECTS_DIR
    objects_dir.mkdir(parents=True, exist_ok=True)
    for obj in objects:
        write_json(object_detail(obj, excel), out_dir / object_file(obj.input_id))
    write_csv(out_dir / "riepilogo.csv", RIEPILOGO_COLUMNS, rows)
    write_csv(out_dir / "misure.csv", MISURE_COLUMNS, measure_rows(objects))
    if html is not None:
        (out_dir / "report.html").write_text(html, encoding="utf-8")
    write_json(launch, out_dir / "lancio.json")
