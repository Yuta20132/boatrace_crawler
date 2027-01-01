"""多摩川の予測用に、全国ジョブの実行時間に依存せず直前情報を収集する。"""

import argparse
import time
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.config import JobSettings
from boatrace_crawler.jobs.collect import fetch_official
from boatrace_crawler.jobs.omura_preview import ready
from boatrace_crawler.jobs.runner import JobReport, job_lock, run_job
from boatrace_crawler.jobs.runtime import crawl_runtime, now_jst, now_utc
from boatrace_crawler.repositories.odds import deadline, targets

STADIUM = 5


def missing(session: Session, rid: int, now: datetime) -> list[str]:
    close = deadline(session, rid, now)
    if not close or not timedelta(minutes=5) < close - now <= timedelta(minutes=16):
        return []
    pages = [] if ready(session, rid, now) else ["beforeinfo"]
    count = session.scalar(
        text("""
        SELECT COUNT(DISTINCT e.entry_number)
        FROM original_exhibitions e JOIN source_fetches f ON f.id=e.fetch_id
        WHERE e.race_id=:rid AND e.entry_number BETWEEN 1 AND 6
          AND f.available_at_utc<=:now AND f.fetched_at_utc<=:now
          AND e.lap_time_sec>0 AND e.turn_time_sec>0 AND e.straight_time_sec>0
    """),
        {"rid": rid, "now": now},
    )
    if count != 6:
        pages.append("tamagawa_race")
    return pages


def tick(report: JobReport) -> None:
    with crawl_runtime() as (engine, root, fetcher):
        with Session(engine) as session:
            races = targets(session, report.day, STADIUM, None)
        for race in races:
            with Session(engine) as session:
                pages = missing(session, race.id, now_utc())
            for page in pages:
                fetch_official(
                    report,
                    engine,
                    root,
                    fetcher,
                    report.day,
                    STADIUM,
                    race.race,
                    page,
                    resume=False,
                )
        if not report.events:
            report.add(status="skipped", detail="no_targets")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["once", "serve", "health"])
    action = parser.parse_args().action
    settings = JobSettings()
    pulse = settings.job_log_dir / "tamagawa-preview.ok"
    if action == "health":
        raise SystemExit(
            0
            if pulse.exists() and 0 <= time.time() - pulse.stat().st_mtime < 210
            else 1
        )
    if action == "once":
        raise SystemExit(run_job("tamagawa-preview", now_jst().date(), tick))
    with job_lock("tamagawa-preview-service", settings.job_lock_dir):
        while True:
            start = time.monotonic()
            local = now_jst()
            if local.hour < 6 or not run_job("tamagawa-preview", local.date(), tick):
                pulse.parent.mkdir(parents=True, exist_ok=True)
                pulse.touch()
            time.sleep(max(5, 30 - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
