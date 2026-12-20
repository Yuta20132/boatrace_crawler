import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from boatrace_crawler.clients.open_api import today_jst
from boatrace_crawler.config import JobSettings, RawSettings
from boatrace_crawler.jobs.query import last_open_api_available, missed_odds
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.jobs.runtime import crawl_runtime, now_jst, now_utc
from boatrace_crawler.jobs.select import in_operating_hours


def _fail_streak(log_dir: Path, job: str) -> int:
    path = log_dir / "jobs.jsonl"
    if not path.exists():
        return 0
    streak = 0
    for line in reversed(path.read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("job") != job:
            continue
        if row.get("status") == "failed":
            streak += 1
            continue
        break
    return streak


def monitor(report: JobReport) -> None:
    settings = JobSettings()
    day = today_jst()
    report.day = day
    problems: list[str] = []
    raw_dir = RawSettings().raw_data_dir
    usage = shutil.disk_usage(raw_dir if raw_dir.exists() else Path("."))
    free_mb = usage.free // (1024 * 1024)
    report.add(status="success", detail=f"free_mb={free_mb} path={raw_dir}")
    if settings.monitor_min_free_mb is None:
        problems.append("MONITOR_MIN_FREE_MB unset")
    elif free_mb < settings.monitor_min_free_mb:
        problems.append(f"free_mb={free_mb} below {settings.monitor_min_free_mb}")
    backup_usage = shutil.disk_usage(
        settings.backup_dir if settings.backup_dir.exists() else raw_dir.parent
    )
    backup_free = backup_usage.free // (1024 * 1024)
    report.add(status="success", detail=f"backup_free_mb={backup_free}")
    if (
        settings.monitor_min_free_mb is not None
        and backup_free < settings.monitor_min_free_mb
    ):
        problems.append(
            f"backup_free_mb={backup_free} below {settings.monitor_min_free_mb}"
        )
    for job in (
        "open-api",
        "realtime",
        "daily-previous",
        "morning-program",
        "backup",
    ):
        streak = _fail_streak(settings.job_log_dir, job)
        if streak >= settings.monitor_fail_streak:
            problems.append(f"{job} fail_streak={streak}")
    with crawl_runtime() as (engine, _root, _fetcher):
        missed = missed_odds(engine, day, now_utc())
        report.add(
            registered=len(missed),
            status="success",
            detail=f"missed_scheduled_odds={len(missed)}",
        )
        if in_operating_hours(now_jst()):
            with Session(engine) as session:
                last = last_open_api_available(session, day)
            if last is None:
                problems.append("today open_api unpublished")
            else:
                age = datetime.now(UTC).replace(tzinfo=None) - last
                if age > timedelta(minutes=settings.monitor_stall_minutes):
                    problems.append(
                        f"today open_api stalled age_min={int(age.total_seconds() // 60)}"
                    )
    if problems:
        report.add(status="failed", detail="; ".join(problems))
