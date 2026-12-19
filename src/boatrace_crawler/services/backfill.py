from collections.abc import Iterator
from datetime import date, timedelta

from boatrace_crawler.clients.open_api import source_url, today_jst


def plan(first: date, last: date, source: str = "auto") -> Iterator[tuple[date, str]]:
    today = today_jst()
    if last < first or last >= today:
        raise ValueError("開始日から終了日までをJST前日以前で指定してください")
    if source != "auto":
        source_url(source, first)
    if source == "archive_zip" and (
        first != date(first.year, 1, 1) or last != date(last.year, 12, 31)
    ):
        raise ValueError("年別ZIPは1月1日から12月31日までの年単位で指定してください")
    day = first
    while day <= last:
        kind = source
        if kind == "auto":
            if day == date(day.year, 1, 1) and last >= date(day.year, 12, 31):
                kind = "archive_zip"
            else:
                kind = "open_api" if day.year >= today.year - 1 else "archive"
        if kind in ("archive", "archive_zip", "open_api") and day.year < 2020:
            raise ValueError("v1の対象は2020年以降です")
        if kind == "archive" and (
            day.year < today.year - 6 or day >= today.replace(day=1)
        ):
            raise ValueError("日別アーカイブの提供期間外です")
        if kind == "open_api" and day.year < today.year - 1:
            raise ValueError("日別v1の提供期間外です")
        yield day, kind
        day = (
            date(day.year + 1, 1, 1)
            if kind == "archive_zip"
            else day + timedelta(days=1)
        )
