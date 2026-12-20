from dataclasses import asdict
from datetime import date

from sqlalchemy import MetaData, Table, bindparam, text
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.exhibition import Exhibition
from boatrace_crawler.parsers.gamagori import MotorMarks
from boatrace_crawler.parsers.heiwajima import Assessment
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import BeforeRating
from boatrace_crawler.repositories.daily import _latest


def _programs(session: Session, rid: int) -> dict[int, tuple[int, int | None]]:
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
    return expected


def save_gamagori_marks(
    session: Session, day: date, fid: int, marks: dict[int, MotorMarks]
) -> bool:
    # 配信単位は日別。番組の各枠の最新機番に対応する評価だけを同じ取得IDで保存する。
    races = session.scalars(
        text("SELECT id FROM races WHERE stadium_number=7 AND race_date=:day"),
        dict(day=day),
    ).all()
    if not races:
        raise ValueError("先に蒲郡の番組を取り込んでください")
    found = False
    for rid in races:
        ratings = [
            Rating(lane, racer, motor, *marks[motor])
            for lane, (racer, motor) in _programs(session, rid).items()
            if motor in marks
        ]
        if ratings:
            _save_changes(session, rid, "gamagori_ratings", fid, ratings, [])
            found = True
    return found


def save_race(
    session: Session,
    day: date,
    stadium: int,
    source: str,
    race: int,
    fid: int,
    ratings: list[Rating | BeforeRating],
    exhibitions: list[Exhibition],
    comments: list[Comment] | None = None,
    *,
    racer_names: dict[int, str] | None = None,
) -> None:
    rid = session.scalar(
        text(
            "SELECT id FROM races WHERE race_date=:day AND race_number=:race AND stadium_number=:stadium"
        ),
        dict(day=day, stadium=stadium, race=race),
    )
    if rid is None:
        raise ValueError("先に対象場の番組を取り込んでください")
    expected = _programs(session, rid)
    if racer_names:
        # 戸田の展示XMLには登録番号がないため番組の登録番号から氏名を照合する。
        names = dict(
            session.execute(
                text(
                    "SELECT racer_number,name FROM racers WHERE racer_number IN :ids"
                ).bindparams(bindparam("ids", expanding=True)),
                dict(ids=[r for r, _ in expected.values()]),
            ).all()
        )
        actual = {
            lane: "".join((names.get(racer) or "").split())
            for lane, (racer, _) in expected.items()
        }
        if actual != racer_names or len(set(actual.values())) != 6:
            raise ValueError("番組と戸田の展示の枠・選手名が一致しません")
    for row in exhibitions:
        if (
            row.racer_number is not None
            and expected.get(row.entry_number, (None,))[0] != row.racer_number
        ):
            raise ValueError("番組と独自展示の登録番号が一致しません")
    for rating in ratings:
        racer, motor = expected.get(rating.entry_number, (None, None))
        if stadium in (1, 3, 6, 7, 8, 9, 13, 14, 16, 17, 18, 19, 20, 21, 22, 23) and (
            racer != rating.racer_number
            or (isinstance(rating, Rating) and motor != rating.motor_number)
        ):
            raise ValueError("番組と登録番号または機番が一致しません")
        if isinstance(rating, Rating) and (
            racer not in (None, rating.racer_number)
            or motor not in (None, rating.motor_number)
        ):
            raise ValueError("番組と場公式の登録番号または機番が一致しません")
    if comments:
        for comment in comments:
            if (
                comment.entry_number is not None
                and expected.get(comment.entry_number, (None, None))[0]
                != comment.racer_number
            ):
                raise ValueError("番組とコメントの登録番号が一致しません")
        save_comments(session, day, fid, comments, stadium=stadium, race_id=rid)
    _save_changes(session, rid, source, fid, ratings, exhibitions)


def _save_changes(
    session: Session,
    rid: int,
    source: str,
    fid: int,
    ratings: list[Rating | BeforeRating],
    exhibitions: list[Exhibition],
) -> None:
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
            session, table, [rid], ("race_id", "entry_number"), source=source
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
    session: Session,
    day: date,
    fid: int,
    comments: list[Comment],
    *,
    stadium: int = 24,
    race_id: int | None = None,
) -> None:
    if not comments:
        return
    meetings = session.scalars(
        text(
            "SELECT id FROM meetings WHERE stadium_number=:s AND :day BETWEEN start_date AND end_date"
        ),
        dict(day=day, s=stadium),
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
        (fetch_id,item_index,stadium_number,race_id,page_date,racer_number,meeting_id,published_at_utc,comment_type,body)
        VALUES (:fid,:idx,:s,:rid,:day,:racer_number,:mid,:published_at_utc,:comment_type,:body)"""),
        [
            dict(asdict(c), fid=fid, idx=i, s=stadium, rid=race_id, day=day, mid=mid)
            for i, c in enumerate(comments)
        ],
    )


def save_heiwajima_marks(
    session: Session, day: date, fid: int, report: Assessment
) -> bool:
    # 当節の前検日に更新される現行表。対象日と更新日の差を番組の節日数と照合する。
    rows = session.execute(
        text("""SELECT r.id,p.day_number FROM races r JOIN race_programs p ON p.race_id=r.id
    JOIN source_fetches f ON p.fetch_id=f.id WHERE r.stadium_number=4 AND r.race_date=:day
    AND f.available_at_utc IS NOT NULL ORDER BY f.fetched_at_utc DESC,f.id DESC"""),
        dict(day=day),
    )
    races = {}
    for rid, n in rows:
        races.setdefault(rid, n)
    if (
        not races
        or (day - report.updated).days <= 0
        or set(races.values()) != {(day - report.updated).days}
    ):
        raise ValueError("平和島の番組とモーター評価の対象節が一致しません")
    found = False
    for rid in races:
        ratings = []
        for lane, pair in _programs(session, rid).items():
            if pair not in report.marks:
                raise ValueError("平和島の選手登録番号と機番の組が一致しません")
            marks = report.marks[pair]
            if any(marks):
                ratings.append(Rating(lane, *pair, *marks))
        if ratings:
            _save_changes(session, rid, "heiwajima_ratings", fid, ratings, [])
            found = True
    return found
