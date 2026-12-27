from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import Engine, bindparam, text
from sqlalchemy.orm import Session

from boatrace_crawler.jobs.query import missed_odds
from boatrace_crawler.odds_types import PAGES

# 日別フォルダの1取得元が1対象になる取得元。today.json と日付別URLを同じ対象として扱う。
DAILY_SOURCES = frozenset(
    {"open_api", "archive", "archive_zip", "programs_v3", "results_v2"}
)
OFF_STATUSES = frozenset({"cancelled", "postponed"})
OFF_LABELS = ("中止", "順延")
ODDS_MODES = frozenset({"closing", "live", "scheduled"})


@dataclass(frozen=True)
class Gap:
    kind: str
    stadium: int | None = None
    race: int | None = None
    detail: str = ""


@dataclass
class PreviousDayCheck:
    counts: dict[str, int]
    gaps: list[Gap] = field(default_factory=list)


@dataclass(frozen=True)
class _Fetch:
    id: int
    source: str
    url: str
    fetched: Any
    published: bool

    @property
    def order(self) -> tuple[Any, int]:
        return (self.fetched, self.id)


@dataclass(frozen=True)
class _Attempt:
    target: str
    status: str
    stadium: int | None
    race: int | None
    error: str | None
    deferred: bool = False


def _in(sql: str, name: str):
    return text(sql).bindparams(bindparam(name, expanding=True))


def _latest_by_source(session: Session, day: date, table: str, columns: str):
    # 観測は取得元ごとに変更時だけ追記するため、取得元別の最新の公開版を見る。
    selected = ", ".join(f"t.{column}" for column in columns.split(","))
    return session.execute(
        text(f"""WITH ranked AS (
          SELECT t.race_id, {selected},
            ROW_NUMBER() OVER (PARTITION BY t.race_id, f.source_kind
              ORDER BY f.fetched_at_utc DESC, f.id DESC) AS rn
          FROM races r JOIN {table} t ON t.race_id=r.id
          JOIN source_fetches f ON f.id=t.fetch_id
          WHERE r.race_date=:day AND f.available_at_utc IS NOT NULL)
        SELECT * FROM ranked WHERE rn=1"""),
        {"day": day},
    ).all()


def cancelled_races(session: Session, day: date) -> set[int]:
    """記録済みの中止・順延の根拠があるレース。欠損からは推定しない。"""
    found: set[int] = set()
    for row in _latest_by_source(session, day, "race_programs", "day_label"):
        if row.day_label and any(label in row.day_label for label in OFF_LABELS):
            found.add(row.race_id)
    for row in _latest_by_source(
        session, day, "race_conditions", "race_status,is_cancelled"
    ):
        if row.race_status in OFF_STATUSES or row.is_cancelled:
            found.add(row.race_id)
    ran: set[int] = set()
    for row in _latest_by_source(session, day, "race_results", "result_status"):
        if row.result_status in OFF_STATUSES:
            found.add(row.race_id)
        elif row.result_status in ("finished", "void"):
            ran.add(row.race_id)
    # オッズ画面の no_event は「該当レースは中止になりました」の記録。
    # 他の画面の no_event は未掲載を表すだけなので使わない。
    found.update(
        session.scalars(
            _in(
                """SELECT DISTINCT r.id FROM collection_attempts a
            JOIN source_fetches f ON f.id=a.fetch_id
            JOIN races r ON r.race_date=a.target_date
              AND r.stadium_number=a.stadium_number AND r.race_number=a.race_number
            WHERE a.target_date=:day AND a.status='no_event'
              AND a.source_kind IN :pages AND f.source_kind=a.source_kind
              AND f.available_at_utc IS NOT NULL""",
                "pages",
            ),
            {"day": day, "pages": list(PAGES)},
        )
    )
    # 確定結果があるレースは実施済みとして通常どおり確認する。
    return found - ran


def _attempts(session: Session, day: date, sources: list[str]) -> dict[int, _Attempt]:
    attempts: dict[int, _Attempt] = {}
    rows = session.execute(
        _in(
            """SELECT fetch_id, target, status, stadium_number, race_number, error_message
        FROM collection_attempts
        WHERE source_kind IN :sources AND target_date=:day AND fetch_id IS NOT NULL
        ORDER BY id""",
            "sources",
        ),
        {"day": day, "sources": sources},
    )
    for row in rows:
        earlier = attempts.get(row.fetch_id)
        # realtime の missed_slot / not_closed_yet は理由付きの skipped で公開される。
        # 公開済み原文の再処理による理由なしの skipped とは区別する。
        deferred = (earlier is not None and earlier.deferred) or (
            row.status == "skipped" and bool(row.error_message)
        )
        attempts[row.fetch_id] = _Attempt(
            row.target,
            row.status,
            row.stadium_number,
            row.race_number,
            row.error_message,
            deferred,
        )
    return attempts


def _odds_mode(attempt: _Attempt | None) -> str | None:
    if attempt is None:
        return None
    mode = attempt.target.split(":", 1)[0]
    return mode if mode in ODDS_MODES else None


def _target_key(fetch: _Fetch, attempt: _Attempt | None) -> tuple[str, str, str]:
    if fetch.source in DAILY_SOURCES:
        return (fetch.source, "", "")
    if fetch.source in PAGES:
        return (fetch.source, _odds_mode(attempt) or "unknown", fetch.url)
    return (fetch.source, "", fetch.url)


