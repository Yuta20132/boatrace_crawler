"""大村の予測用に、全国ジョブの実行時間に依存せず直前情報を収集する。"""

import argparse
import time
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.config import JobSettings
from boatrace_crawler.jobs.collect import fetch_official
from boatrace_crawler.jobs.runner import JobReport, job_lock, run_job
from boatrace_crawler.jobs.runtime import crawl_runtime, now_jst, now_utc
from boatrace_crawler.repositories.odds import deadline, targets

STADIUM = 24


def ready(session: Session, rid: int, now: datetime) -> bool:
    params = {"rid": rid, "now": now}
    weather = session.execute(
        text("""
        SELECT w.wind_direction_number, w.wind_speed_mps, w.water_temperature_c, w.wave_height_cm
        FROM race_weather w JOIN source_fetches f ON f.id=w.fetch_id
        WHERE w.race_id=:rid AND w.phase='preview'
        AND f.available_at_utc<=:now AND f.fetched_at_utc<=:now
        ORDER BY f.available_at_utc DESC, f.id DESC LIMIT 1
    """),
        params,
    ).first()
    if not weather or None in weather or not 1 <= weather[0] <= 17:
        return False
    rows = session.execute(
        text("""
        SELECT entry_number, exhibition_course, exhibition_time_sec, exhibition_st FROM (
          SELECT e.*, ROW_NUMBER() OVER (PARTITION BY e.entry_number
            ORDER BY f.available_at_utc DESC, f.id DESC) AS rn
          FROM entry_previews e JOIN source_fetches f ON f.id=e.fetch_id
          WHERE e.race_id=:rid AND f.available_at_utc<=:now AND f.fetched_at_utc<=:now
            AND e.exhibition_course BETWEEN 1 AND 6 AND e.exhibition_time_sec>0
            AND e.exhibition_st IS NOT NULL
        ) ranked WHERE rn=1
    """),
        params,
    ).all()
    lanes = set(range(1, 7))
    return (
        all(None not in row for row in rows)
        and {r[0] for r in rows} == lanes
        and {r[1] for r in rows} == lanes
    )


def due(session: Session, rid: int, now: datetime) -> bool:
    close = deadline(session, rid, now)
    return bool(
        close
        and timedelta(minutes=5) < close - now <= timedelta(minutes=16)
        and not ready(session, rid, now)
    )


def tick(report: JobReport) -> None:
    with crawl_runtime() as (engine, root, fetcher):
        with Session(engine) as session:
            races = targets(session, report.day, STADIUM, None)
        for race in races:
            with Session(engine) as session:
                if not due(session, race.id, now_utc()):
                    continue
            fetch_official(
                report,
                engine,
                root,
                fetcher,
                report.day,
                STADIUM,
                race.race,
                "beforeinfo",
                resume=False,
            )
            with Session(engine) as session:
                if not ready(session, race.id, now_utc()):
                    report.add(
                        stadium=STADIUM,
                        race=race.race,
                        status="skipped",
                        detail="incomplete_preview",
                    )
        if not report.events:
            report.add(status="skipped", detail="no_targets")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["once", "serve", "health"])
    action = parser.parse_args().action
    settings = JobSettings()
    pulse = settings.job_log_dir / "omura-preview.ok"
    if action == "health":
        raise SystemExit(
            0
            if pulse.exists() and 0 <= time.time() - pulse.stat().st_mtime < 210
            else 1
        )
    if action == "once":
        raise SystemExit(run_job("omura-preview", now_jst().date(), tick))
    with job_lock("omura-preview-service", settings.job_lock_dir):
        while True:
            start = time.monotonic()
            local = now_jst()
            if local.hour < 6 or not run_job("omura-preview", local.date(), tick):
                pulse.parent.mkdir(parents=True, exist_ok=True)
                pulse.touch()
            time.sleep(max(5, 60 - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
