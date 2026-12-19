from datetime import date
from pathlib import Path

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.official import odds_url
from boatrace_crawler.clients.open_api import SOURCE_KIND, TODAY_URL, daily_url
from boatrace_crawler.storage.raw_storage import RawSnapshot, save_raw


def collect_raw(
    fetcher: HttpFetcher, root: Path, day: date, *, today: bool = False
) -> RawSnapshot:
    fetched = fetcher.get(TODAY_URL if today else daily_url(day))
    return save_raw(root, SOURCE_KIND, day, fetched)


def collect_odds(
    fetcher: HttpFetcher,
    root: Path,
    day: date,
    stadium: int,
    race: int,
    page: str = "odds3t",
) -> RawSnapshot:
    fetched = fetcher.get(odds_url(day, stadium, race, page))
    return save_raw(root, page, day, fetched, "html")
