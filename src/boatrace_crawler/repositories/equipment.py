from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.equipment import KINDS, Kind


def save_generation(
    session: Session,
    start: date,
    kind: Kind,
    numbers: list[int],
    fid: int,
    notice: int,
    *,
    stadium: int = 24,
) -> None:
    if kind not in KINDS or not numbers:
        raise ValueError("機材種別または番号が不正です")
    table = kind + "s"
    # 一斉交換で前世代の全機が終了する。過去原文を後から取り込む場合も次の境界を保持する。
    following = session.execute(
        text(f"""SELECT usage_start_date,notice_fetch_id FROM {table}
        WHERE stadium_number=:stadium AND usage_start_date>:start AND notice_fetch_id IS NOT NULL
        ORDER BY usage_start_date,id LIMIT 1 FOR UPDATE"""),
        dict(stadium=stadium, start=start),
    ).first()
    end = following.usage_start_date - timedelta(days=1) if following else None
    if session.scalar(
        text(f"""SELECT COUNT(*) FROM {table}
        WHERE stadium_number=:stadium AND usage_start_date<:start
        AND usage_end_date>=:start AND (end_fetch_id IS NULL OR end_fetch_id NOT IN
        (SELECT notice_fetch_id FROM {table} WHERE stadium_number=:stadium AND notice_fetch_id IS NOT NULL))"""),
        dict(stadium=stadium, start=start),
    ):
        raise ValueError("既存の使用終了日と一斉交換日が矛盾しています")
    session.execute(
        text(f"""UPDATE {table} SET usage_end_date=:last,end_fetch_id=:notice
        WHERE stadium_number=:stadium AND usage_start_date<:start AND
        (usage_end_date IS NULL OR usage_end_date>=:start)"""),
        dict(
            stadium=stadium, start=start, last=start - timedelta(days=1), notice=notice
        ),
    )
    session.execute(
        text(f"""INSERT INTO {table}
        (stadium_number,{kind}_number,usage_start_date,usage_end_date,fetch_id,notice_fetch_id,end_fetch_id)
        VALUES (:stadium,:number,:start,:end,:fid,:notice,:next_notice)
        ON DUPLICATE KEY UPDATE id=id"""),
        [
            dict(
                stadium=stadium,
                number=n,
                start=start,
                end=end,
                fid=fid,
                notice=notice,
                next_notice=following.notice_fetch_id if following else None,
            )
            for n in numbers
        ],
    )


def generations(
    session: Session, day: date, cutoff: datetime | None = None, *, stadium: int = 24
) -> dict[tuple[str, int], tuple[int, int]]:
    result = {}
    for kind in KINDS:
        rows = session.execute(
            text(f"""SELECT m.{kind}_number,MIN(m.id),MIN(m.fetch_id)
            FROM {kind}s m JOIN source_fetches f ON f.id=m.fetch_id
            LEFT JOIN source_fetches e ON e.id=m.end_fetch_id
            WHERE m.stadium_number=:stadium AND m.usage_start_date<=:day
              AND f.available_at_utc IS NOT NULL
              AND (:at IS NULL OR (f.available_at_utc<=:at AND f.fetched_at_utc<=:at))
              AND (m.usage_end_date IS NULL OR m.usage_end_date>=:day OR e.available_at_utc>:at)
            GROUP BY m.{kind}_number HAVING COUNT(*)=1"""),
            dict(stadium=stadium, day=day, at=cutoff),
        )
        for number, identifier, fid in rows:
            result[kind, number] = (identifier, fid)
    return result
