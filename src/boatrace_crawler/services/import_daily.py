from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from boatrace_crawler.clients.open_api import TODAY_URL, daily_url
from boatrace_crawler.parsers.open_api import parse_daily
from boatrace_crawler.repositories.daily import save_daily
from boatrace_crawler.repositories.source_fetch import daily_fetches
from boatrace_crawler.services.publication import publish_fetch, register_fetch
from boatrace_crawler.storage.raw_storage import load_metadata, read_raw


@contextmanager
def _day_lock(engine: Engine, day: date) -> Iterator[sessionmaker[Session]]:
    # ファイル単位のコミットをまたぐため、同一接続で名前付きロックを保持する。
    name = f"open_api:{engine.url.database}:{day}"
    with engine.connect().execution_options(
        isolation_level="READ COMMITTED"
    ) as connection:
        if connection.scalar(select(func.get_lock(name, 30))) != 1:
            raise ValueError(f"{day}: 取り込みロックを取得できません")
        try:
            connection.commit()
            yield sessionmaker(connection)
        finally:
            connection.execute(select(func.release_lock(name)))


def import_day(engine: Engine, root: Path, day: date) -> list[int]:
    published = []
    with _day_lock(engine, day) as sessions:
        # 取得情報のない旧CLIの標本からURL・受信時刻を推測しない。
        folder = root / "open_api" / day.isoformat()
        for path in sorted(folder.glob("*.json.meta.json")):
            snapshot = load_metadata(root, path)
            if snapshot.source_url not in (TODAY_URL, daily_url(day)):
                raise ValueError(f"取得URLが対象日と一致しません {path}")
            register_fetch(sessions, snapshot)
        with sessions() as session:
            queue = daily_fetches(session, day)
        if not queue:
            raise ValueError(f"{day}: 取得履歴または取得情報のある原文がありません")
        pending = []
        for fid, raw, done in queue:
            if not done:
                pending.append((fid, raw))
            elif pending:
                raise ValueError(
                    f"{day} fetch_id={pending[0][0]}: 後続の fetch_id={fid} が公開済みのため遅延投入を停止しました"
                )
        for fid, raw in pending:
            try:
                races = parse_daily(read_raw(root, raw), day)
                if publish_fetch(
                    sessions, fid, lambda session: save_daily(session, day, races, fid)
                ):
                    published.append(fid)
            except Exception as exc:
                reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                raise ValueError(
                    f"{day} fetch_id={fid} {raw.raw_path}: {reason}"
                ) from exc
    return published
