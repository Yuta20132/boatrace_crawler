from datetime import date
from pathlib import Path

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.open_api import SOURCE_KIND, daily_url
from boatrace_crawler.storage.raw_storage import RawSnapshot, save_raw


def collect_raw(fetcher: HttpFetcher, root: Path, day: date) -> RawSnapshot:
    fetched = fetcher.get(daily_url(day))
    return save_raw(root, SOURCE_KIND, day, fetched)
