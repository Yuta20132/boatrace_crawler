from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.open_api import TODAY_URL, source_url
from boatrace_crawler.parsers.archive import year_members
from boatrace_crawler.parsers.open_api import parse_daily
from boatrace_crawler.parsers.open_api.legacy import parse_legacy
from boatrace_crawler.parsers.open_api.models import Race
from boatrace_crawler.repositories.attempts import completed, finish, start
from boatrace_crawler.repositories.daily import save_daily
from boatrace_crawler.repositories.source_fetch import daily_fetches
from boatrace_crawler.services.locking import job_lock
from boatrace_crawler.services.publication import publish_fetch, register_fetch
from boatrace_crawler.storage.raw_storage import (
    RawSnapshot,
    load_metadata,
    read_raw,
    save_raw,
    write_metadata,
)

_DOWNLOAD_STEP = 1024 * 1024


def _progress(message: str) -> None:
    # docker compose run -T でも端末にすぐ出すため、1行ごとにflushする。
    print(message, flush=True)


def _download_progress(day: date) -> Callable[[int, int | None], None]:
    state = {"mark": 0}

    def report(received: int, total: int | None) -> None:
        if received <= 0:
            return
        mark = received // _DOWNLOAD_STEP
        done = total is not None and received >= total
        if mark <= state["mark"] and not done:
            return
        state["mark"] = max(state["mark"], mark)
        if total is None:
            _progress(f"{day} archive_zip download {received} bytes")
        else:
            _progress(f"{day} archive_zip download {received}/{total} bytes")

    return report


@dataclass
class Counts:
    stadium_days: int = 0
    races: int = 0
    entries: int = 0
    missing_previews: int = 0
    pending_results: int = 0
    missing_payouts: int = 0

    def add(self, races: list[Race]) -> None:
        self.stadium_days += len({race.stadium_number for race in races})
        for race in races:
            self.races += 1
            self.entries += len(race.entries)
            self.missing_previews += len(race.entries) - sum(
                p.exhibition_time_sec is not None for p in race.previews
            )
            self.pending_results += race.result is None
            self.missing_payouts += race.result is not None and not race.result.payouts


def _validate(raw: RawSnapshot, day: date, source: str) -> None:
    allowed = {source_url(source, day)}
    if source == "open_api":
        allowed.add(TODAY_URL)
    if raw.source_kind != source or raw.source_url not in allowed:
        raise ValueError(f"取得URLが対象日と一致しません {raw.raw_path}")


def _queue(
    sessions: sessionmaker[Session], root: Path, day: date, source: str
) -> list[tuple[int, RawSnapshot, bool]]:
    folder = root / source / day.isoformat()
    suffix = "zip" if source == "archive_zip" else "json"
    for path in sorted(folder.glob(f"*.{suffix}.meta.json")):
        snapshot = load_metadata(root, path, source)
        _validate(snapshot, day, source)
        register_fetch(sessions, snapshot)
    with sessions() as session:
        queue = daily_fetches(session, day, source)
    pending = None
    for fid, raw, done in queue:
        _validate(raw, day, source)
        if not done and pending is None:
            pending = fid
        elif done and pending is not None:
            raise ValueError(
                f"{day} fetch_id={pending}: 後続の fetch_id={fid} が公開済みのため遅延投入を停止しました"
            )
    return queue


