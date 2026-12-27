from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.official import odds_url
from boatrace_crawler.parsers.odds import parse_odds
from boatrace_crawler.repositories.attempts import finish, start
from boatrace_crawler.repositories.odds import (
    Target,
    deadline,
    existing,
    no_event_fetch,
    save_odds,
)
from boatrace_crawler.services.collect_raw import collect_odds
from boatrace_crawler.services.locking import job_lock
from boatrace_crawler.services.publication import publish_fetch, register_fetch
from boatrace_crawler.storage.raw_storage import load_metadata, read_raw, write_metadata

OFFSETS = (10, 5, 1)
# 全国公式の応答は約8〜11秒かかる。残り時間がこれ未満なら予定取得を始めない。
FETCH_BUDGET = timedelta(seconds=11)
# 締切直後の発売中表示と、10分ごとの番組更新を待つ締切変更を許容する。
CLOSING_GRACE = timedelta(minutes=15)


class OddsDeferred(ValueError):
    """定期実行で観測を作らずに終えた取得。次の機会か欠測として扱う。"""

    def __init__(self, reason: str, fid: int) -> None:
        super().__init__(reason)
        self.reason = reason
        self.fid = fid


def can_reach_before_close(close: datetime, now: datetime) -> bool:
    return close - now >= FETCH_BUDGET


def due(close: datetime | None, now: datetime) -> datetime | None:
    if close:
        for minutes in OFFSETS:
            slot = close - timedelta(minutes=minutes)
            if slot <= now < slot + timedelta(minutes=1):
                return slot
    return None


def collect_page(
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    target: Target,
    page: str,
    mode: str,
    *,
    force: bool = False,
    metadata: Path | None = None,
    realtime: bool = False,
) -> tuple[int | None, int]:
    """取得IDと新規明細数。対象時間外は (None, 0) を返す。

    realtime では締切直後の発売中表示と締切後に届いた予定取得を OddsDeferred にする。
    """
    day, stadium, race = target.day, target.stadium, target.race
    url = odds_url(day, stadium, race, page)
    if mode not in ("closing", "live", "scheduled") or (
        mode == "scheduled" and (force or metadata)
    ):
        raise ValueError("予定収集は再取得・手動原文指定に対応していません")
    with job_lock(engine, f"odds:{engine.url.database}:{target.id}:{page}") as sessions:
        raw = load_metadata(root, metadata, page) if metadata else None
        if raw and raw.source_url != url:
            raise ValueError("取得URLが対象と一致しません")
        now = (
            raw.fetched_at_utc.astimezone(UTC) if raw else datetime.now(UTC)
        ).replace(tzinfo=None)
        with sessions.begin() as session:
            close = deadline(session, target.id, now)
            slot = due(close, now) if mode == "scheduled" else None
            if mode == "scheduled" and slot is None:
                return None, 0
            if mode != "live" and not force and not raw:
                cached = existing(session, target.id, page, slot, close)
                if cached:
                    return cached, 0
                recorded = no_event_fetch(session, target.id, page)
                if recorded:
                    return recorded, 0
            if (
                realtime
                and mode == "scheduled"
                and close is not None
                and not can_reach_before_close(close, now)
            ):
                return None, 0
            attempt = start(session, page, day, f"{mode}:{stadium:02d}:{race}R", url)
            session.execute(
                text(
                    "UPDATE collection_attempts SET stadium_number=:s,race_number=:r WHERE id=:a"
                ),
                dict(s=stadium, r=race, a=attempt),
            )
        fid = http = size = None
        try:
            if raw is None:
                raw = collect_odds(fetcher, root, day, stadium, race, page)
                http = 200
                write_metadata(root, raw)
            fid = register_fetch(sessions, raw)
            body = read_raw(root, raw)
            size = len(body)
            snapshot = parse_odds(body, day, stadium, race, page)
            if snapshot.cancelled:
                # 公式収集の未掲載と同じく、原文は公開し観測行は作らない。
                def save_cancelled(session: Session) -> None:
                    finish(session, attempt, "no_event", fid=fid, http=http, size=size)

                if publish_fetch(sessions, fid, save_cancelled):
                    return fid, 0
                with sessions.begin() as session:
                    finish(session, attempt, "skipped", fid=fid, size=size)
                return fid, 0
            received = raw.fetched_at_utc.astimezone(UTC).replace(tzinfo=None)
            if realtime and not force and metadata is None and close is not None:
                deferred = None
                if mode == "scheduled" and snapshot.is_closing is not None:
                    # 取得中に締切が早まっていれば早い方で判定する。
                    with sessions.begin() as session:
                        checked = datetime.now(UTC).replace(tzinfo=None)
                        latest = deadline(session, target.id, max(received, checked))
                    cutoff = min(close, latest) if latest else close
                    if received >= cutoff:
                        deferred = (
                            "missed_slot",
                            "締切後に受信したため予定枠を欠測にしました",
                        )
                elif (
                    mode == "closing"
                    and snapshot.is_closing is False
                    and close <= received < close + CLOSING_GRACE
                ):
                    deferred = (
                        "not_closed_yet",
                        "締切直後のため発売中の表示です。後で再取得します",
                    )
                if deferred:
                    reason, message = deferred

                    # オッズの no_event は中止を表すため skipped を使う。観測行は作らない。
                    def save_deferred(session: Session) -> None:
                        finish(
                            session,
                            attempt,
                            "skipped",
                            fid=fid,
                            http=http,
                            size=size,
                            error=message,
                        )

                    if not publish_fetch(sessions, fid, save_deferred):
                        with sessions.begin() as session:
                            finish(session, attempt, "skipped", fid=fid, size=size)
                    raise OddsDeferred(reason, fid)
            if snapshot.is_closing is not (mode == "closing"):
                raise ValueError(f"{mode} とオッズの発売状態が一致しません")
            if mode != "closing" and (
                close is None or received >= close or (slot and received < slot)
            ):
                raise ValueError("締切前の受信を確認できません")

            def save(session: Session) -> None:
                save_odds(session, target.id, fid, page, snapshot, slot, close)
                finish(session, attempt, "success", fid=fid, http=http, size=size)

            if publish_fetch(sessions, fid, save):
                return fid, len(snapshot.entries)
            with sessions.begin() as session:
                finish(session, attempt, "skipped", fid=fid, size=size)
            return fid, 0
        except OddsDeferred:
            raise
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError):
                http = exc.response.status_code
            with sessions.begin() as session:
                finish(
                    session,
                    attempt,
                    "failed",
                    fid=fid,
                    http=http,
                    size=size,
                    error=str(exc)[:500]
                    if isinstance(exc, ValueError)
                    else type(exc).__name__,
                )
            raise