def _unpublished_gaps(session: Session, day: date) -> tuple[list[Gap], int, int]:
    part = f"%/{day.isoformat()}/%"
    sources = list(
        session.scalars(
            text("""SELECT DISTINCT source_kind FROM source_fetches
            WHERE available_at_utc IS NULL AND raw_path LIKE :part"""),
            {"part": part},
        )
    )
    if not sources:
        return [], 0, 0
    fetches = [
        _Fetch(
            row.id,
            row.source_kind,
            row.source_url,
            row.fetched_at_utc,
            row.available_at_utc is not None,
        )
        for row in session.execute(
            _in(
                """SELECT id, source_kind, source_url, fetched_at_utc, available_at_utc
            FROM source_fetches WHERE source_kind IN :sources AND raw_path LIKE :part
            ORDER BY fetched_at_utc, id""",
                "sources",
            ),
            {"part": part, "sources": sources},
        )
    ]
    attempts = _attempts(session, day, sources)
    closing: set[tuple[str, str]] = set()
    if any(source in PAGES for source in sources):
        closing = {
            (row.page_kind, row.source_url)
            for row in session.execute(
                text("""SELECT o.page_kind, f.source_url FROM races r
                JOIN odds_snapshots o ON o.race_id=r.id
                JOIN source_fetches f ON f.id=o.fetch_id
                WHERE r.race_date=:day AND o.is_closing=1
                  AND f.available_at_utc IS NOT NULL"""),
                {"day": day},
            )
        }
    latest_published: dict[tuple[str, str, str], tuple[Any, int]] = {}
    failed: dict[tuple[str, str, str], list[_Fetch]] = defaultdict(list)
    scheduled = 0
    for fetch in fetches:
        attempt = attempts.get(fetch.id)
        key = _target_key(fetch, attempt)
        if fetch.published:
            if fetch.source in PAGES and attempt and attempt.deferred:
                # 観測行を作らない見送りは、先の失敗を解消したことにしない。
                continue
            latest_published[key] = fetch.order
            if fetch.source in PAGES and attempt and attempt.status == "no_event":
                closing.add((fetch.source, fetch.url))
        elif key[1] == "scheduled":
            # 締切前の予定枠は後から埋められない欠測。missed_odds と同じく件数だけ残す。
            scheduled += 1
        else:
            failed[key].append(fetch)
    gaps: list[Gap] = []
    recovered = 0
    for key, group in failed.items():
        last = group[-1]
        later = latest_published.get(key)
        resolved = later is not None and later > last.order
        if key[1] in ("closing", "unknown"):
            # 締切時オッズか中止の記録があれば収集側も再取得しない。
            resolved = resolved or (last.source, last.url) in closing
        if resolved:
            recovered += 1
            continue
        attempt = attempts.get(last.id)
        detail = f"unpublished source={last.source} fetch_id={last.id}"
        detail += f" attempts={len(group)}"
        if attempt:
            detail += f" target={attempt.target} attempt_status={attempt.status}"
            if attempt.error:
                detail += f" error={attempt.error}"
        else:
            detail += f" url={last.url}"
        gaps.append(
            Gap(
                "unpublished",
                attempt.stadium if attempt else None,
                attempt.race if attempt else None,
                detail,
            )
        )
    gaps.sort(key=lambda gap: (gap.stadium or 0, gap.race or 0, gap.detail))
    return gaps, recovered, scheduled


def check_previous_day(engine: Engine, day: date, now: datetime) -> PreviousDayCheck:
    with engine.connect() as connection:
        session = Session(bind=connection)
        races = session.execute(
            text("""SELECT r.id, r.stadium_number, r.race_number,
            EXISTS(SELECT 1 FROM race_results rr JOIN source_fetches f ON f.id=rr.fetch_id
              WHERE rr.race_id=r.id AND f.available_at_utc IS NOT NULL
              AND rr.result_status IN ('finished','void','cancelled')) AS has_result,
            EXISTS(SELECT 1 FROM odds_snapshots o JOIN source_fetches f ON f.id=o.fetch_id
              WHERE o.race_id=r.id AND o.page_kind='odds3t' AND o.is_closing=1
              AND f.available_at_utc IS NOT NULL) AS has_closing
            FROM races r WHERE r.race_date=:day
            ORDER BY r.stadium_number, r.race_number"""),
            {"day": day},
        ).all()
        cancelled = cancelled_races(session, day)
        gaps: list[Gap] = []
        for race in races:
            if race.id in cancelled:
                continue
            if not race.has_result:
                gaps.append(
                    Gap(
                        "missing_results",
                        race.stadium_number,
                        race.race_number,
                        "missing_results",
                    )
                )
            if not race.has_closing:
                gaps.append(
                    Gap(
                        "missing_closing",
                        race.stadium_number,
                        race.race_number,
                        "missing_closing source=odds3t",
                    )
                )
        duplicates = session.execute(
            text("""SELECT stadium_number, race_number, COUNT(*) AS n FROM races
            WHERE race_date=:day GROUP BY race_date, stadium_number, race_number
            HAVING COUNT(*)>1 ORDER BY stadium_number, race_number"""),
            {"day": day},
        ).all()
        gaps.extend(
            Gap(
                "duplicate_races",
                row.stadium_number,
                row.race_number,
                f"duplicate_races count={row.n}",
            )
            for row in duplicates
        )
        unpublished, recovered, scheduled = _unpublished_gaps(session, day)
        gaps.extend(unpublished)
    missed = missed_odds(engine, day, now)
    counts = {
        "races": len(races),
        "missing_results": sum(gap.kind == "missing_results" for gap in gaps),
        "missing_closing": sum(gap.kind == "missing_closing" for gap in gaps),
        "unpublished": len(unpublished),
        "duplicate_races": len(duplicates),
        "missed_odds": len(missed),
        "pages": len(PAGES),
        "cancelled_races": len(cancelled),
        "recovered": recovered,
        "scheduled_odds_failed": scheduled,
    }
    return PreviousDayCheck(counts, gaps)
