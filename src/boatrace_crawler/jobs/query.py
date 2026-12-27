from datetime import date, datetime, timedelta

from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from boatrace_crawler.clients.official import STADIUM_PAGES
from boatrace_crawler.jobs.select import RaceClock, exhibition_page_keys, missed_slots
from boatrace_crawler.odds_types import PAGES
from boatrace_crawler.repositories.odds import deadline, targets
from boatrace_crawler.services.collect_odds import OFFSETS


def racing_stadiums(session: Session, day: date) -> list[int]:
    return list(
        session.scalars(
            text(
                "SELECT DISTINCT stadium_number FROM races WHERE race_date=:day ORDER BY stadium_number"
            ),
            {"day": day},
        )
    )


def meeting_registered(session: Session, day: date, stadium: int) -> bool:
    return bool(
        session.scalar(
            text(
                "SELECT 1 FROM meetings WHERE stadium_number=:s AND :day BETWEEN start_date AND end_date LIMIT 1"
            ),
            {"s": stadium, "day": day},
        )
    )


def general_grade(session: Session, day: date, stadium: int) -> bool:
    # 公開済みの番組と節のグレードがすべて一般（5）のときだけ一般戦とみなす。
    params = {"s": stadium, "day": day}
    latest: dict[int, int] = {}
    for race_id, grade in session.execute(
        text("""SELECT p.race_id, p.grade_number FROM races r
        JOIN race_programs p ON p.race_id=r.id JOIN source_fetches f ON f.id=p.fetch_id
        WHERE r.race_date=:day AND r.stadium_number=:s
        AND f.available_at_utc IS NOT NULL AND p.grade_number IS NOT NULL
        ORDER BY f.fetched_at_utc DESC, f.id DESC"""),
        params,
    ):
        latest.setdefault(race_id, grade)
    grades = set(latest.values())
    grades.update(
        session.scalars(
            text("""SELECT grade_number FROM meetings WHERE stadium_number=:s
            AND :day BETWEEN start_date AND end_date AND grade_number IS NOT NULL"""),
            params,
        )
    )
    return grades == {5}


def load_races(engine: Engine, day: date, now: datetime) -> list[RaceClock]:
    clocks: list[RaceClock] = []
    with engine.connect() as connection:
        session = Session(bind=connection)
        for stadium in racing_stadiums(session, day):
            for target in targets(session, day, stadium, None):
                clocks.append(
                    _clock(session, target.id, day, stadium, target.race, now)
                )
    return clocks


def _stadium_exhibition_ready(session: Session, race_id: int, stadium: int) -> bool:
    sources = [
        STADIUM_PAGES[stadium][key]
        for key in exhibition_page_keys(stadium)
        if stadium in STADIUM_PAGES
    ]
    if not sources:
        return True
    for source in sources:
        found = session.scalar(
            text("""SELECT 1 FROM original_exhibitions e
            JOIN source_fetches f ON f.id=e.fetch_id
            WHERE e.race_id=:rid AND f.available_at_utc IS NOT NULL
            AND f.source_kind=:source
            AND (e.lap_time_sec IS NOT NULL OR e.half_lap_time_sec IS NOT NULL
              OR e.turn_time_sec IS NOT NULL OR e.straight_time_sec IS NOT NULL
              OR e.exhibition_rating IS NOT NULL OR e.exhibition_rating_mark IS NOT NULL)
            LIMIT 1"""),
            {"rid": race_id, "source": source},
        )
        if not found:
            return False
    return True


