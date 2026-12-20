import fcntl
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from boatrace_crawler.config import JobSettings


@dataclass
class JobEvent:
    job: str
    day: str
    stadium: int | None
    race: int | None
    fetched: int
    registered: int
    elapsed_ms: int
    status: str
    detail: str = ""


@dataclass
class JobReport:
    job: str
    day: date
    started_at_utc: datetime
    events: list[JobEvent] = field(default_factory=list)
    fetched: int = 0
    registered: int = 0
    failed: int = 0
    skipped: int = 0

    def add(
        self,
        *,
        stadium: int | None = None,
        race: int | None = None,
        fetched: int = 0,
        registered: int = 0,
        status: str,
        detail: str = "",
        elapsed_ms: int = 0,
    ) -> None:
        self.events.append(
            JobEvent(
                self.job,
                self.day.isoformat(),
                stadium,
                race,
                fetched,
                registered,
                elapsed_ms,
                status,
                detail,
            )
        )
        self.fetched += fetched
        self.registered += registered
        if status == "failed":
            self.failed += 1
        elif status == "skipped":
            self.skipped += 1


class OverlapError(Exception):
    """同じジョブが実行中。"""


@contextmanager
def job_lock(name: str, lock_dir: Path) -> Iterator[None]:
    lock_dir.mkdir(parents=True, exist_ok=True)
    path = lock_dir / f"{name}.lock"
    handle = path.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise OverlapError(name) from exc
    try:
        yield
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def write_report(
    report: JobReport, log_dir: Path, elapsed_ms: int, status: str
) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    finished = datetime.now(UTC)
    summary = {
        "job": report.job,
        "day": report.day.isoformat(),
        "started_at_utc": report.started_at_utc.isoformat(),
        "finished_at_utc": finished.isoformat(),
        "fetched": report.fetched,
        "registered": report.registered,
        "failed": report.failed,
        "skipped": report.skipped,
        "elapsed_ms": elapsed_ms,
        "status": status,
        "events": [asdict(event) for event in report.events],
    }
    path = log_dir / "jobs.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(summary, ensure_ascii=False) + "\n")
    print(
        f"{report.day} job={report.job} fetched={report.fetched} "
        f"registered={report.registered} failed={report.failed} "
        f"skipped={report.skipped} elapsed_ms={elapsed_ms} status={status}"
    )
    for event in report.events:
        target = ""
        if event.stadium is not None:
            target += f" stadium={event.stadium:02d}"
        if event.race is not None:
            target += f" race={event.race}"
        extra = f" {event.detail}" if event.detail else ""
        print(
            f"{event.day} job={event.job}{target} fetched={event.fetched} "
            f"registered={event.registered} elapsed_ms={event.elapsed_ms} "
            f"status={event.status}{extra}"
        )


def run_job(name: str, day: date, body) -> int:
    settings = JobSettings()
    started = time.monotonic()
    started_at = datetime.now(UTC)
    report = JobReport(name, day, started_at)
    try:
        with job_lock(name, settings.job_lock_dir):
            body(report)
    except OverlapError:
        elapsed = int((time.monotonic() - started) * 1000)
        report.add(status="skipped", detail="overlapping")
        write_report(report, settings.job_log_dir, elapsed, "skipped")
        return 0
    except Exception as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        report.add(status="failed", detail=type(exc).__name__)
        write_report(report, settings.job_log_dir, elapsed, "failed")
        raise
    elapsed = int((time.monotonic() - started) * 1000)
    status = "failed" if report.failed else "success"
    write_report(report, settings.job_log_dir, elapsed, status)
    return 1 if report.failed else 0
