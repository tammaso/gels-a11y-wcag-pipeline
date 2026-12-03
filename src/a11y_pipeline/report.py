"""Riepilogo per criterio e report in JSON (per le macchine) e HTML (per le persone)."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from a11y_pipeline import __version__
from a11y_pipeline.catalog import FUTURE_REFERENCE, LEGAL_REFERENCE, Criterion, load_catalog, sort_key
from a11y_pipeline.models import Finding, Outcome, PageResult, ResponseInfo, ScStatus

DISCLAIMER = (
    "Il controllo automatico rileva solo una parte delle non conformità. "
    "L'assenza di errori non significa che la pagina sia conforme: "
    "i criteri segnati come da verificare o non verificabili in automatico richiedono una verifica manuale."
)


def _key(f: Finding) -> tuple:
    return (f.page_url, f.frame_url, f.engine, f.rule_id, f.selector, f.sc, f.outcome)


def unique(findings: list[Finding]) -> list[Finding]:
    """Toglie i doppioni dello stesso problema rilevato in più stati o larghezze della stessa pagina."""
    seen: dict[tuple, Finding] = {}
    for f in findings:
        seen.setdefault(_key(f), f)
    return list(seen.values())


@dataclass
class CriterionSummary:
    criterion: Criterion
    status: ScStatus
    failed: int
    cant_tell: int
    third_party: int

    def to_dict(self) -> dict:
        return {
            **self.criterion.to_dict(),
            "status": self.status.value,
            "failed": self.failed,
            "cant_tell": self.cant_tell,
            "third_party": self.third_party,
        }


def summarize(findings: list[Finding], covered: set[str] | None = None) -> list[CriterionSummary]:
    """Stato di ciascuno dei 55 criteri. I contenuti di terzi sono contati a parte.

    ``covered``: criteri controllati davvero dai motori usati. Un criterio di fascia 1 che
    nessun motore copre (per esempio 1.4.10 senza la larghezza 320) resta "verifica manuale
    necessaria" invece di "nessun errore rilevato". Con ``None`` vale la sola fascia.
    """
    own = [f for f in unique(findings) if not f.third_party]
    failed = Counter(f.sc for f in own if f.outcome is Outcome.FAILED)
    cant_tell = Counter(f.sc for f in own if f.outcome is Outcome.CANT_TELL)
    third = Counter(f.sc for f in unique(findings) if f.third_party)
    summaries = []
    for sc, criterion in load_catalog().items():
        if failed[sc]:
            status = ScStatus.ERRORS
        elif cant_tell[sc]:
            status = ScStatus.TO_REVIEW
        elif criterion.tier == 1 and (covered is None or sc in covered):
            status = ScStatus.NO_ERRORS
        elif criterion.tier == 1:
            status = ScStatus.MANUAL_CHECK
        elif criterion.tier == 2:
            status = ScStatus.MANUAL_CHECK
        else:
            status = ScStatus.NOT_AUTOMATABLE
        summaries.append(CriterionSummary(criterion, status, failed[sc], cant_tell[sc], third[sc]))
    return summaries


def blocking_findings(findings: list[Finding], fail_on: str) -> list[Finding]:
    """Errori che fanno fallire la pipeline.

    fail_on:
      "errori"              ogni errore su un criterio del catalogo (contenuti propri)
      "errori-obbligatori"  solo i criteri richiesti oggi dalla EN 301 549 v3.2.1
      "nessuno"             la pipeline non fallisce mai (solo report)
    """
    if fail_on == "nessuno":
        return []
    catalog = load_catalog()
    blocking = []
    for f in unique(findings):
        criterion = catalog.get(f.sc)
        if f.third_party or f.outcome is not Outcome.FAILED or criterion is None:
            continue
        if fail_on == "errori-obbligatori" and not criterion.legally_required_now:
            continue
        blocking.append(f)
    return blocking


def build_report(
    results: list[PageResult],
    engines: list[dict],
    exploration: dict | None = None,
    ingresso: dict | None = None,
    widths: list[dict] | None = None,
) -> dict:
    """``engines``: nome, versione, opzioni e, se noti, criteri coperti (``criteria``) di ogni motore.

    ``exploration``: riepilogo dell'esplorazione automatica (ambito, limiti, pagine non controllate).
    ``ingresso``: con un file Excel, foglio, colonne e righe con il loro esito (``excel.ExcelInput.to_dict``).
    ``widths``: larghezze provate (``WidthPlan.to_list``), se più di una.
    """
    catalog = load_catalog()
    findings = [f for r in results for f in r.findings]
    deduped = unique(findings)
    widths_of: dict[tuple, list[str]] = {}  # stesso problema: a quali larghezze compare
    for f in findings:
        seen = widths_of.setdefault(_key(f), [])
        if f.width and f.width not in seen:
            seen.append(f.width)

    def enrich(f: Finding) -> dict:
        data = f.to_dict()
        data["widths"] = widths_of.get(_key(f), [])
        criterion = catalog.get(f.sc)
        data["in_catalog"] = criterion is not None
        if criterion:
            data.update(
                level=criterion.level,
                tier=criterion.tier,
                en301549_v3=criterion.en301549_v3,
                en301549_v4=criterion.en301549_v4,
                legally_required_now=criterion.legally_required_now,
            )
        return data

    def page_entry(r: PageResult) -> dict:
        entry = {
            "url": r.url,
            "input_ids": r.input_ids,
            "categoria": r.categoria,
            "states": r.states,
            "widths": r.widths,
            "error": r.error,
            "non_html": r.non_html,
            "warnings": r.warnings,
            "failed": sum(1 for f in unique(r.findings) if f.outcome is Outcome.FAILED and not f.third_party),
            "cant_tell": sum(1 for f in unique(r.findings) if f.outcome is Outcome.CANT_TELL and not f.third_party),
            **(r.response.to_dict() if r.response else dict.fromkeys(ResponseInfo.FIELDS)),
            # Misure (§6) e impronta del modello (§7): nel report.json anche fuori dalla catena.
            "measures": [m.to_dict() for m in r.measures],
            "fingerprint": r.fingerprint,
        }
        if exploration is not None:
            entry["exploration"] = [s.to_dict() for s in r.steps]
        return entry

    report = {
        "tool": {"name": "gels-a11y-wcag-pipeline", "version": __version__},
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "technical_reference": "WCAG 2.2, livelli A e AA",
        "legal_reference": LEGAL_REFERENCE,
        "future_reference": FUTURE_REFERENCE,
        "disclaimer": DISCLAIMER,
        "engines": engines,
        "pages": [page_entry(r) for r in results],
        "criteria": [s.to_dict() for s in summarize(findings, _covered(engines))],
        "findings": [enrich(f) for f in sorted(deduped, key=lambda f: (f.page_url, sort_key(f.sc), f.rule_id))],
    }
    if exploration is not None:
        report["exploration"] = exploration
    if ingresso is not None:
        report["ingresso"] = ingresso
    if widths is not None:
        report["widths"] = widths
    return report


def _covered(engines: list[dict]) -> set[str] | None:
    """Criteri coperti dai motori; None se nessun motore lo dichiara (report di versioni precedenti)."""
    declared = [e["criteria"] for e in engines if "criteria" in e]
    return set().union(*declared) if declared else None


def write_json(report: dict, path: Path) -> None:
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

_CSS = """
body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;margin:0 auto;max-width:72rem;
padding:1.5rem;line-height:1.5;color:#1a1a1a;background:#fff}
h1{font-size:1.6rem}h2{font-size:1.3rem;margin-top:2.5rem}h3{font-size:1.1rem}
table{border-collapse:collapse;width:100%;margin:1rem 0}
th,td{border:1px solid #c4c4c4;padding:.4rem .6rem;text-align:left;vertical-align:top}
th{background:#f0f0f0}
.st{font-weight:600;white-space:nowrap}
.st-errori{color:#a40000}.st-da{color:#7a4a00}.st-nessun{color:#1d5e20}.st-verifica,.st-non{color:#444}
.note{background:#fff7e0;border-left:4px solid #b07700;padding:.75rem 1rem}
code{font-size:.85em;word-break:break-all;background:#f4f4f4;padding:.1rem .25rem}
.cards{display:flex;gap:1rem;flex-wrap:wrap;padding:0;list-style:none}
.cards li{border:1px solid #c4c4c4;border-radius:.4rem;padding:.6rem 1rem;min-width:9rem}
.cards strong{display:block;font-size:1.5rem}
details{margin:.5rem 0}summary{cursor:pointer}
"""


def _status_class(status: str) -> str:
    return "st st-" + status.split()[0]


def _tier_label(tier: int) -> str:
    return {1: "1 – automatico", 2: "2 – da verificare", 3: "3 – manuale"}[tier]


def render_html(report: dict) -> str:
    criteria = report["criteria"]
    findings = report["findings"]
    status_counts = Counter(c["status"] for c in criteria)
    own_failed = sum(1 for f in findings if f["outcome"] == "failed" and not f["third_party"])
    own_review = sum(1 for f in findings if f["outcome"] == "cantTell" and not f["third_party"])
    engines = ", ".join(f'{e["name"]} {e.get("version") or ""}'.strip() for e in report["engines"])

    out = [
        '<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Report di accessibilità – WCAG 2.2 A/AA</title>",
        f"<style>{_CSS}</style></head><body><main>",
        "<h1>Report di accessibilità – WCAG 2.2 A/AA</h1>",
        f'<p>Generato il {escape(report["generated_at"])} con {escape(engines)}. '
        f'Riferimento di legge: {escape(report["legal_reference"])}.</p>',
        f'<p class="note">{escape(report["disclaimer"])}</p>',
        *_render_widths(report.get("widths")),
        '<h2 id="sintesi">Sintesi</h2><ul class="cards">',
        f'<li><strong>{sum(1 for p in report["pages"] if not p["error"] and not p.get("non_html"))}</strong> '
        "pagine controllate</li>",
        f"<li><strong>{own_failed}</strong> errori rilevati</li>",
        f"<li><strong>{own_review}</strong> elementi da verificare</li>",
        f'<li><strong>{status_counts.get(ScStatus.ERRORS.value, 0)}</strong> criteri con errori</li>',
        "</ul>",
    ]

    if report.get("ingresso"):
        out += _render_input(report["ingresso"])

    failed_pages = [p for p in report["pages"] if p["error"]]
    if failed_pages:
        out.append('<h2 id="non-aperte">Pagine non controllate</h2><ul>')
        out += [f'<li>{escape(p["url"])}: {escape(p["error"])}</li>' for p in failed_pages]
        out.append("</ul>")

    non_html = [p for p in report["pages"] if p.get("non_html")]
    if non_html:
        out.append(
            '<h2 id="non-html">File non HTML</h2><p>Video, audio, PDF e immagini: nessun controllo HTML, '
            "da analizzare a parte.</p><ul>"
        )
        out += [f"<li>{escape(p['url'])}: {escape(_file_description(p))}</li>" for p in non_html]
        out.append("</ul>")

    if report.get("exploration"):
        out += _render_exploration(report["exploration"])

    out += [
        '<h2 id="criteri">Stato dei 55 criteri</h2>',
        "<table><caption>Criteri WCAG 2.2 di livello A e AA. Gli errori sono contati sui contenuti propri; "
        "quelli in contenuti di terzi (iframe di altre origini) sono a parte.</caption>",
        "<thead><tr><th scope='col'>Criterio</th><th scope='col'>Livello</th><th scope='col'>Fascia</th>"
        "<th scope='col'>EN 301 549 v3.2.1</th><th scope='col'>Stato</th><th scope='col'>Errori</th>"
        "<th scope='col'>Da verificare</th><th scope='col'>Di terzi</th></tr></thead><tbody>",
    ]
    for c in criteria:
        en = c["en301549_v3"] or "— (WCAG 2.2, non ancora obbligatorio)"
        out.append(
            f'<tr><th scope="row">{escape(c["id"])} {escape(c["title"])}</th><td>{c["level"]}</td>'
            f'<td>{_tier_label(c["tier"])}</td><td>{escape(en)}</td>'
            f'<td class="{_status_class(c["status"])}">{escape(c["status"])}</td>'
            f'<td>{c["failed"]}</td><td>{c["cant_tell"]}</td><td>{c["third_party"]}</td></tr>'
        )
    out.append("</tbody></table>")

    out.append('<h2 id="dettaglio">Dettaglio per pagina</h2>')
    engine_widths = [w for w in report.get("widths") or [] if w["motori_wcag"]]
    by_page: dict[str, list[dict]] = {}
    for f in findings:
        by_page.setdefault(f["page_url"], []).append(f)
    for page in report["pages"]:
        items = by_page.get(page["url"], [])
        out.append(f'<h3>{escape(page["url"])}</h3>')
        if page.get("input_ids"):
            rows = ", ".join(page["input_ids"])
            category = f' · categoria: {escape(page["categoria"])}' if page.get("categoria") else ""
            out.append(f"<p>Righe del file Excel: {escape(rows)}{category}</p>")
        if page.get("non_html"):
            out.append(f"<p>File non HTML ({escape(_file_description(page))}): nessun controllo HTML.</p>")
            continue
        if page["error"]:
            out.append(f'<p class="note">Pagina non controllata: {escape(page["error"])}</p>')
            continue
        for warning in page.get("warnings", []):
            out.append(f'<p class="note">Avviso: {escape(warning)}</p>')
        if page.get("exploration"):
            out += _render_steps(page["exploration"], len(page["states"]))
        if not items:
            out.append("<p>Nessun errore e nessun elemento da verificare rilevati in automatico.</p>")
            continue
        out.append(
            "<table><thead><tr><th scope='col'>Criterio</th><th scope='col'>Esito</th>"
            "<th scope='col'>Regola</th><th scope='col'>Elemento</th><th scope='col'>Dettagli</th></tr></thead><tbody>"
        )
        for f in items:
            outcome = "errore" if f["outcome"] == "failed" else "da verificare"
            extra = []
            if f["third_party"]:
                extra.append("contenuto di terzi")
            if f.get("in_catalog") and not f.get("legally_required_now"):
                extra.append("WCAG 2.2, non ancora obbligatorio")
            if f["state"] != "iniziale":
                extra.append(f'stato: {f["state"]}')
            if len(engine_widths) > 1 and f.get("widths"):
                extra.append("larghezze: " + ", ".join(f["widths"]))
            note = f' ({", ".join(extra)})' if extra else ""
            html_snippet = f["html"] if len(f["html"]) <= 300 else f["html"][:300] + "…"
            out.append(
                f'<tr><td>{escape(f["sc"])}</td><td>{outcome}{escape(note)}</td>'
                f'<td><a href="{escape(f["help_url"])}">{escape(f["rule_id"])}</a></td>'
                f'<td><code>{escape(f["selector"])}</code></td>'
                f'<td><details><summary>Mostra</summary><p><code>{escape(html_snippet)}</code></p>'
                f'<p>{escape(f["message"]).replace(chr(10), "<br>")}</p></details></td></tr>'
            )
        out.append("</tbody></table>")

    out.append("</main></body></html>")
    return "\n".join(out)


def _render_widths(widths: list[dict] | None) -> list[str]:
    if not widths or len(widths) < 2:
        return []
    parts, idle = [], []
    for w in widths:
        size = w["dimensione"].replace("x", "×")
        notes = [n for n, on in (("base, con gli stati", w["base"]), ("WCAG", w["motori_wcag"])) if on]
        if w["misure"]:
            notes.append("misure " + " ".join(w["misure"]))
        if notes:
            parts.append(f'{size} ({", ".join(notes)})')
        else:
            idle.append(size)
    text = "Larghezze della finestra: " + "; ".join(parts) + "."
    if idle:
        text += f" Richieste ma senza controlli da eseguire: {', '.join(idle)}."
    return [
        f"<p>{escape(text)} Alle larghezze diverse dalla base la pagina si riapre e si controlla solo "
        "lo stato iniziale.</p>"
    ]


def _file_description(page: dict) -> str:
    parts = [page.get("content_type") or "tipo sconosciuto"]
    if page.get("dimensione_byte") is not None:
        parts.append(f'{page["dimensione_byte"] / 1_000_000:.1f} MB'.replace(".", ","))
    if page.get("http_status") is not None:
        parts.append(f'HTTP {page["http_status"]}')
    return ", ".join(parts)


_INPUT_OUTCOMES = {
    "url_assente": "senza URL",
    "url_non_valido": "URL non valido (non http/https)",
    "non_raggiungibile": "non raggiungibile",
    "non_html": "file non HTML",
    "errore": "errore durante l'analisi",
}


def _render_input(ingresso: dict) -> list[str]:
    rows = ingresso["righe"]
    counts = Counter(r["esito_ingresso"] for r in rows)
    repeated = sum(1 for r in rows if r["uguale_a"])
    out = [
        '<h2 id="ingresso">File Excel</h2>',
        f'<p><code>{escape(ingresso["file"])}</code>, foglio <strong>{escape(ingresso["foglio"])}</strong>: '
        f'{len(rows)} righe (intestazione alla riga {ingresso["riga_intestazione"]}, colonne '
        f'"{escape(ingresso["colonna_url"])}" e "{escape(ingresso["colonna_categoria"])}"). '
        f'Analizzate: {counts.get("ok", 0)}; URL ripetuti, analizzati una volta sola: {repeated}.</p>',
    ]
    problems = [r for r in rows if r["esito_ingresso"] != "ok"]
    if problems:
        out.append(
            "<table><caption>Righe con un problema di ingresso</caption><thead><tr><th scope='col'>Riga</th>"
            "<th scope='col'>URL</th><th scope='col'>Categoria</th><th scope='col'>Esito</th>"
            "<th scope='col'>Dettaglio</th></tr></thead><tbody>"
        )
        for r in problems:
            if r["esito_ingresso"] == "non_html":
                detail = _file_description(r)
            else:
                detail = r["errore"] or ""
            out.append(
                f'<tr><th scope="row">{escape(r["input_id"])}</th><td>{escape(r["url"])}</td>'
                f'<td>{escape(r["categoria"])}</td>'
                f'<td>{escape(_INPUT_OUTCOMES.get(r["esito_ingresso"], r["esito_ingresso"]))}</td>'
                f"<td>{escape(detail)}</td></tr>"
            )
        out.append("</tbody></table>")
    if ingresso["righe_ignorate"]:
        ignored = ", ".join(str(n) for n in ingresso["righe_ignorate"])
        out.append(f"<p>Righe senza URL né categoria, ignorate: {escape(ignored)}.</p>")
    return out


_LIMIT_NAMES = {"pagine": "numero di pagine", "stati": "numero di stati", "azioni": "numero di comandi"}


def _render_exploration(exp: dict) -> list[str]:
    limits = exp["limits"]
    out = [
        '<h2 id="esplorazione">Esplorazione automatica</h2>',
        f'<p>Stati controllati: <strong>{exp["states_checked"]}</strong> · comandi provati: '
        f'<strong>{exp["actions_tried"]}</strong> · limiti{" per ogni oggetto" if exp.get("per_object") else ""}: '
        f'{limits["max_pages"]} pagine, {limits["max_states"]} stati, {limits["max_actions"]} comandi, '
        f'profondità {limits["max_depth"]} clic.</p>',
        "<p>Ambito: " + ", ".join(f"<code>{escape(s)}</code>" for s in exp["scope"]) + "</p>",
    ]
    if exp["limit_reached"]:
        reached = ", ".join(_LIMIT_NAMES.get(x, x) for x in exp["limit_reached"])
        out.append(
            f'<p class="note">L\'esplorazione si è fermata prima di vedere tutto (limite raggiunto: {escape(reached)}). '
            "Per proseguire, aumentare i limiti o restringere l'ambito.</p>"
        )
    if exp["pages_not_checked"]:
        out.append("<h3>Pagine trovate ma non controllate</h3><ul>")
        out += [f'<li>{escape(p["url"])}: {escape(p["reason"])}</li>' for p in exp["pages_not_checked"]]
        out.append("</ul>")
    if exp["non_html_links"]:
        out.append("<h3>Documenti non HTML collegati (da controllare a parte)</h3><ul>")
        out += [f"<li>{escape(u)}</li>" for u in exp["non_html_links"]]
        out.append("</ul>")
    if exp["external_links"]:
        out.append(
            f'<details><summary>Collegamenti fuori dall\'ambito, non seguiti ({len(exp["external_links"])})</summary><ul>'
        )
        out += [f"<li>{escape(u)}</li>" for u in exp["external_links"]]
        out.append("</ul></details>")
    return out


def _render_steps(steps: list[dict], states: int) -> list[str]:
    counts = Counter(s["outcome"] for s in steps)
    parts = ", ".join(f"{escape(k)}: {v}" for k, v in counts.most_common())
    out = [
        f"<details><summary>Esplorazione della pagina: {states} stati controllati, "
        f"{len(steps)} comandi ({parts})</summary>",
        "<table><thead><tr><th scope='col'>Clic</th><th scope='col'>Esito</th><th scope='col'>Note</th></tr></thead><tbody>",
    ]
    for s in steps:
        out.append(
            f'<tr><td>{escape(s["path"])}</td><td>{escape(s["outcome"])}</td><td>{escape(s["detail"])}</td></tr>'
        )
    out.append("</tbody></table></details>")
    return out


def write_html(report: dict, path: Path) -> None:
    path.write_text(render_html(report), encoding="utf-8")
