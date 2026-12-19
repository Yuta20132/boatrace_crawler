from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.wind import VERSION, classify_wind

# 既存の独自判定は維持し、未変換と旧クローラーの2場だけを対象にする。
ELIGIBLE = """((relative_wind_direction IS NULL AND wind_mapping_version IS NULL)
 OR wind_mapping_version IN ('legacy-0293661-05','legacy-0293661-24'))"""


def backfill_wind_day(session: Session, day: date) -> int:
    rows = session.execute(
        text(f"""
        SELECT w.race_id, w.fetch_id, w.phase, w.wind_direction_number,
               w.wind_direction_label, f.source_kind
        FROM race_weather w JOIN races r ON r.id=w.race_id
        JOIN source_fetches f ON f.id=w.fetch_id
        WHERE r.race_date=:day AND f.available_at_utc IS NOT NULL AND {ELIGIBLE}
    """),
        {"day": day.isoformat()},
    )
    updates = []
    for row in rows:
        wind = classify_wind(
            row.source_kind, row.wind_direction_number, row.wind_direction_label
        )
        if wind:
            updates.append(
                dict(
                    rid=row.race_id,
                    fid=row.fetch_id,
                    phase=row.phase,
                    wind=wind,
                    version=VERSION,
                )
            )
    if not updates:
        return 0
    result = session.execute(
        text(f"""
        UPDATE race_weather SET relative_wind_direction=:wind, wind_mapping_version=:version
        WHERE race_id=:rid AND fetch_id=:fid AND phase=:phase AND {ELIGIBLE}
    """),
        updates,
    )
    return result.rowcount
