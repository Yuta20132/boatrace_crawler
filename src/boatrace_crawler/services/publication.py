from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.orm import Session, sessionmaker

from boatrace_crawler.repositories.source_fetch import (
    is_published,
    mark_published,
    upsert_fetch,
)
from boatrace_crawler.storage.raw_storage import RawSnapshot


def register_fetch(sessions: sessionmaker[Session], snapshot: RawSnapshot) -> int:
    with sessions.begin() as session:
        return upsert_fetch(session, snapshot)


def publish_fetch(
    sessions: sessionmaker[Session],
    fetch_id: int,
    save_observations: Callable[[Session], None],
) -> bool:
    with sessions.begin() as session:
        # 公開済みの行は再処理で書き換えない。
        if is_published(session, fetch_id):
            return False
        save_observations(session)
        session.flush()
        mark_published(session, fetch_id, datetime.now(UTC).replace(tzinfo=None))
        return True
