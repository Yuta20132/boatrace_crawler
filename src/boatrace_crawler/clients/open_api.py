from datetime import date, datetime
from zoneinfo import ZoneInfo

SOURCE_KIND = "open_api"
TODAY_URL = "https://boatraceopenapi.github.io/api/v1/today.json"


def today_jst() -> date:
    return datetime.now(ZoneInfo("Asia/Tokyo")).date()


def daily_url(day: date) -> str:
    return f"https://boatraceopenapi.github.io/api/v1/{day:%Y}/{day:%Y%m%d}.json"
