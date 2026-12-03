"""Riga di comando: ``a11y-check`` (oppure ``python -m a11y_pipeline``)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from a11y_pipeline import __version__
from a11y_pipeline.browser import BrowserOptions, BrowserSession, parse_viewport
from a11y_pipeline.catalog import sort_key
from a11y_pipeline.engines import get_engine
from a11y_pipeline.explore import ExploreConfig, explore_site
from a11y_pipeline.report import blocking_findings, build_report, write_html, write_json
from a11y_pipeline.runner import check_pages, default_scenario, load_scenario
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
        help="URL, sitemap (.xml), file o cartella HTML, oppure elenco .txt/.csv",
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

    explore = parser.add_argument_group(
        "esplorazione automatica",
        "Con --esplora non serve elencare pagine e stati: la pipeline segue i collegamenti "
        "dell'ambito e prova i comandi di ogni pagina (pulsanti, menu, finestre...). "
        "Non invia moduli e non clicca comandi come esci, elimina, acquista, invia.",
    )
    explore.add_argument("--esplora", action="store_true", help="esplora il sito a partire dagli indirizzi indicati")
    explore.add_argument(
        "--ambito",
        action="append",
        default=[],
        metavar="PREFISSO",
        help="esplora solo gli indirizzi che iniziano così (default: la cartella di ogni indirizzo); ripetibile",
    )
    explore.add_argument("--max-pagine", type=int, default=30, help="pagine al massimo (default: 30)")
    explore.add_argument("--max-stati", type=int, default=150, help="stati controllati al massimo, in tutto (default: 150)")
    explore.add_argument("--max-azioni", type=int, default=300, help="comandi provati al massimo, in tutto (default: 300)")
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

    summary = None
    with BrowserSession(options) as session:
        if args.esplora:
            config = ExploreConfig(
                scope=args.ambito,
                max_pages=args.max_pagine,
                max_states=args.max_stati,
                max_actions=args.max_azioni,
                max_depth=args.profondita,
                exclude_selectors=args.non_cliccare,
            )
            try:
                results, summary = explore_site(
                    session, urls, engines, config, lambda message: print(message, file=sys.stderr)
                )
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
    report = build_report(results, engines_info, summary.to_dict() if summary else None)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(report, out_dir / "report.json")
    write_html(report, out_dir / "report.html")

    blocking = blocking_findings([f for r in results for f in r.findings], args.fail_on)
    page_errors = [r for r in results if r.error]
    criteria_with_errors = sorted({f.sc for f in blocking})
    print(
        f"\nPagine: {len(results)} (non aperte: {len(page_errors)}) · "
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
