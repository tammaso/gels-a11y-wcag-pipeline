"""Esecuzione dei controlli: pagine × stati × motori."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Callable

from playwright.sync_api import Page

from a11y_pipeline.browser import BrowserSession, NotHtml, PageNotOpened
from a11y_pipeline.engines import Engine
from a11y_pipeline.models import PageResult

# Uno scenario riceve la pagina e una funzione check(etichetta) da chiamare
# ogni volta che la pagina si trova in uno stato da controllare.
Scenario = Callable[[Page, Callable[[str], None]], None]

INITIAL_STATE = "iniziale"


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


def scan_state(page: Page, url: str, engines: list[Engine], state: str, result: PageResult) -> None:
    """Controlla la pagina nello stato attuale con tutti i motori e aggiunge i risultati."""
    result.states.append(state)
    for engine in engines:
        result.findings.extend(engine.scan(page, url, state))
        pop = getattr(engine, "pop_warnings", None)
        if pop:
            result.warnings.extend(f"[{state}] {w}" for w in pop())


def check_page(
    session: BrowserSession,
    url: str,
    engines: list[Engine],
    scenario: Scenario = default_scenario,
) -> PageResult:
    result = PageResult(url=url)
    # Una pagina che non si apre o va in errore non deve fermare le altre.
    try:
        page = session.open(url)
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
    try:

        def check(state: str) -> None:
            scan_state(page, url, engines, state, result)

        scenario(page, check)
    except Exception as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return result


def check_pages(
    session: BrowserSession,
    urls: list[str],
    engines: list[Engine],
    scenario: Scenario = default_scenario,
    progress: Callable[[int, int, str], None] | None = None,
) -> list[PageResult]:
    results = []
    for index, url in enumerate(urls, start=1):
        if progress:
            progress(index, len(urls), url)
        results.append(check_page(session, url, engines, scenario))
    return results
