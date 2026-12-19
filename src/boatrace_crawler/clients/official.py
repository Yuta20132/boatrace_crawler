from datetime import date

from boatrace_crawler.odds_types import PAGES


def odds_url(day: date, stadium: int, race: int, page: str = "odds3t") -> str:
    if page not in PAGES:
        raise ValueError("不明なオッズ画面です")
    if not 1 <= stadium <= 24 or not 1 <= race <= 12:
        raise ValueError("場番号またはレース番号が範囲外です")
    return f"https://boatrace.jp/owpc/pc/race/{page}?hd={day:%Y%m%d}&jcd={stadium:02d}&rno={race}"


RACE_PAGES = ("racelist", "beforeinfo", "raceresult")
MEETING_PAGES = ("meeting_schedule", "rankingmotor", "pointrank", "information")
BASE = "https://www.boatrace.jp"


def official_url(day: date, stadium: int, race: int | None, page: str) -> str:
    if not 1 <= stadium <= 24 or page not in RACE_PAGES + MEETING_PAGES:
        raise ValueError("場または画面が不正です")
    if page == "meeting_schedule":
        return f"{BASE}/owpc/pc/race/monthlyschedule?ym={day:%Y%m}"
    url = f"{BASE}/owpc/pc/race/{page}?hd={day:%Y%m%d}&jcd={stadium:02d}"
    if page in RACE_PAGES:
        if race is None or not 1 <= race <= 12:
            raise ValueError("R番号が不正です")
        url += f"&rno={race}"
    return url
