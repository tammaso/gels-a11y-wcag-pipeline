"""Riga di comando: ``a11y-check`` (oppure ``python -m a11y_pipeline``)."""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from a11y_pipeline import __version__
from a11y_pipeline.browser import BrowserOptions, BrowserSession, parse_viewport
from a11y_pipeline.catalog import sort_key
from a11y_pipeline.engines import get_engine
from a11y_pipeline.excel import ExcelInputError, is_excel, read_excel
from a11y_pipeline.explore import ExploreConfig, explore_site, merge_summaries
from a11y_pipeline.measures import active_measures, covered_criteria
from a11y_pipeline.models import PageResult
from a11y_pipeline.output import (
    ObjectResult,
    compare_objects,
    default_out_dir,
    holds_a_launch,
    launch_info,
    summary_rows,
    write_outputs,
)
from a11y_pipeline.report import blocking_findings, build_report, render_html, write_html, write_json
from a11y_pipeline.runner import check_page, check_pages, default_scenario, load_scenario
from a11y_pipeline.series import RegistryError, load_registry, load_thresholds
from a11y_pipeline.sources import resolve_targets
from a11y_pipeline.widths import DEFAULT_ENGINE_WIDTHS, NAMED, WidthPlan, parse_width, parse_widths, width_for

REFLOW_WIDTH = "320"  # larghezza aggiunta da --reflow


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="a11y-check",
        description=(
            "Rileva errori di accessibilità rispetto a WCAG 2.2 A/AA e li collega "
            "alle clausole EN 301 549. Non certifica la conformità."
        ),
    )
    parser.add_argument(
        "targets",
        nargs="+",
        help="file Excel (.xlsx) con URL e categoria, URL, sitemap (.xml), file o cartella HTML, oppure elenco .txt/.csv",
    )
    parser.add_argument(
        "-o",
        "--out-dir",
        default=None,
        help=(
            "cartella dei risultati (default: a11y-report; con un file Excel "
            "uscite/<AAAA-MM-GG_hhmm>_<nome del file>)"
        ),
    )
    parser.add_argument("--no-html", action="store_true", help="non scrivere report.html")
    parser.add_argument("--engine", action="append", default=None, help="motore da usare (default: axe)")
    parser.add_argument(
        "--viewport",
        default="1280x800",
        help="dimensione della finestra in cui si aprono le pagine e si esplorano gli stati (default: 1280x800)",
    )
    parser.add_argument(
        "--larghezze",
        metavar="ELENCO",
        help=(
            "larghezze da provare nello stesso lancio: tutte, oppure un elenco come 320,375,1280 "
            f"(nomi: {', '.join(NAMED)}; oppure LxA). Default: con un file Excel tutte, "
            "altrimenti solo quella di --viewport"
        ),
    )
    parser.add_argument(
        "--larghezze-axe",
        metavar="ELENCO",
        help="larghezze a cui eseguire axe (default con più larghezze: 1280,320; altrimenti quella di --viewport)",
    )
    parser.add_argument(
        "--reflow",
        action="store_true",
        help=(
            "aggiunge la larghezza 320 (320×640 px), dove la misura R1 controlla anche il criterio "
            "1.4.10 Reflow (con un file Excel c'è già)"
        ),
    )
    parser.add_argument("--browser-channel", default=None, help='es. "chrome" per usare Google Chrome installato')
    parser.add_argument("--headed", action="store_true", help="mostra il browser durante il controllo")
    parser.add_argument("--settle-ms", type=int, default=500, help="attesa dopo il caricamento (default: 500)")
    parser.add_argument(
        "--click",
        action="append",
        default=[],
        metavar="SELETTORE",
        help="elemento da cliccare prima del controllo (es. il pulsante del banner cookie); ripetibile",
    )
    parser.add_argument("--scenario", help="file Python con run(page, check) per controllare più stati della pagina")
    parser.add_argument("--storage-state", help="file JSON con una sessione di login salvata da Playwright")
    parser.add_argument(
        "--enable-rule",
        action="append",
        default=[],
        metavar="REGOLA",
        help="attiva una regola axe sperimentale (es. css-orientation-lock); ripetibile",
    )
    parser.add_argument(
        "--disable-rule",
        action="append",
        default=[],
        metavar="REGOLA",
        help="disattiva una regola axe (es. target-size); ripetibile",
    )
    parser.add_argument(
        "--fail-on",
        choices=["errori", "errori-obbligatori", "nessuno"],
        default="errori",
        help=(
            "quando restituire codice di uscita 1: ogni errore (default), "
            "solo errori sui criteri richiesti dalla EN 301 549 v3.2.1, oppure mai"
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    excel = parser.add_argument_group(
        "ingresso da Excel",
        "Un file .xlsx con una riga per oggetto: URL e categoria. Le colonne si riconoscono "
        "dall'intestazione (URL: url, link, collegamento, indirizzo; categoria: categoria, "
        "tipo_oggetto, tipo). Ogni oggetto è identificato da foglio e riga (es. \"SS1 Arte!93\").",
    )
    excel.add_argument("--foglio", metavar="NOME", help="foglio da leggere (default: il primo)")
    excel.add_argument("--colonna-url", metavar="INTESTAZIONE", help="intestazione della colonna con gli URL")
    excel.add_argument("--colonna-categoria", metavar="INTESTAZIONE", help="intestazione della colonna con la categoria")
    excel.add_argument(
        "--serie",
        metavar="PERCORSO",
        help=(
            "registro delle serie (YAML o JSON) con cui confrontare l'impronta degli oggetti: "
            "stessa_serie, variante o nuova, con le novità rispetto all'oggetto di riferimento"
        ),
    )

    explore = parser.add_argument_group(
        "esplorazione automatica",
        "Con --esplora non serve elencare pagine e stati: la pipeline segue i collegamenti "
        "dell'ambito e prova i comandi di ogni pagina (pulsanti, menu, finestre...). "
        "Non invia moduli e non clicca comandi come esci, elimina, acquista, invia.",
    )
    explore.add_argument(
        "--esplora",
        action="store_true",
        help="esplora il sito a partire dagli indirizzi indicati (con un file Excel, ogni oggetto a sé)",
    )
    explore.add_argument(
        "--ambito",
        action="append",
        default=[],
        metavar="PREFISSO",
        help="esplora solo gli indirizzi che iniziano così (default: la cartella di ogni indirizzo); ripetibile",
    )
    explore.add_argument(
        "--max-pagine", type=int, default=30, help="pagine al massimo (default: 30; con un file Excel, per oggetto)"
    )
    explore.add_argument(
        "--max-stati",
        type=int,
        default=150,
        help="stati controllati al massimo, in tutto (default: 150; con un file Excel, per oggetto)",
    )
    explore.add_argument(
        "--max-azioni",
        type=int,
        default=300,
        help="comandi provati al massimo, in tutto (default: 300; con un file Excel, per oggetto)",
    )
    explore.add_argument(
        "--profondita",
        type=int,
        default=2,
        help="clic consecutivi al massimo dal caricamento della pagina (default: 2)",
    )
    explore.add_argument(
        "--non-cliccare",
        action="append",
        default=[],
        metavar="SELETTORE",
        help="selettore CSS di elementi da non cliccare mai (es. '#logout'); ripetibile",
    )
    return parser


def width_plan(args: argparse.Namespace, multi: bool) -> WidthPlan:
    """Larghezze del lancio (§4). ``multi``: più larghezze per default (ingresso da Excel)."""
    base = width_for(parse_viewport(args.viewport))
    several = bool(args.larghezze) or multi
    if args.larghezze:
        widths = parse_widths(args.larghezze)
    elif multi:
        widths = parse_widths("tutte")
    else:
        widths = [base]
    if args.reflow and REFLOW_WIDTH not in {w.name for w in widths}:
        widths.append(parse_width(REFLOW_WIDTH))  # dove R1 controlla anche il criterio 1.4.10
    if args.larghezze_axe:
        engine_widths = {w.name for w in parse_widths(args.larghezze_axe)}
    elif several:
        requested = {w.name for w in widths} | {base.name}
        engine_widths = {name for name in DEFAULT_ENGINE_WIDTHS if name in requested} or {base.name}
    else:
        engine_widths = {base.name}  # una sola larghezza (più quella di --reflow): axe solo alla base
    return WidthPlan(base, widths, engine_widths)


def launch_options(args: argparse.Namespace) -> dict:
    """Opzioni del lancio riportate in lancio.json (senza percorsi di file con credenziali)."""
    options = {
        "esplora": args.esplora,
        "scenario": args.scenario,
        "viewport": args.viewport,
        "motori": list(dict.fromkeys(args.engine or ["axe"])),
        "reflow": args.reflow,
        "regole_attivate": args.enable_rule,
        "regole_disattivate": args.disable_rule,
        "click": args.click,
        "settle_ms": args.settle_ms,
        "browser": args.browser_channel or "chromium",
        "sessione_salvata": bool(args.storage_state),
        "fail_on": args.fail_on,
    }
    if args.esplora:
        options.update(
            ambito=args.ambito,
            max_pagine=args.max_pagine,
            max_stati=args.max_stati,
            max_azioni=args.max_azioni,
            profondita=args.profondita,
            non_cliccare=args.non_cliccare,
        )
    return options


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.esplora and args.scenario:
        parser.error("--esplora e --scenario non si usano insieme: l'esplorazione trova da sola gli stati")
    for option in ("max_pagine", "max_stati", "max_azioni", "profondita"):
        if getattr(args, option) < 1:
            parser.error(f"--{option.replace('_', '-')} deve essere almeno 1")
    excel_input = any(is_excel(t) for t in args.targets)
    try:
        plan = width_plan(args, multi=excel_input)
    except ValueError as exc:
        parser.error(f"--viewport, --larghezze o --larghezze-axe: {exc}")
    engine_names = list(dict.fromkeys(args.engine or ["axe"]))
    try:
        engines = [
            get_engine(name, enable_rules=args.enable_rule, disable_rules=args.disable_rule)
            for name in engine_names
        ]
    except ValueError as exc:
        parser.error(str(exc))

    excel = None
    if excel_input:
        if len(args.targets) > 1:
            print("Un file Excel va indicato da solo, senza altri indirizzi o file.", file=sys.stderr)
            return 2
        try:
            excel = read_excel(args.targets[0], args.foglio, args.colonna_url, args.colonna_categoria)
        except (ExcelInputError, FileNotFoundError) as exc:
            print(exc, file=sys.stderr)
            return 2
        targets = excel.targets()
        urls = [t.url for t in targets]
        print(
            f'File Excel: foglio "{excel.foglio}", intestazione alla riga {excel.header_row}, '
            f"{len(excel.rows)} righe, {len(urls)} indirizzi da analizzare.",
            file=sys.stderr,
        )
        if not excel.rows:
            print("Nessuna riga con un oggetto da analizzare.", file=sys.stderr)
            return 2
    else:
        if args.foglio or args.colonna_url or args.colonna_categoria or args.serie:
            parser.error("--foglio, --colonna-url, --colonna-categoria e --serie valgono solo con un file Excel")
        urls = resolve_targets(args.targets)
        if not urls:
            print("Nessuna pagina da controllare.", file=sys.stderr)
            return 2

    registry = None
    thresholds = load_thresholds()
    if args.serie:  # prima di aprire il browser: un registro sbagliato ferma subito il lancio
        try:
            registry = load_registry(args.serie)
        except RegistryError as exc:
            print(f"Registro delle serie: {exc}", file=sys.stderr)
            return 2
        print(
            f"Registro delle serie: {registry.path.name}"
            + (f", anno {registry.anno}" if registry.anno else "")
            + f", {len(registry.series)} serie.",
            file=sys.stderr,
        )

    measures = active_measures()
    started = datetime.now().astimezone()

    if args.out_dir:
        out_dir = Path(args.out_dir)
        if excel is not None and holds_a_launch(out_dir):
            print(
                f"La cartella {out_dir} contiene già i risultati di un lancio: indicane un'altra con -o.",
                file=sys.stderr,
            )
            return 2
    elif excel is not None:
        out_dir = default_out_dir(excel.path, started)
    else:
        out_dir = Path("a11y-report")

    scenario = load_scenario(args.scenario) if args.scenario else default_scenario
    options = BrowserOptions(
        viewport=plan.base.size,
        channel=args.browser_channel,
        headless=not args.headed,
        storage_state=args.storage_state,
        settle_ms=args.settle_ms,
        clicks=args.click,
    )

    def progress(index: int, total: int, url: str) -> None:
        print(f"[{index}/{total}] {url}", file=sys.stderr)

    def log(message: str) -> None:
        print(message, file=sys.stderr)

    if len(plan.all()) > 1:
        log(
            "Larghezze: "
            + ", ".join(
                f"{w.name}{' (base)' if w == plan.base else ''}{' con axe' if plan.runs_engines(w) else ''}"
                for w in plan.all()
            )
        )

    summary = None
    results: list[PageResult] = []
    objects: list[ObjectResult] = []  # con un file Excel: un oggetto per URL
    config = ExploreConfig(
        scope=args.ambito,
        max_pages=args.max_pagine,
        max_states=args.max_stati,
        max_actions=args.max_azioni,
        max_depth=args.profondita,
        exclude_selectors=args.non_cliccare,
    )
    with BrowserSession(options) as session:
        if excel is not None:
            # Ogni oggetto si analizza (ed esplora) a sé: i risultati restano riconducibili alle righe.
            summaries = []
            for index, target in enumerate(targets, start=1):
                log(f"[oggetto {index}/{len(targets)}] {', '.join(target.input_ids)} · {target.url}")
                begun = time.monotonic()
                object_summary = None
                if args.esplora:
                    try:
                        found, object_summary = explore_site(
                            session, [target.url], engines, config, log, plan, measures
                        )
                    except ValueError as exc:
                        print(exc, file=sys.stderr)
                        return 2
                    summaries.append(object_summary)
                else:
                    found = [check_page(session, target.url, engines, scenario, plan, measures)]
                for result in found:
                    result.input_ids = list(target.input_ids)
                    result.categoria = target.categoria
                objects.append(ObjectResult(target, found, object_summary, time.monotonic() - begun))
                results.extend(found)
            if args.esplora:
                summary = merge_summaries(summaries, config)
        elif args.esplora:
            try:
                results, summary = explore_site(session, urls, engines, config, log, plan, measures)
            except ValueError as exc:
                print(exc, file=sys.stderr)
                return 2
        else:
            results = check_pages(session, urls, engines, scenario, progress, plan, measures)

    engines_info = []
    for e in engines:
        info = {"name": e.name, "version": e.version, "options": getattr(e, "run_options", lambda: {})()}
        if hasattr(e, "covered_criteria"):
            info["criteria"] = sorted(e.covered_criteria(), key=sort_key)
        engines_info.append(info)
    measure_ids = [s.id for m in measures for s in m.specs]
    if measures:  # le misure che sono anche controlli WCAG (R1 a 320: criterio 1.4.10)
        engines_info.append({
            "name": "misure",
            "version": __version__,
            "options": {"misure": measure_ids},
            "criteria": sorted(covered_criteria(measures, plan.all(), plan.base), key=sort_key),
        })
    measures_at = {
        w.name: [s.id for m in measures for s in m.specs if s.applies_to(w, plan.base)] for w in plan.all()
    }
    widths_info = plan.to_list(measures_at)
    analysed = {o.target.url: o.results[0] for o in objects if o.results}
    ingresso = excel.to_dict(analysed) if excel is not None else None
    report = build_report(
        results,
        engines_info,
        summary.to_dict() if summary else None,
        ingresso,
        widths_info if len(widths_info) > 1 else None,
    )

    rows: list[dict] = []
    if excel is not None:
        if registry is not None:
            compare_objects(objects, registry, thresholds)
        rows = summary_rows(excel, objects)
        launch = launch_info(
            started=started,
            finished=datetime.now().astimezone(),
            excel=excel,
            rows=rows,
            objects=objects,
            engines=engines_info,
            widths=widths_info,
            measures=measure_ids,
            options=launch_options(args),
            html=not args.no_html,
            registry=registry.info(thresholds) if registry is not None else None,
        )
        write_outputs(out_dir, excel, objects, launch, rows, None if args.no_html else render_html(report))
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        write_json(report, out_dir / "report.json")
        if not args.no_html:
            write_html(report, out_dir / "report.html")

    blocking = blocking_findings([f for r in results for f in r.findings], args.fail_on)
    page_errors = [r for r in results if r.error]
    non_html = [r for r in results if r.non_html]
    criteria_with_errors = sorted({f.sc for f in blocking})
    if excel is not None:
        outcomes = Counter(row["esito_ingresso"] for row in rows)
        repeated = sum(1 for row in rows if row["uguale_a"])
        print(
            f"\nRighe del file Excel: {len(rows)} · "
            + " · ".join(f"{name}: {count}" for name, count in outcomes.most_common())
            + f" · URL ripetuti: {repeated}"
        )
        if registry is not None:
            kinds = Counter(o.comparison["classificazione"] for o in objects if o.comparison)
            with_news = sum(1 for o in objects if o.comparison and o.comparison.get("novita"))
            print(
                "Serie: "
                + (" · ".join(f"{name}: {count}" for name, count in kinds.most_common()) or "nessun oggetto HTML")
                + f" · oggetti con novità: {with_news}"
            )
    print(
        f"\nPagine: {len(results)} (non aperte: {len(page_errors)}, file non HTML: {len(non_html)}) · "
        f"errori bloccanti: {len(blocking)} · criteri con errori: {', '.join(criteria_with_errors) or 'nessuno'}"
    )
    if summary:
        limits = ", ".join(summary.limit_reached) or "nessuno"
        print(
            f"Esplorazione: stati controllati {summary.states_checked} · comandi provati {summary.actions_tried} · "
            f"pagine non controllate {len(summary.pages_not_checked)} · limiti raggiunti: {limits}"
        )
    if excel is not None:
        files = "lancio.json, riepilogo.csv, misure.csv, oggetti/" + ("" if args.no_html else ", report.html")
        print(f"Risultati: {out_dir} ({files})")
    else:
        files = [out_dir / "report.json"] + ([] if args.no_html else [out_dir / "report.html"])
        print("Report: " + " e ".join(str(f) for f in files))
    if page_errors:
        return 2
    return 1 if blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
