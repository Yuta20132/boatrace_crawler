from datetime import UTC, date, datetime

from sqlalchemy import MetaData, Table, text
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.official import Official
from boatrace_crawler.parsers.open_api.models import Result
from boatrace_crawler.repositories.daily import _ensure, _latest, save_daily


def meeting_at(session: Session, meeting_id: int, at: datetime) -> dict | None:
    if at.utcoffset() is None:
        raise ValueError("タイムゾーンが必要です")
    row = (
        session.execute(
            text("""SELECT v.* FROM meeting_versions v JOIN source_fetches f ON f.id=v.fetch_id
    WHERE v.meeting_id=:mid AND f.available_at_utc<=:at AND f.fetched_at_utc<=:at
    ORDER BY f.fetched_at_utc DESC,f.id DESC LIMIT 1"""),
            dict(mid=meeting_id, at=at.astimezone(UTC).replace(tzinfo=None)),
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def _meeting(
    session: Session, day: date, stadium: int, page: str, obs: Official, fid: int
) -> int | None:
    params = dict(
        day=day,
        s=stadium,
        title=obs.title,
        start=obs.start,
        end=obs.end,
        fid=fid,
        grade=obs.grade,
        grade_number=obs.grade_number,
        meeting_type=obs.meeting_type,
    )
    if obs.start and page in ("racelist", "meeting_schedule"):
        session.execute(
            text("""INSERT INTO meetings(stadium_number,start_date,end_date,title,grade_number,meeting_type,fetch_id)
        VALUES(:s,:start,:end,:title,:grade_number,:meeting_type,:fid) ON DUPLICATE KEY UPDATE id=id"""),
            params,
        )
        mid = session.scalar(
            text(
                "SELECT id FROM meetings WHERE stadium_number=:s AND start_date=:start"
            ),
            params,
        )
        params["mid"] = mid
        old = session.execute(
            text("""SELECT v.end_date,v.title,v.grade_label,v.grade_number,v.meeting_type FROM meeting_versions v JOIN source_fetches f ON f.id=v.fetch_id
         WHERE meeting_id=:mid AND f.source_kind=:page AND f.available_at_utc IS NOT NULL
         ORDER BY f.fetched_at_utc DESC,f.id DESC LIMIT 1"""),
            params | dict(page=page),
        ).first()
        if old != (
            obs.end,
            obs.title,
            obs.grade,
            obs.grade_number,
            obs.meeting_type,
        ):
            session.execute(
                text(
                    """INSERT INTO meeting_versions(meeting_id,fetch_id,end_date,title,grade_label,grade_number,meeting_type)
                    VALUES(:mid,:fid,:end,:title,:grade,:grade_number,:meeting_type)"""
                ),
                params,
            )
        session.execute(
            text("""UPDATE meetings m JOIN source_fetches prev ON prev.id=m.fetch_id
        JOIN source_fetches cur ON cur.id=:fid SET m.end_date=COALESCE(:end,m.end_date),m.title=:title,
        m.grade_number=COALESCE(:grade_number,m.grade_number),m.meeting_type=COALESCE(:meeting_type,m.meeting_type),m.fetch_id=:fid
        WHERE m.id=:mid AND (prev.fetched_at_utc,prev.id)<(cur.fetched_at_utc,cur.id)"""),
            params,
        )
        if obs.end:
            session.execute(
                text(
                    """UPDATE races SET meeting_id=:mid WHERE stadium_number=:s AND race_date BETWEEN :start AND :end AND meeting_id IS NULL"""
                ),
                params,
            )
        return mid
    return session.execute(
        text(
            """SELECT id FROM meetings WHERE stadium_number=:s AND :day BETWEEN start_date AND end_date AND title=:title"""
        ),
        params,
    ).scalar_one_or_none()


def _conditions(session: Session, rid: int, fid: int, page: str, values: dict) -> None:
    if not values:
        return
    table = Table(
        "race_conditions",
        MetaData(),
        autoload_with=session.connection(),
        resolve_fks=False,
    )

    old = _latest(session, table, [rid], ("race_id",), source=page).get((rid,), {})
    if any(old.get(k) != v for k, v in values.items()):
        session.execute(table.insert().values(race_id=rid, fetch_id=fid, **values))


def _cancelled_result(session: Session, day: date, stadium: int, race: int) -> bool:
    latest = session.scalar(
        text("""SELECT rr.result_status FROM races r
        JOIN race_results rr ON rr.race_id=r.id
        JOIN source_fetches f ON f.id=rr.fetch_id
        WHERE r.race_date=:day AND r.stadium_number=:s AND r.race_number=:r
        AND f.source_kind='raceresult' AND f.available_at_utc IS NOT NULL
        ORDER BY f.fetched_at_utc DESC,f.id DESC LIMIT 1"""),
        dict(day=day, s=stadium, r=race),
    )
    return latest == "cancelled"


def save_official(
    session: Session, day: date, stadium: int, page: str, obs: Official, fid: int
) -> None:
    if obs.race:
        race = obs.race
        if (
            page == "raceresult"
            and race.result is None
            and obs.conditions.get("race_status") == "postponed"
            and _cancelled_result(session, day, stadium, race.race_number)
        ):
            # 中止の後に順延へ変わった場合だけ、中止の結果を順延の版で置き換える。
            race = race.model_copy(
                update={
                    "result": Result(entries=[], payouts=[], result_status="postponed")
                }
            )
        save_daily(session, day, [race], fid, night_basis=obs.night_basis)
    mid = _meeting(session, day, stadium, page, obs, fid)
    params = dict(day=day, s=stadium, mid=mid)
    if obs.race:
        rid = session.scalar(
            text(
                "SELECT id FROM races WHERE race_date=:day AND stadium_number=:s AND race_number=:r"
            ),
            params | dict(r=obs.race.race_number),
        )
        if mid:
            session.execute(
                text(
                    "UPDATE races SET meeting_id=:mid WHERE id=:rid AND meeting_id IS NULL"
                ),
                dict(mid=mid, rid=rid),
            )
        _conditions(session, rid, fid, page, obs.conditions)
    if obs.records:
        if not mid:
            raise ValueError(
                "節未登録。meeting_schedule または racelist を先に取得してください"
            )
        name = "pre_inspections" if page == "rankingmotor" else "meeting_standings"
        table = Table(
            name, MetaData(), autoload_with=session.connection(), resolve_fks=False
        )
        racers = Table(
            "racers", MetaData(), autoload_with=session.connection(), resolve_fks=False
        )
        _ensure(
            session,
            racers,
            [
                dict(racer_number=n)
                for n in sorted({x["racer_number"] for x in obs.records})
            ],
        )
        session.execute(
            table.insert(),
            [row | dict(meeting_id=mid, fetch_id=fid) for row in obs.records],
        )
    for race, numbers in obs.withdrawals.items():
        rows = session.execute(
            text("""WITH ranked AS (
        SELECT r.id,e.entry_number,e.racer_number,ROW_NUMBER() OVER(PARTITION BY e.entry_number ORDER BY f.fetched_at_utc DESC,f.id DESC) AS rn
        FROM races r JOIN entry_programs e ON e.race_id=r.id JOIN source_fetches f ON f.id=e.fetch_id
        WHERE r.race_date=:day AND r.stadium_number=:s AND r.race_number=:r AND f.available_at_utc IS NOT NULL)
        SELECT id,entry_number,racer_number FROM ranked WHERE rn=1"""),
            params | dict(r=race),
        ).all()
        matches = [x for x in rows if x.racer_number in numbers]
        if len(matches) == len(set(numbers)) and matches:
            _conditions(
                session,
                matches[0].id,
                fid,
                page,
                dict(withdrawn_entries=sorted(x.entry_number for x in matches)),
            )


def save_period(session: Session, rows: list[tuple[dict, dict]], fid: int) -> None:
    stats = Table(
        "racer_period_stats",
        MetaData(),
        autoload_with=session.connection(),
        resolve_fks=False,
    )
    racers = Table(
        "racers", MetaData(), autoload_with=session.connection(), resolve_fks=False
    )
    _ensure(session, racers, [dict(racer_number=p["racer_number"]) for p, _ in rows])
    session.execute(stats.insert(), [s | dict(fetch_id=fid) for _, s in rows])
    session.execute(
        text("""UPDATE racers r JOIN racer_period_stats cur ON cur.racer_number=r.racer_number AND cur.fetch_id=:fid
      LEFT JOIN racer_period_stats prev ON prev.racer_number=r.racer_number AND prev.fetch_id=r.profile_fetch_id
      JOIN source_fetches f ON f.id=cur.fetch_id LEFT JOIN source_fetches g ON g.id=prev.fetch_id
      SET r.name=:name,r.gender_code=:gender_code,r.birth_date=:birth_date,r.height_cm=:height_cm,
      r.registration_period=:registration_period,r.profile_fetch_id=:fid
      WHERE r.racer_number=:racer_number AND (r.profile_fetch_id IS NULL OR
      (prev.period_year,prev.period_half,g.fetched_at_utc,g.id)<(cur.period_year,cur.period_half,f.fetched_at_utc,f.id))"""),
        [p | dict(fid=fid) for p, _ in rows],
    )
