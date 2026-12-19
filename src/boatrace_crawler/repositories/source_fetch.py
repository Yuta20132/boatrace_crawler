from datetime import UTC, date, datetime

from sqlalchemy import (
    Column,
    MetaData,
    String,
    Table,
    Text,
    select,
    update,
)
from sqlalchemy.dialects.mysql import BIGINT, BINARY, DATETIME, insert
from sqlalchemy.orm import Session

from boatrace_crawler.storage.raw_storage import RawSnapshot

source_fetches = Table(
    "source_fetches",
    MetaData(),
    Column("id", BIGINT(unsigned=True), primary_key=True),
    Column("source_kind", String(32), nullable=False),
    Column("source_url", Text, nullable=False),
    Column("fetched_at_utc", DATETIME(fsp=6), nullable=False),
    Column("available_at_utc", DATETIME(fsp=6)),
    Column(
        "raw_path", String(512, collation="utf8mb4_bin"), nullable=False, unique=True
    ),
    Column("body_sha256", BINARY(32), nullable=False),
)


def upsert_fetch(session: Session, snapshot: RawSnapshot) -> int:
    if snapshot.fetched_at_utc.utcoffset() is None:
        raise ValueError("原文の取得日時にはタイムゾーンが必要です。")
    metadata = {
        "source_kind": snapshot.source_kind,
        "source_url": snapshot.source_url,
        "fetched_at_utc": snapshot.fetched_at_utc.astimezone(UTC).replace(tzinfo=None),
        "raw_path": snapshot.raw_path,
        "body_sha256": snapshot.body_sha256,
    }
    # 同じパスへの並行登録でも、先に確定した行を再利用する。
    statement = insert(source_fetches).values(**metadata)
    session.execute(statement.on_duplicate_key_update(id=source_fetches.c.id))
    row = (
        session.execute(
            select(source_fetches).where(source_fetches.c.raw_path == snapshot.raw_path)
        )
        .mappings()
        .one()
    )
    if any(row[key] != value for key, value in metadata.items()):
        raise ValueError(
            f"登録済み原文のメタデータが異なります ({snapshot.raw_path})。"
        )
    return row["id"]


def is_published(session: Session, fetch_id: int) -> bool:
    statement = (
        select(source_fetches.c.available_at_utc)
        .where(source_fetches.c.id == fetch_id)
        .with_for_update()
    )
    return session.execute(statement).one()[0] is not None


def mark_published(session: Session, fetch_id: int, available_at: datetime) -> None:
    session.execute(
        update(source_fetches)
        .where(source_fetches.c.id == fetch_id)
        .values(available_at_utc=available_at)
    )


def daily_fetches(
    session: Session, day: date, source: str = "open_api"
) -> list[tuple[int, RawSnapshot, bool]]:
    c = source_fetches.c
    query = (
        select(source_fetches)
        .where(
            c.source_kind == source,
            c.raw_path.startswith(f"{source}/{day}/", autoescape=True),
        )
        .order_by(c.fetched_at_utc, c.id)
    )
    return [
        (
            row.id,
            RawSnapshot(
                row.source_kind,
                row.source_url,
                row.fetched_at_utc.replace(tzinfo=UTC),
                row.raw_path,
                row.body_sha256,
            ),
            row.available_at_utc is not None,
        )
        for row in session.execute(query)
    ]
