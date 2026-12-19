from datetime import UTC, date, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session


def start(
    session: Session,
    source: str,
    day: date,
    target: str,
    url: str,
    fetch_id: int | None = None,
) -> int:
    result = session.execute(
        text("""INSERT INTO collection_attempts
      (source_kind,target,target_date,source_url,status,started_at_utc,fetch_id)
      VALUES (:source,:target,:day,:url,'pending',:now,:fid)"""),
        dict(
            source=source,
            target=target,
            day=day,
            url=url,
            now=datetime.now(UTC).replace(tzinfo=None),
            fid=fetch_id,
        ),
    )
    return result.lastrowid


def finish(
    session: Session,
    attempt: int,
    status: str,
    *,
    fid: int | None = None,
    http: int | None = None,
    size: int | None = None,
    error: str | None = None,
) -> None:
    session.execute(
        text("""UPDATE collection_attempts SET status=:status,finished_at_utc=:now,
      fetch_id=COALESCE(:fid,fetch_id), http_status=:http,response_size_bytes=:size,error_message=:error
      WHERE id=:id"""),
        dict(
            status=status,
            now=datetime.now(UTC).replace(tzinfo=None),
            fid=fid,
            http=http,
            size=size,
            error=error,
            id=attempt,
        ),
    )


def completed(session: Session, fid: int) -> bool:
    return bool(
        session.scalar(
            text("""SELECT 1 FROM collection_attempts a
      JOIN source_fetches f ON f.id=a.fetch_id
      WHERE a.fetch_id=:fid AND a.target='backfill' AND a.status IN ('success','no_event')
      AND f.available_at_utc IS NOT NULL LIMIT 1"""),
            {"fid": fid},
        )
    )
