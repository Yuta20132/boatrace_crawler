import json
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StrictBool
from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.tide import midnight


class Surface(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stadium_number: int = Field(strict=True, ge=1, le=24)
    source: HttpUrl
    water_type: Literal["sea", "brackish", "fresh"] | None = None
    has_tide: StrictBool | None = None
    course_direction_deg: float | None = Field(
        None, strict=True, ge=0, lt=360, multiple_of=0.01
    )


def save_surface(session: Session, surface: Surface) -> None:
    stadium = surface.stadium_number
    fields = surface.model_dump(exclude={"source", "stadium_number"}, exclude_none=True)
    if not fields:
        raise ValueError("水面特性が未指定です")
    row = session.execute(
        text("SELECT reference_urls FROM stadiums WHERE stadium_number=:s FOR UPDATE"),
        dict(s=stadium),
    ).first()
    if not row:
        raise ValueError("場が未登録です")
    refs = json.loads(row[0] or "{}")
    refs.update(dict.fromkeys(fields, str(surface.source)))
    updates = ", ".join(f"{key}=:{key}" for key in fields)
    session.execute(
        text(
            f"UPDATE stadiums SET {updates}, reference_urls=:refs WHERE stadium_number=:s"
        ),
        dict(s=stadium, refs=json.dumps(refs), **fields),
    )


def save_tides(
    session: Session,
    fid: int,
    stadium: int,
    station: str,
    kind: str,
    datum: str,
    heights: dict[datetime, int | None],
) -> None:
    session.execute(
        text("""INSERT INTO tide_observations
    (fetch_id,stadium_number,station_code,tide_kind,datum,target_at_utc,height_cm)
    VALUES (:fid,:s,:station,:kind,:datum,:target,:height)"""),
        [
            dict(
                fid=fid,
                s=stadium,
                station=station,
                kind=kind,
                datum=datum,
                target=t,
                height=h,
            )
            for t, h in heights.items()
        ],
    )


def external_inputs(
    session: Session,
    stadium: int,
    day: date,
    race_id: int,
    racers: set[int],
    cutoff: datetime,
) -> dict[str, list[dict]]:
    start = midnight(day)
    params = dict(
        s=stadium,
        day=day,
        rid=race_id,
        at=cutoff,
        start=start,
        end=start + timedelta(days=1),
    )
    tides = session.execute(
        text("""
    SELECT t.* FROM tide_observations t JOIN source_fetches f ON f.id=t.fetch_id
    WHERE t.stadium_number=:s AND f.available_at_utc<=:at AND f.fetched_at_utc<=:at
      AND t.target_at_utc>=:start AND t.target_at_utc<:end
      AND (t.tide_kind='predicted' OR (t.tide_kind='observed' AND t.target_at_utc<=:at))
    ORDER BY f.fetched_at_utc DESC,f.id DESC,t.target_at_utc
    """),
        params,
    ).mappings()
    latest = {}
    for row in tides:
        latest.setdefault(
            (row.station_code, row.tide_kind, row.target_at_utc), dict(row)
        )
    comments = session.execute(
        text("""
    SELECT c.racer_number, c.comment_type, a.*
    FROM racer_comments c JOIN source_fetches f ON f.id=c.fetch_id
    JOIN racer_comment_analyses a ON a.fetch_id=c.fetch_id AND a.item_index=c.item_index
    WHERE c.stadium_number=:s AND c.page_date=:day AND (c.race_id IS NULL OR c.race_id=:rid)
      AND c.comment_type IN ('before_race','preinspection','update')
      AND (c.published_at_utc IS NULL OR c.published_at_utc<=:at)
      AND f.available_at_utc<=:at AND f.fetched_at_utc<=:at AND a.analyzed_at_utc<=:at
    ORDER BY f.fetched_at_utc DESC,f.id DESC,c.item_index
    """),
        params,
    ).mappings()
    selected = []
    latest_fetch = {}
    for row in comments:
        if row.racer_number in racers:
            key = (
                row.racer_number,
                row.comment_type,
                row.model_version,
                row.prompt_hash,
            )
            # 同じページにある複数の発言はすべて残す。
            if latest_fetch.setdefault(key, row.fetch_id) == row.fetch_id:
                selected.append(dict(row))
    return {
        "tide_observations": list(latest.values()),
        "racer_comment_analyses": selected,
    }
