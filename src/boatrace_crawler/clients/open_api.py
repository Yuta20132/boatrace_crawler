from datetime import date, datetime
from zoneinfo import ZoneInfo

SOURCE_KIND = "open_api"
TODAY_URL = "https://boatraceopenapi.github.io/api/v1/today.json"


def today_jst() -> date:
    return datetime.now(ZoneInfo("Asia/Tokyo")).date()


def daily_url(day: date) -> str:
    return f"https://boatraceopenapi.github.io/api/v1/{day:%Y}/{day:%Y%m%d}.json"


def source_url(source: str, day: date) -> str:
    if source == "archive_zip":
        return f"https://github.com/boatraceopenapi/api-archive/releases/download/v1-{day.year}/v1-{day.year}.zip"
    paths = {
        "open_api": "api/v1",
        "archive": "api-archive/v1",
        "programs_v3": "programs/v3",
        "results_v2": "results/v2",
    }
    if source not in paths:
        raise ValueError(f"未対応の取得元 {source}")
    return (
        f"https://boatraceopenapi.github.io/{paths[source]}/{day:%Y}/{day:%Y%m%d}.json"
    )
