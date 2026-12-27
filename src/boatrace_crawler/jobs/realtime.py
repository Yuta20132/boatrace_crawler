from sqlalchemy.orm import Session

from boatrace_crawler.clients.open_api import today_jst
from boatrace_crawler.jobs.collect import (
    fetch_odds,
    fetch_official,
    fetch_open_api,
    fetch_stadium_pages,
    stadium_exhibition_keys,
)
from boatrace_crawler.jobs.query import load_races
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.jobs.runtime import crawl_runtime, now_jst, now_utc
from boatrace_crawler.jobs.select import in_operating_hours, plan_realtime
from boatrace_crawler.repositories.odds import targets


def open_api_tick(report: JobReport) -> None:
    now = now_jst()
    day = today_jst()
    report.day = day
    if not in_operating_hours(now):
        report.add(status="skipped", detail="outside_operating_hours")
        return
    with crawl_runtime() as (engine, root, fetcher):
        fetch_open_api(report, engine, root, fetcher, day, today=True)


def realtime_tick(report: JobReport) -> None:
    """毎分、DB上の締切からオッズ・展示・締切後の未公開分を選ぶ。過ぎた予定枠は取得しない。"""
    now_local = now_jst()
    day = today_jst()
    report.day = day
    if not in_operating_hours(now_local):
        report.add(status="skipped", detail="outside_operating_hours")
        return
    now = now_utc()
    with crawl_runtime() as (engine, root, fetcher):
        races = load_races(engine, day, now)
        actions = plan_realtime(now, races)
        targets_by_key = {}
        with Session(engine) as session:
            for race in races:
                rows = targets(session, day, race.stadium, race.race)
                if rows:
                    targets_by_key[race.stadium, race.race] = rows[0]
        not_closed: set[tuple[int, int]] = set()
        for action in actions:
            key = (action.stadium, action.race)
            if action.kind == "odds_closing" and key in not_closed:
                # 同じレースの他画面も発売中とみなし、次回の実行で確認する。
                continue
            if action.kind == "odds_scheduled":
                target = targets_by_key.get((action.stadium, action.race))
                if target is None:
                    continue
                fetch_odds(
                    report,
                    engine,
                    root,
                    fetcher,
                    target,
                    action.page or "odds3t",
                    "scheduled",
                    realtime=True,
                )
            elif action.kind == "odds_closing":
                target = targets_by_key.get((action.stadium, action.race))
                if target is None:
                    continue
                outcome = fetch_odds(
                    report,
                    engine,
                    root,
                    fetcher,
                    target,
                    action.page or "odds3t",
                    "closing",
                    realtime=True,
                )
                if outcome == "not_closed_yet":
                    not_closed.add(key)
            elif action.kind == "beforeinfo":
                fetch_official(
                    report,
                    engine,
                    root,
                    fetcher,
                    day,
                    action.stadium,
                    action.race,
                    "beforeinfo",
                )
            elif action.kind == "raceresult":
                fetch_official(
                    report,
                    engine,
                    root,
                    fetcher,
                    day,
                    action.stadium,
                    action.race,
                    "raceresult",
                )
            elif action.kind == "stadium_exhibition":
                fetch_stadium_pages(
                    report,
                    engine,
                    root,
                    fetcher,
                    day,
                    action.stadium,
                    [action.race],
                    stadium_exhibition_keys(action.stadium),
                )
        if not actions:
            report.add(status="skipped", detail="no_targets")
