"""Esecuzione dei controlli: pagine × stati × larghezze × motori e misure."""

from __future__ import annotations

import importlib.util
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Sequence

from playwright.sync_api import Page

from a11y_pipeline.browser import BrowserSession, NotHtml, PageNotOpened
from a11y_pipeline.engines import Engine
from a11y_pipeline.fingerprint import take_fingerprint
from a11y_pipeline.measures import runs_at
from a11y_pipeline.models import Finding, PageResult
from a11y_pipeline.widths import Width, WidthPlan, width_for

if TYPE_CHECKING:
    from a11y_pipeline.measures import Measure, MeasureSpec

# Uno scenario riceve la pagina e una funzione check(etichetta) da chiamare
# ogni volta che la pagina si trova in uno stato da controllare.
Scenario = Callable[[Page, Callable[[str], None]], None]

INITIAL_STATE = "iniziale"
_SCROLL_TOP_JS = "() => window.scrollTo(0, 0)"


def default_scenario(page: Page, check: Callable[[str], None]) -> None:
    check(INITIAL_STATE)


def load_scenario(path: str | Path) -> Scenario:
    """Carica da un file Python la funzione ``run(page, check)``."""
    path = Path(path)
    spec = importlib.util.spec_from_file_location(f"a11y_scenario_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Impossibile caricare lo scenario: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "run"):
        raise AttributeError(f"Lo scenario {path} deve definire una funzione run(page, check)")
    return module.run


def default_plan(session: BrowserSession) -> WidthPlan:
    """Una sola larghezza, quella della finestra del browser: come prima del §4."""
    return WidthPlan.single(width_for(session.options.viewport))


def _first_line(exc: BaseException) -> str:
    return (str(exc).splitlines() or [type(exc).__name__])[0][:300]


def _resizes(engine: Engine) -> bool:
    return getattr(engine, "resizes_page", False)


def page_hooks(measures: Sequence["Measure"]) -> list[Callable[[Page], None]]:
    """Funzioni da chiamare su ogni pagina nuova, prima del caricamento (ascoltatori delle misure)."""
    return [m.attach for m in measures if hasattr(m, "attach")]


Planned = Sequence[tuple["Measure", list["MeasureSpec"]]]  # misura e definizioni da eseguire adesso


def _run(
    page: Page,
    url: str,
    engines: Sequence[Engine],
    measures: Planned,
    state: str,
    width: Width | None,
    result: PageResult,
    tag: str,
) -> None:
    for engine in engines:
        found = engine.scan(page, url, state)
        if width is not None:
            found = [f if f.width else replace(f, width=width.name) for f in found]
        result.findings.extend(found)
        pop = getattr(engine, "pop_warnings", None)
        if pop:
            result.warnings.extend(f"[{tag}] {w}" for w in pop())
    for measure, specs in measures:
        try:
            produced = measure.run(page, url, width, state, specs)
        except Exception as exc:  # una misura che fallisce non ferma le altre
            motivo = _first_line(exc)
            produced = [s.not_measurable(page_url=url, larghezza=width.name, stato=state, motivo=motivo) for s in specs]
        for item in produced:
            if isinstance(item, Finding):  # la misura è anche un controllo WCAG a questa larghezza
                result.findings.append(item if item.width or width is None else replace(item, width=width.name))
            else:
                result.measures.append(item)


def scan_state(
    page: Page,
    url: str,
    engines: list[Engine],
    state: str,
    result: PageResult,
    plan: WidthPlan | None = None,
    measures: Sequence["Measure"] = (),
    exploring: bool = False,
) -> None:
    """Controlla la pagina nello stato attuale, alla larghezza di base, e aggiunge i risultati.

    I motori WCAG girano se la larghezza di base è tra quelle dei motori (i motori che cambiano
    da soli la dimensione della finestra girano sempre). Le misure "una volta" solo nel primo
    stato, insieme all'impronta del modello (§7).

    Le misure con ``exploration_only`` girano solo se ``exploring`` (stati dell'esplorazione
    automatica, che sa tornare allo stato giusto); quelle con ``changes_page`` (per esempio U5,
    che preme Esc) girano per ultime.
    """
    first = not result.states
    result.states.append(state)
    if first:
        try:
            result.fingerprint = take_fingerprint(page)
        except Exception as exc:
            result.warnings.append(f"[{state}] impronta del modello non calcolata: {_first_line(exc)}")
    if plan is None:
        _run(page, url, engines, (), state, None, result, state)
        return
    base = plan.base
    run_engines = engines if plan.runs_engines(base) else [e for e in engines if _resizes(e)]
    planned = [
        (m, specs)
        for m in measures
        if (exploring or not getattr(m, "exploration_only", False)) and (specs := runs_at(m, base, base, first))
    ]
    planned.sort(key=lambda item: bool(getattr(item[0], "changes_page", False)))  # ordinamento stabile
    _run(page, url, run_engines, planned, state, base, result, state)


def check_other_widths(
    session: BrowserSession,
    url: str,
    engines: list[Engine],
    plan: WidthPlan,
    result: PageResult,
    measures: Sequence["Measure"] = (),
    init_script: str | None = None,
) -> None:
    """Controlla lo stato iniziale alle larghezze diverse dalla base (§4).

    A ogni larghezza la pagina si riapre già della dimensione giusta (gli script leggono la
    larghezza all'avvio), si lascia stabilizzare e si torna in cima. Le larghezze a cui non c'è
    niente da eseguire si saltano.
    """
    for width in plan.others():
        run_engines = [e for e in engines if not _resizes(e)] if plan.runs_engines(width) else []
        planned = [(m, specs) for m in measures if (specs := runs_at(m, width, plan.base, True))]
        if not run_engines and not planned:
            continue
        try:
            page = session.open(url, init_script, viewport=width.size, setup=page_hooks(measures))
        except Exception as exc:
            result.warnings.append(f"[{width.name}] pagina non aperta a questa larghezza: {_first_line(exc)}")
            continue
        try:
            page.evaluate(_SCROLL_TOP_JS)
            _run(page, url, run_engines, planned, INITIAL_STATE, width, result, f"{INITIAL_STATE}, {width.name}")
            result.widths.append(width.name)
        except Exception as exc:
            result.warnings.append(f"[{width.name}] controllo non completato: {_first_line(exc)}")
        finally:
            page.close()


def check_page(
    session: BrowserSession,
    url: str,
    engines: list[Engine],
    scenario: Scenario = default_scenario,
    plan: WidthPlan | None = None,
    measures: Sequence["Measure"] = (),
) -> PageResult:
    plan = plan or default_plan(session)
    result = PageResult(url=url)
    # Una pagina che non si apre o va in errore non deve fermare le altre.
    try:
        page = session.open(url, viewport=plan.base.size, setup=page_hooks(measures))
    except NotHtml as exc:  # video, audio, PDF, immagini: nessun controllo HTML
        result.non_html = True
        result.response = exc.info
        return result
    except Exception as exc:
        result.unreachable = True
        result.response = getattr(exc, "info", None)
        detail = str(exc) if isinstance(exc, PageNotOpened) else f"{type(exc).__name__}: {exc}"
        result.error = f"pagina non raggiungibile: {detail}"
        return result
    result.response = session.last_response
    result.widths.append(plan.base.name)
    try:

        def check(state: str) -> None:
            scan_state(page, url, engines, state, result, plan, measures)

        scenario(page, check)
    except Exception as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    if result.error is None:
        check_other_widths(session, url, engines, plan, result, measures)
    return result


def check_pages(
    session: BrowserSession,
    urls: list[str],
    engines: list[Engine],
    scenario: Scenario = default_scenario,
    progress: Callable[[int, int, str], None] | None = None,
    plan: WidthPlan | None = None,
    measures: Sequence["Measure"] = (),
) -> list[PageResult]:
    results = []
    for index, url in enumerate(urls, start=1):
        if progress:
            progress(index, len(urls), url)
        results.append(check_page(session, url, engines, scenario, plan, measures))
    return results
