from dataclasses import asdict
from datetime import date

from sqlalchemy import MetaData, Table, text
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.omura import Comment, Exhibition, Rating
from boatrace_crawler.repositories.daily import _latest


def save_race(
    session: Session,
    day: date,
    race: int,
    fid: int,
    ratings: list[Rating],
    exhibitions: list[Exhibition],
) -> None:
    rid = session.scalar(
        text(
            "SELECT id FROM races WHERE race_date=:day AND race_number=:race AND stadium_number=24"
        ),
        dict(day=day, race=race),
    )
    if rid is None:
        raise ValueError("先に大村の番組を取り込んでください")
    programs = session.execute(
        text("""
        SELECT p.entry_number,p.racer_number,p.motor_number FROM entry_programs p
        JOIN source_fetches f ON f.id=p.fetch_id
        WHERE p.race_id=:rid AND f.available_at_utc IS NOT NULL
        ORDER BY f.fetched_at_utc DESC,f.id DESC
    """),
        dict(rid=rid),
    )
    expected = {}
    for lane, racer, motor in programs:
        expected.setdefault(lane, (racer, motor))
    for rating in ratings:
        racer, motor = expected.get(rating.entry_number, (None, None))
        if racer not in (None, rating.racer_number) or motor not in (
            None,
            rating.motor_number,
        ):
            raise ValueError("番組と大村の登録番号または機番が一致しません")
    for name, items in [
        ("entry_motor_ratings", ratings),
        ("original_exhibitions", exhibitions),
    ]:
        if not items:
            continue
        table = Table(
            name, MetaData(), autoload_with=session.connection(), resolve_fks=False
        )
        previous = _latest(
            session, table, [rid], ("race_id", "entry_number"), source="omura_race"
        )
        changes = []
        for item in items:
            fields = asdict(item)
            fields.pop("racer_number", None)
            fields.pop("motor_number", None)
            old = previous.get((rid, item.entry_number))
            if old is None or any(old[k] != v for k, v in fields.items()):
                changes.append(dict(fields, race_id=rid, fetch_id=fid))
        if changes:
            session.execute(table.insert(), changes)


def save_comments(
    session: Session, day: date, fid: int, comments: list[Comment]
) -> None:
    if not comments:
        return
    meetings = session.scalars(
        text(
            "SELECT id FROM meetings WHERE stadium_number=24 AND :day BETWEEN start_date AND end_date"
        ),
        dict(day=day),
    ).all()
    mid = meetings[0] if len(meetings) == 1 else None
    session.execute(
        text(
            "INSERT INTO racers(racer_number) VALUES (:n) ON DUPLICATE KEY UPDATE racer_number=racer_number"
        ),
        [dict(n=n) for n in sorted({c.racer_number for c in comments})],
    )
    # 日別一覧では対象Rが特定できない。同日2走の選手にもrace_idを補わない。
    session.execute(
        text("""INSERT INTO racer_comments
        (fetch_id,item_index,stadium_number,page_date,racer_number,meeting_id,published_at_utc,comment_type,body)
        VALUES (:fid,:idx,24,:day,:racer_number,:mid,:published_at_utc,:comment_type,:body)"""),
        [
            dict(asdict(c), fid=fid, idx=i, day=day, mid=mid)
            for i, c in enumerate(comments)
        ],
    )
