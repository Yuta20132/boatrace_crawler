from datetime import date


def odds_url(day: date, stadium: int, race: int) -> str:
    if not 1 <= stadium <= 24 or not 1 <= race <= 12:
        raise ValueError("場番号またはレース番号が範囲外です")
    return f"https://boatrace.jp/owpc/pc/race/odds3t?hd={day:%Y%m%d}&jcd={stadium:02d}&rno={race}"
