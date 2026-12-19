import re
from datetime import UTC, date, datetime, time, timedelta

from boatrace_crawler.parsers.open_api.models import JST


def midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, JST).astimezone(UTC).replace(tzinfo=None)


def hourly_tides(body: bytes, day: date, station: str) -> dict[datetime, int | None]:
    # 気象庁の両資料は毎時24列、年月日、地点、満干潮8組の固定長。
    result = {}
    for line in body.decode("ascii").splitlines():
        if len(line) != 136 or line[78:80] != station:
            raise ValueError("潮位の桁数または地点が不一致です")
        year, month, number = (int(line[i : i + 2]) for i in (72, 74, 76))
        current = date(2000 + year, month, number)
        if current != day:
            continue
        if result:
            raise ValueError("対象日の潮位が重複しています")
        start = midnight(day)
        for hour in range(24):
            field = line[hour * 3 : hour * 3 + 3]
            if field == "   ":
                height = None
            elif re.fullmatch(r" *-?[0-9]+", field):
                height = int(field)
            else:
                raise ValueError("毎時潮位が不正です")
            result[start + timedelta(hours=hour)] = height
    if not result:
        raise ValueError("対象日の潮位がありません")
    return result
