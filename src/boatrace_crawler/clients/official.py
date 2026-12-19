from datetime import date

from boatrace_crawler.odds_types import PAGES


def odds_url(day: date, stadium: int, race: int, page: str = "odds3t") -> str:
    if page not in PAGES:
        raise ValueError("不明なオッズ画面です")
    if not 1 <= stadium <= 24 or not 1 <= race <= 12:
        raise ValueError("場番号またはレース番号が範囲外です")
    return f"https://boatrace.jp/owpc/pc/race/{page}?hd={day:%Y%m%d}&jcd={stadium:02d}&rno={race}"
