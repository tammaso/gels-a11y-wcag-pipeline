"""Riga di comando: ``a11y-check`` (oppure ``python -m a11y_pipeline``)."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from a11y_pipeline import __version__
from a11y_pipeline.browser import BrowserOptions, BrowserSession, parse_viewport
from a11y_pipeline.catalog import sort_key
from a11y_pipeline.engines import get_engine
from a11y_pipeline.excel import ExcelInputError, is_excel, read_excel
from a11y_pipeline.explore import ExploreConfig, explore_site, merge_summaries
from a11y_pipeline.models import PageResult
from a11y_pipeline.report import blocking_findings, build_report, write_html, write_json
from a11y_pipeline.runner import check_page, check_pages, default_scenario, load_scenario
from a11y_pipeline.sources import resolve_targets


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
    parser.add_argument("-o", "--out-dir", default="a11y-report", help="cartella dei report (default: a11y-report)")
    parser.add_argument("--engine", action="append", default=None, help="motore da usare (default: axe)")
    parser.add_argument("--viewport", default="1280x800", help="dimensione finestra, es. 320x640 (default: 1280x800)")
    parser.add_argument(
        "--reflow",
        action="store_true",
        help="controlla anche a 320×256 px se la pagina scorre in orizzontale (criterio 1.4.10 Reflow)",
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


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.esplora and args.scenario:
        parser.error("--esplora e --scenario non si usano insieme: l'esplorazione trova da sola gli stati")
    for option in ("max_pagine", "max_stati", "max_azioni", "profondita"):
        if getattr(args, option) < 1:
            parser.error(f"--{option.replace('_', '-')} deve essere almeno 1")

    excel = None
    if any(is_excel(t) for t in args.targets):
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
        if args.foglio or args.colonna_url or args.colonna_categoria:
            parser.error("--foglio, --colonna-url e --colonna-categoria valgono solo con un file Excel")
        urls = resolve_targets(args.targets)
        if not urls:
            print("Nessuna pagina da controllare.", file=sys.stderr)
            return 2

    engine_names = list(dict.fromkeys(args.engine or ["axe"]))
    if args.reflow and "reflow" not in engine_names:
        engine_names.append("reflow")
    engines = [
        get_engine("reflow", settle_ms=args.settle_ms)
        if name == "reflow"
        else get_engine(name, enable_rules=args.enable_rule, disable_rules=args.disable_rule)
        for name in engine_names
    ]
    scenario = load_scenario(args.scenario) if args.scenario else default_scenario
    options = BrowserOptions(
        viewport=parse_viewport(args.viewport),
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

    summary = None
    results: list[PageResult] = []
    analysed: dict[str, PageResult] = {}  # con un file Excel: URL -> risultato della pagina iniziale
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
                if args.esplora:
                    try:
                        found, object_summary = explore_site(session, [target.url], engines, config, log)
                    except ValueError as exc:
                        print(exc, file=sys.stderr)
                        return 2
                    summaries.append(object_summary)
                else:
                    found = [check_page(session, target.url, engines, scenario)]
                for result in found:
                    result.input_ids = list(target.input_ids)
                    result.categoria = target.categoria
                if found:
                    analysed[target.url] = found[0]
                results.extend(found)
            if args.esplora:
                summary = merge_summaries(summaries, config)
        elif args.esplora:
            try:
                results, summary = explore_site(session, urls, engines, config, log)
            except ValueError as exc:
                print(exc, file=sys.stderr)
                return 2
        else:
            results = check_pages(session, urls, engines, scenario, progress)

    engines_info = []
    for e in engines:
        info = {"name": e.name, "version": e.version, "options": getattr(e, "run_options", lambda: {})()}
        if hasattr(e, "covered_criteria"):
            info["criteria"] = sorted(e.covered_criteria(), key=sort_key)
        engines_info.append(info)
    ingresso = excel.to_dict(analysed) if excel is not None else None
    report = build_report(results, engines_info, summary.to_dict() if summary else None, ingresso)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(report, out_dir / "report.json")
    write_html(report, out_dir / "report.html")

    blocking = blocking_findings([f for r in results for f in r.findings], args.fail_on)
    page_errors = [r for r in results if r.error]
    non_html = [r for r in results if r.non_html]
    criteria_with_errors = sorted({f.sc for f in blocking})
    if ingresso is not None:
        outcomes = Counter(row["esito_ingresso"] for row in ingresso["righe"])
        repeated = sum(1 for row in ingresso["righe"] if row["uguale_a"])
        print(
            f"\nRighe del file Excel: {len(ingresso['righe'])} · "
            + " · ".join(f"{name}: {count}" for name, count in outcomes.most_common())
            + f" · URL ripetuti: {repeated}"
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
    print(f"Report: {out_dir / 'report.html'} e {out_dir / 'report.json'}")
    if page_errors:
        return 2
    return 1 if blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
