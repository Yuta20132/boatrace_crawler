from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import Engine

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.config import DatabaseSettings, RawSettings
from boatrace_crawler.database import make_engine

HEADERS = {
    "User-Agent": "boatrace-crawler/0.1 (+https://github.com/Yuta20132/boatrace_crawler)",
    "Accept-Language": "ja",
}
JST = ZoneInfo("Asia/Tokyo")


def now_utc() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def now_jst() -> datetime:
    return datetime.now(JST)


@contextmanager
def crawl_runtime() -> Iterator[tuple[Engine, object, HttpFetcher]]:
    engine = make_engine(DatabaseSettings())
    root = RawSettings().raw_data_dir
    try:
        with httpx.Client(follow_redirects=True, headers=HEADERS) as client:
            yield engine, root, HttpFetcher(client)
    finally:
        engine.dispose()
