from datetime import timedelta

from sqlalchemy.exc import SQLAlchemyError

from boatrace_crawler.clients.open_api import today_jst
from boatrace_crawler.jobs.collect import fetch_open_api
from boatrace_crawler.jobs.query import missed_odds
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.jobs.runtime import crawl_runtime, now_utc
from boatrace_crawler.services.import_daily import import_day


def resume_daily(report: JobReport) -> None:
    """再起動後に、取得可能な日別原文の未公開分と当日APIを再開する。締切前オッズは補完しない。"""
    today = today_jst()
    yesterday = today - timedelta(days=1)
    report.day = today
    with crawl_runtime() as (engine, root, fetcher):
        for day in (yesterday, today):
            try:
                ids = import_day(engine, root, day, "open_api")
                report.add(
                    fetched=0,
                    registered=len(ids),
                    status="success" if ids else "skipped",
                    detail=f"{day} import-raw published={len(ids)}",
                )
            except (OSError, ValueError, SQLAlchemyError) as exc:
                reason = str(exc) if type(exc) is ValueError else type(exc).__name__
                if (
                    type(exc) is ValueError
                    and "取得履歴または取得情報のある原文がありません" in str(exc)
                ):
                    report.add(status="skipped", detail=f"{day} import-raw {reason}")
                    continue
                report.add(status="failed", detail=f"{day} import-raw {reason}")
        fetch_open_api(report, engine, root, fetcher, today, today=True)
        missed = missed_odds(engine, today, now_utc()) + missed_odds(
            engine, yesterday, now_utc()
        )
        report.add(
            registered=len(missed),
            status="success",
            detail=f"missed_scheduled_odds={len(missed)} not_backfilled",
        )