def _clock(
    session: Session, race_id: int, day: date, stadium: int, race: int, now: datetime
) -> RaceClock:
    close = deadline(session, race_id, now)
    params = {"rid": race_id}
    has_exhibition = bool(
        session.scalar(
            text("""SELECT 1 FROM entry_previews ep
        JOIN source_fetches f ON f.id=ep.fetch_id
        WHERE ep.race_id=:rid AND f.available_at_utc IS NOT NULL
        AND ep.exhibition_time_sec IS NOT NULL LIMIT 1"""),
            params,
        )
    )
    beforeinfo_ready = bool(
        session.scalar(
            text("""SELECT 1 FROM entry_previews ep
        JOIN source_fetches f ON f.id=ep.fetch_id
        WHERE ep.race_id=:rid AND f.source_kind='beforeinfo'
        AND f.available_at_utc IS NOT NULL
        AND ep.exhibition_time_sec IS NOT NULL LIMIT 1"""),
            params,
        )
    )
    result_ready = bool(
        session.scalar(
            text("""SELECT 1 FROM race_results rr
        JOIN source_fetches f ON f.id=rr.fetch_id
        WHERE rr.race_id=:rid AND f.available_at_utc IS NOT NULL
        AND rr.result_status IN ('finished','void','cancelled') LIMIT 1"""),
            params,
        )
    )
    closing_pages = set(
        session.scalars(
            text("""SELECT o.page_kind FROM odds_snapshots o
        JOIN source_fetches f ON f.id=o.fetch_id
        WHERE o.race_id=:rid AND o.is_closing=1 AND f.available_at_utc IS NOT NULL"""),
            params,
        )
    )
    cancelled_pages = set(
        session.scalars(
            text("""SELECT a.source_kind FROM collection_attempts a
        JOIN source_fetches f ON f.id=a.fetch_id
        WHERE a.target_date=:day AND a.stadium_number=:stadium AND a.race_number=:race
          AND a.status='no_event' AND f.available_at_utc IS NOT NULL"""),
            {"day": day, "stadium": stadium, "race": race},
        )
    )
    closing_pages |= cancelled_pages
    scheduled_slots = {
        (page, slot)
        for page, slot in session.execute(
            text("""SELECT o.page_kind, o.scheduled_at_utc FROM odds_snapshots o
        JOIN source_fetches f ON f.id=o.fetch_id
        WHERE o.race_id=:rid AND o.scheduled_at_utc IS NOT NULL
        AND f.available_at_utc IS NOT NULL"""),
            params,
        )
    }
    if close:
        scheduled_slots.update(
            (page, close - timedelta(minutes=minutes))
            for page in cancelled_pages
            for minutes in OFFSETS
        )
    result_checked_at = None
    if close and now >= close and not result_ready:
        result_checked_at = session.scalar(
            text("""SELECT MAX(started_at_utc) FROM collection_attempts
        WHERE source_kind='raceresult' AND target_date=:day
          AND stadium_number=:stadium AND race_number=:race"""),
            {"day": day, "stadium": stadium, "race": race},
        )
    return RaceClock(
        race_id,
        day,
        stadium,
        race,
        close,
        has_exhibition,
        beforeinfo_ready,
        _stadium_exhibition_ready(session, race_id, stadium),
        result_ready,
        closing_pages,
        scheduled_slots,
        result_checked_at,
    )


def missed_odds(
    engine: Engine, day: date, now: datetime
) -> list[tuple[int, int, datetime]]:
    missed: list[tuple[int, int, datetime]] = []
    for race in load_races(engine, day, now):
        have = {slot for page, slot in race.scheduled_slots if page == "odds3t"}
        for slot in missed_slots(race.close, now, have):
            missed.append((race.stadium, race.race, slot))
    return missed


def previous_day_gaps(engine: Engine, day: date, now: datetime) -> dict[str, int]:
    with engine.connect() as connection:
        session = Session(bind=connection)
        races = session.scalar(
            text("SELECT COUNT(*) FROM races WHERE race_date=:day"), {"day": day}
        )
        missing_results = session.scalar(
            text("""SELECT COUNT(*) FROM races r WHERE r.race_date=:day
        AND NOT EXISTS(SELECT 1 FROM race_results rr JOIN source_fetches f ON f.id=rr.fetch_id
          WHERE rr.race_id=r.id AND f.available_at_utc IS NOT NULL
          AND rr.result_status IN ('finished','void','cancelled'))"""),
            {"day": day},
        )
        missing_closing = session.scalar(
            text("""SELECT COUNT(*) FROM races r WHERE r.race_date=:day
        AND NOT EXISTS(SELECT 1 FROM odds_snapshots o JOIN source_fetches f ON f.id=o.fetch_id
          WHERE o.race_id=r.id AND o.page_kind='odds3t' AND o.is_closing=1
          AND f.available_at_utc IS NOT NULL)"""),
            {"day": day},
        )
        unpublished = session.scalar(
            text(
                "SELECT COUNT(*) FROM source_fetches WHERE available_at_utc IS NULL AND raw_path LIKE :part"
            ),
            {"part": f"%/{day.isoformat()}/%"},
        )
        duplicate_races = session.scalar(
            text("""SELECT COUNT(*) FROM (
          SELECT race_date, stadium_number, race_number FROM races
          WHERE race_date=:day GROUP BY race_date, stadium_number, race_number HAVING COUNT(*)>1
        ) d"""),
            {"day": day},
        )
    missed = missed_odds(engine, day, now)
    return {
        "races": int(races or 0),
        "missing_results": int(missing_results or 0),
        "missing_closing": int(missing_closing or 0),
        "unpublished": int(unpublished or 0),
        "duplicate_races": int(duplicate_races or 0),
        "missed_odds": len(missed),
        "pages": len(PAGES),
    }


def last_open_api_available(session: Session, day: date) -> datetime | None:
    # 番組は変更時だけ追記する。変更のない成功取得も公開済みなら更新とみなす。
    return session.scalar(
        text("""SELECT MAX(available_at_utc) FROM source_fetches
        WHERE source_kind='open_api' AND available_at_utc IS NOT NULL
        AND raw_path LIKE :path"""),
        {"path": f"open_api/{day.isoformat()}/%"},
    )
