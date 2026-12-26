import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.odds_types import PAGES
from boatrace_crawler.parsers.odds import OddsSnapshot, Trifecta


@dataclass(frozen=True)
class Target:
    id: int
    day: date
    stadium: int
    race: int


def targets(
    session: Session, day: date, stadium: int, race: int | None
) -> list[Target]:
    rows = session.execute(
        text("""SELECT id,race_number FROM races WHERE race_date=:day AND stadium_number=:stadium
        AND (:race IS NULL OR race_number=:race) ORDER BY race_number"""),
        dict(day=day, stadium=stadium, race=race),
    )
    return [Target(row.id, day, stadium, row.race_number) for row in rows]


def deadline(session: Session, rid: int, at: datetime) -> datetime | None:
    return session.scalar(
        text("""SELECT p.closed_at_utc FROM race_programs p
    JOIN source_fetches f ON f.id=p.fetch_id
    WHERE p.race_id=:rid AND f.available_at_utc<=:at AND f.fetched_at_utc<=:at
    ORDER BY f.fetched_at_utc DESC, p.fetch_id DESC LIMIT 1"""),
        dict(rid=rid, at=at),
    )


def live_fetch(session: Session, rid: int, page: str, at: datetime) -> int | None:
    """予測時点までに利用可能だった最新の発売中の版（日時はUTC）。"""
    if at.utcoffset() is None:
        raise ValueError("予測時刻にはタイムゾーンが必要です")
    at = at.astimezone(UTC).replace(tzinfo=None)
    close = deadline(session, rid, at)
    if close is None:
        return None
    return session.scalar(
        text("""SELECT o.fetch_id FROM odds_snapshots o JOIN source_fetches f ON f.id=o.fetch_id
      WHERE o.race_id=:rid AND o.page_kind=:page AND o.is_closing=0
      AND f.available_at_utc<=:at AND f.fetched_at_utc<=:at
      AND f.available_at_utc<LEAST(o.deadline_at_utc,:close)
      AND f.fetched_at_utc<LEAST(o.deadline_at_utc,:close)
      AND (o.scheduled_at_utc IS NULL OR o.scheduled_at_utc<=f.fetched_at_utc)
      ORDER BY f.fetched_at_utc DESC,o.fetch_id DESC LIMIT 1"""),
        dict(rid=rid, page=page, at=at, close=close),
    )


def no_event_fetch(session: Session, rid: int, page: str) -> int | None:
    # 中止でオッズが無い画面。親行を作らず、公開済みの取得履歴で再取得を止める。
    return session.scalar(
        text("""SELECT a.fetch_id FROM collection_attempts a
      JOIN source_fetches f ON f.id=a.fetch_id
      JOIN races r ON r.id=:rid
      WHERE a.source_kind=:page AND a.target_date=r.race_date
        AND a.stadium_number=r.stadium_number AND a.race_number=r.race_number
        AND a.status='no_event' AND f.available_at_utc IS NOT NULL
      ORDER BY f.fetched_at_utc DESC, a.fetch_id DESC LIMIT 1"""),
        dict(rid=rid, page=page),
    )


def existing(
    session: Session, rid: int, page: str, slot: datetime | None, close: datetime | None
) -> int | None:
    # 締切変更前に取得した同じ「何分前」の枠も再取得しない。
    return session.scalar(
        text("""SELECT o.fetch_id FROM odds_snapshots o JOIN source_fetches f ON f.id=o.fetch_id
      WHERE o.race_id=:rid AND o.page_kind=:page AND f.available_at_utc IS NOT NULL
      AND ((:slot IS NULL AND o.is_closing=1) OR o.scheduled_at_utc=:slot
        OR TIMESTAMPDIFF(SECOND,o.scheduled_at_utc,o.deadline_at_utc)=TIMESTAMPDIFF(SECOND,:slot,:close))
      ORDER BY f.fetched_at_utc DESC,o.fetch_id DESC LIMIT 1"""),
        dict(rid=rid, page=page, slot=slot, close=close),
    )


def save_odds(
    session: Session,
    rid: int,
    fid: int,
    page: str,
    snapshot: OddsSnapshot,
    slot: datetime | None,
    close: datetime | None,
) -> None:
    if snapshot.cancelled:
        raise ValueError("中止レースのオッズ観測は保存しません")
    if (
        session.scalar(
            text("SELECT source_kind FROM source_fetches WHERE id=:fid"), dict(fid=fid)
        )
        != page
    ):
        raise ValueError("画面と取得元が異なります")
    lanes = set(
        session.scalars(
            text("SELECT entry_number FROM race_entries WHERE race_id=:rid"),
            dict(rid=rid),
        )
    )
    rows = []
    bets = set()
    for entry in snapshot.entries:
        if isinstance(entry, Trifecta):
            bet = "trifecta"
            key = (entry.first_entry, entry.second_entry, entry.third_entry)
        else:
            bet = entry.bet_type
            key = tuple(map(int, re.split("[-=]", entry.combination)))
        if len(set(key)) != len(key) or not lanes.issuperset(key):
            raise ValueError(f"出走枠と組番が一致しません {key}")
        bets.add(bet)
        rows.append(dict(rid=rid, fid=fid, **entry.model_dump()))
    if bets != set(PAGES[page]):
        raise ValueError("画面と賭式が一致しません")
    stamp = snapshot.source_updated_at_utc
    session.execute(
        text("""INSERT INTO odds_snapshots
    (race_id,fetch_id,page_kind,scheduled_at_utc,deadline_at_utc,is_closing,source_updated_at_utc)
    VALUES (:rid,:fid,:page,:slot,:close,:closing,:stamp)"""),
        dict(
            rid=rid,
            fid=fid,
            page=page,
            slot=slot,
            close=close,
            closing=snapshot.is_closing,
            stamp=stamp.replace(tzinfo=None) if stamp else None,
        ),
    )
    if page == "odds3t":
        sql = """INSERT INTO trifecta_odds (race_id,fetch_id,first_entry,second_entry,third_entry,odds,raw_odds)
        VALUES (:rid,:fid,:first_entry,:second_entry,:third_entry,:odds,:raw_odds)"""
    else:
        sql = """INSERT INTO other_odds (race_id,fetch_id,bet_type,combination,odds,minimum_odds,maximum_odds,raw_odds)
        VALUES (:rid,:fid,:bet_type,:combination,:odds,:minimum_odds,:maximum_odds,:raw_odds)"""
    session.execute(text(sql), rows)
