import time
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.official import STADIUM_PAGES
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.jobs.select import (
    DAILY_STADIUM_PAGES,
    exhibition_page_keys,
    morning_detail_page_keys,
)
from boatrace_crawler.repositories.odds import Target
from boatrace_crawler.services.collect_odds import OddsDeferred, collect_page
from boatrace_crawler.services.import_daily import collect_day
from boatrace_crawler.services.official import (
    collect_meeting_schedules,
    collect_official_page,
)


def _fail(
    report: JobReport,
    stadium: int | None,
    race: int | None,
    started: float,
    exc: Exception,
) -> None:
    report.add(
        stadium=stadium,
        race=race,
        status="failed",
        detail=str(exc) if type(exc) is ValueError else type(exc).__name__,
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )


def fetch_open_api(
    report: JobReport,
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    day: date,
    *,
    today: bool,
) -> None:
    started = time.monotonic()
    try:
        fid, counts = collect_day(
            engine, root, day, "open_api", fetcher, today=today, resume=False
        )
        fetched = 1
        registered = counts.races if counts else 0
        report.add(
            fetched=fetched,
            registered=registered,
            status="success",
            detail=f"fetch_id={fid}",
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
    except (OSError, ValueError, SQLAlchemyError, httpx.HTTPError) as exc:
        _fail(report, None, None, started, exc)


def fetch_official(
    report: JobReport,
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    day: date,
    stadium: int,
    race: int | None,
    page: str,
    *,
    resume: bool = True,
) -> None:
    started = time.monotonic()
    try:
        fid = collect_official_page(
            engine, root, fetcher, day, stadium, race, page, resume=resume
        )
        report.add(
            stadium=stadium,
            race=race,
            fetched=1,
            registered=1,
            status="success",
            detail=f"{page} fetch_id={fid}",
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
    except (OSError, ValueError, SQLAlchemyError, httpx.HTTPError) as exc:
        _fail(report, stadium, race, started, exc)


def fetch_meeting_schedules(
    report: JobReport,
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    day: date,
    stadiums: list[int],
) -> None:
    started = time.monotonic()
    try:
        result = collect_meeting_schedules(engine, root, fetcher, day, stadiums)
    except (OSError, ValueError, SQLAlchemyError, httpx.HTTPError) as exc:
        _fail(report, None, None, started, exc)
        return
    elapsed = int((time.monotonic() - started) * 1000)
    counted = False
    for stadium in stadiums:
        fetched = 0
        if result.fetched is not None and not counted:
            if (
                stadium in result.errors
                or result.fetches.get(stadium) == result.fetched
            ):
                fetched, counted = 1, True
        if stadium in result.errors:
            report.add(
                stadium=stadium,
                fetched=fetched,
                status="failed",
                detail=str(result.errors[stadium]),
                elapsed_ms=elapsed,
            )
        elif stadium in result.fetches:
            report.add(
                stadium=stadium,
                fetched=fetched,
                registered=1,
                status="success",
                detail=f"meeting_schedule fetch_id={result.fetches[stadium]}",
                elapsed_ms=elapsed,
            )


def fetch_odds(
    report: JobReport,
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    target: Target,
    page: str,
    mode: str,
    *,
    realtime: bool = False,
) -> str | None:
    """取得を見送り扱いにした場合はその理由を返す。"""
    started = time.monotonic()
    try:
        fid, count = collect_page(
            engine, root, fetcher, target, page, mode, realtime=realtime
        )
        if fid is None:
            report.add(
                stadium=target.stadium,
                race=target.race,
                status="skipped",
                detail=f"{page} {mode} out_of_window",
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
            return "out_of_window"
        report.add(
            stadium=target.stadium,
            race=target.race,
            fetched=1 if count else 0,
            registered=count,
            status="success" if count else "skipped",
            detail=f"{page} {mode} fetch_id={fid}",
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
    except OddsDeferred as exc:
        report.add(
            stadium=target.stadium,
            race=target.race,
            fetched=1,
            status="skipped",
            detail=f"{page} {mode} {exc.reason} fetch_id={exc.fid}",
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
        return exc.reason
    except (OSError, EOFError, ValueError, SQLAlchemyError, httpx.HTTPError) as exc:
        _fail(report, target.stadium, target.race, started, exc)
    return None


def fetch_stadium_pages(
    report: JobReport,
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    day: date,
    stadium: int,
    races: list[int],
    keys: tuple[str, ...],
) -> None:
    pages = STADIUM_PAGES.get(stadium)
    if not pages:
        report.add(
            stadium=stadium,
            status="skipped",
            detail="stadium_pages_unsupported",
        )
        return
    daily = DAILY_STADIUM_PAGES.get(stadium, ())
    for key in keys:
        source = pages.get(key)
        if not source:
            continue
        if key in daily:
            fetch_official(report, engine, root, fetcher, day, stadium, None, source)
            continue
        for race in races:
            fetch_official(report, engine, root, fetcher, day, stadium, race, source)


def stadium_exhibition_keys(stadium: int) -> tuple[str, ...]:
    return exhibition_page_keys(stadium)


def stadium_morning_keys(stadium: int) -> tuple[str, ...]:
    return morning_detail_page_keys(stadium)
