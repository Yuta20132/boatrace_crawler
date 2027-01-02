from datetime import date, timedelta

from sqlalchemy.orm import Session

from boatrace_crawler.clients.open_api import today_jst
from boatrace_crawler.jobs.collect import (
    fetch_meeting_schedules,
    fetch_odds,
    fetch_official,
    fetch_open_api,
    fetch_stadium_pages,
    stadium_morning_keys,
)
from boatrace_crawler.jobs.previous import check_previous_day
from boatrace_crawler.jobs.query import (
    general_grade,
    meeting_registered,
    racing_stadiums,
)
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.jobs.runtime import crawl_runtime, now_utc
from boatrace_crawler.odds_types import PAGES
from boatrace_crawler.repositories.odds import targets
from boatrace_crawler.services.official import collect_official_page, unclassified


def _races(engine, day: date, stadium: int) -> list[int]:
    with Session(engine) as session:
        return [row.race for row in targets(session, day, stadium, None)]


def daily_previous(report: JobReport) -> None:
    """前日の Open API と公式結果・締切時オッズを再取得し、未公開分を補完する。"""
    day = today_jst() - timedelta(days=1)
    report.day = day
    with crawl_runtime() as (engine, root, fetcher):
        fetch_open_api(report, engine, root, fetcher, day, today=False)
        with Session(engine) as session:
            stadiums = racing_stadiums(session, day)
        for stadium in stadiums:
            pending = unclassified(engine, day, stadium, None, recheck_cancelled=True)
            for race in pending:
                # 中止で成功済みの取得を再利用すると、後から付いた順延を読めない。
                fetch_official(
                    report,
                    engine,
                    root,
                    fetcher,
                    day,
                    stadium,
                    race,
                    "raceresult",
                    resume=False,
                )
            with Session(engine) as session:
                race_targets = targets(session, day, stadium, None)
            for target in race_targets:
                for page in PAGES:
                    fetch_odds(report, engine, root, fetcher, target, page, "closing")


def check_previous(report: JobReport) -> None:
    day = today_jst() - timedelta(days=1)
    report.day = day
    with crawl_runtime() as (engine, _root, _fetcher):
        check = check_previous_day(engine, day, now_utc())
    gaps = check.counts
    detail = " ".join(f"{key}={value}" for key, value in gaps.items())
    status = (
        "failed"
        if gaps["missing_results"]
        or gaps["missing_closing"]
        or gaps["duplicate_races"]
        or gaps["unpublished"]
        else "success"
    )
    # 取り逃した締切前オッズは欠測として件数だけ残し、後から埋めない。
    report.add(
        fetched=0,
        registered=gaps["missed_odds"],
        status=status,
        detail=detail,
    )
    for gap in check.gaps:
        report.add(
            stadium=gap.stadium, race=gap.race, status="failed", detail=gap.detail
        )


def morning_program(report: JobReport) -> None:
    day = today_jst()
    report.day = day
    with crawl_runtime() as (engine, root, fetcher):
        fetch_open_api(report, engine, root, fetcher, day, today=True)
        with Session(engine) as session:
            stadiums = racing_stadiums(session, day)
        fetch_meeting_schedules(report, engine, root, fetcher, day, stadiums)
        for stadium in stadiums:
            with Session(engine) as session:
                general = general_grade(session, day, stadium)
            if general:
                # 一般戦の特記事項と得点率は提供されず、データなしの画面になる。
                report.add(
                    stadium=stadium,
                    status="skipped",
                    detail="information pointrank general_grade",
                )
            else:
                for page in ("information", "pointrank"):
                    fetch_official(
                        report, engine, root, fetcher, day, stadium, None, page
                    )
            for race in _races(engine, day, stadium) or list(range(1, 13)):
                fetch_official(
                    report, engine, root, fetcher, day, stadium, race, "racelist"
                )


def morning_detail(report: JobReport) -> None:
    day = today_jst()
    report.day = day
    with crawl_runtime() as (engine, root, fetcher):
        with Session(engine) as session:
            stadiums = racing_stadiums(session, day)
            missing = [s for s in stadiums if not meeting_registered(session, day, s)]
        # morning-program が節を登録する前でも前検を保存できるよう、未登録の節を補う。
        failed: set[int | None] = set()
        if missing:
            before = len(report.events)
            fetch_meeting_schedules(report, engine, root, fetcher, day, missing)
            failed = {e.stadium for e in report.events[before:] if e.status == "failed"}
        for stadium in stadiums:
            with Session(engine) as session:
                registered = meeting_registered(session, day, stadium)
            if registered:
                fetch_official(
                    report, engine, root, fetcher, day, stadium, None, "rankingmotor"
                )
            elif stadium not in failed and None not in failed:
                report.add(
                    stadium=stadium,
                    status="failed",
                    detail="節未登録。rankingmotor を取得できません",
                )
            fetch_stadium_pages(
                report,
                engine,
                root,
                fetcher,
                day,
                stadium,
                _races(engine, day, stadium),
                stadium_morning_keys(stadium),
            )


def monthly_period(report: JobReport) -> None:
    day = today_jst()
    report.day = day
    with crawl_runtime() as (engine, root, fetcher):
        for half in (1, 2):
            try:
                fid = collect_official_page(
                    engine,
                    root,
                    fetcher,
                    date(day.year, 1 if half == 1 else 7, 1),
                    None,
                    None,
                    "racer_period",
                    period=(day.year, half),
                    resume=False,
                )
                report.add(
                    fetched=1,
                    registered=1,
                    status="success",
                    detail=f"{day.year} half={half} fetch_id={fid}",
                )
            except Exception as exc:
                report.add(
                    status="failed",
                    detail=f"{day.year} half={half} {type(exc).__name__}",
                )