def _publish(
    sessions: sessionmaker[Session], root: Path, day: date, raw: RawSnapshot, fid: int
) -> Counts:
    source = raw.source_kind
    with sessions.begin() as session:
        attempt = start(session, source, day, "import", raw.source_url, fid)
    counts = Counts()
    try:
        body = read_raw(root, raw)

        def save(session: Session) -> None:
            if source == "archive_zip":
                days = (date(day.year + 1, 1, 1) - date(day.year, 1, 1)).days
                _progress(f"{day} archive_zip importing {days} days")
                index = 0
                for member_day, name, races in year_members(body, day.year):
                    member = start(
                        session, source, member_day, name, raw.source_url, fid
                    )
                    save_daily(session, member_day, races, fid)
                    counts.add(races)
                    finish(session, member, "success" if races else "no_event")
                    index += 1
                    # 一括トランザクション中でも保存済みの日を端末へ出す。失敗時は従来どおりロールバックする。
                    _progress(
                        f"{day} archive_zip {member_day} saved races={len(races)} {index}/{days}"
                    )
            else:
                races = (
                    parse_legacy(body, day, source)
                    if source in ("programs_v3", "results_v2")
                    else parse_daily(body, day)
                )
                save_daily(session, day, races, fid)
                counts.add(races)
            finish(
                session,
                attempt,
                "success" if counts.races else "no_event",
                size=len(body),
            )

        publish_fetch(sessions, fid, save)
    except Exception as exc:
        with sessions.begin() as session:
            finish(session, attempt, "failed", error=type(exc).__name__)
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        raise ValueError(f"{day} fetch_id={fid} {raw.raw_path}: {reason}") from exc
    return counts


def import_day(
    engine: Engine, root: Path, day: date, source: str = "open_api"
) -> list[int]:
    if source == "archive_zip":
        day = day.replace(month=1, day=1)
    source_url(source, day)
    with job_lock(engine, f"open_api:{engine.url.database}:{day}") as sessions:
        queue = _queue(sessions, root, day, source)
        if not queue:
            raise ValueError(f"{day}: 取得履歴または取得情報のある原文がありません")
        published = []
        for fid, raw, done in queue:
            if not done:
                _publish(sessions, root, day, raw, fid)
                published.append(fid)
        return published


def collect_day(
    engine: Engine,
    root: Path,
    day: date,
    source: str,
    fetcher: HttpFetcher,
    *,
    today: bool = False,
    resume: bool = True,
    force: bool = False,
    raw_only: bool = False,
) -> tuple[int, Counts | None]:
    if today and source != "open_api":
        raise ValueError("today.json はopen_apiのみ指定可能です")
    if source == "archive_zip" and (day.month, day.day) != (1, 1):
        raise ValueError("年別ZIPの保存日は対象年の1月1日です")
    url = TODAY_URL if today else source_url(source, day)
    target = "fetch-raw" if raw_only else ("backfill" if resume else "open-api")
    with job_lock(engine, f"open_api:{engine.url.database}:{day}") as sessions:
        with sessions.begin() as session:
            attempt = start(session, source, day, target, url)
        fid = http = size = None
        try:
            queue = [] if raw_only else _queue(sessions, root, day, source)
            counts = None
            for existing, raw, done in queue:
                if not done:
                    fid = existing
                    counts = _publish(sessions, root, day, raw, fid)
            if resume and not force and queue:
                last = queue[-1][0]
                with sessions.begin() as session:
                    if counts is not None or completed(session, last):
                        status = (
                            "skipped"
                            if counts is None
                            else ("success" if counts.races else "no_event")
                        )
                        finish(session, attempt, status, fid=last)
                        return last, counts
            fid = None
            if source == "archive_zip":
                _progress(f"{day} archive_zip downloading {url}")
                fetched = fetcher.get(url, progress=_download_progress(day))
                _progress(f"{day} archive_zip downloaded {len(fetched.body)} bytes")
            else:
                fetched = fetcher.get(url)
            http = 200
            size = len(fetched.body)
            raw = save_raw(
                root, source, day, fetched, "zip" if source == "archive_zip" else "json"
            )
            write_metadata(root, raw)
            fid = register_fetch(sessions, raw)
            if raw_only:
                with sessions.begin() as session:
                    finish(session, attempt, "success", fid=fid, http=http, size=size)
                return fid, None
            counts = _publish(sessions, root, day, raw, fid)
            with sessions.begin() as session:
                finish(
                    session,
                    attempt,
                    "success" if counts.races else "no_event",
                    fid=fid,
                    http=http,
                    size=size,
                )
            return fid, counts
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError):
                http = exc.response.status_code
                size = len(exc.response.content)
            with sessions.begin() as session:
                finish(
                    session,
                    attempt,
                    "failed",
                    fid=fid,
                    http=http,
                    size=size,
                    error=type(exc).__name__,
                )
            raise
