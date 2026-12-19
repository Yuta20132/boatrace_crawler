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


def omura_url(day: date, stadium: int, race: int | None, page: str) -> str:
    base = "https://omurakyotei.jp/yosou"
    if stadium == 24:
        if page == "omura_comments" and race is None:
            return f"{base}/comment.php?day={day:%Y%m%d}"
        if page == "omura_race" and race and 1 <= race <= 12:
            return f"{base}/sp/syussou/?day={day:%Y%m%d}&race={race:02d}"
    raise ValueError("大村の対象画面またはR番号が不正です")


def equipment_urls(start: date) -> dict[str, str]:
    base = "https://omurakyotei.jp"
    return {
        "omura_notice": f"{base}/tenbou_d.php?date={start:%Y%m%d}",
        "omura_motor": f"{base}/data/motor.php",
        "omura_boat": f"{base}/data/boat.php",
    }
