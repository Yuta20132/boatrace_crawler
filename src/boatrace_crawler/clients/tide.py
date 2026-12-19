import re
from datetime import date
from typing import Literal

TideKind = Literal["predicted", "observed"]
DATUM = {"predicted": "潮位表基準面", "observed": "観測基準面"}
BASE = "https://www.data.jma.go.jp/kaiyou/data/db/tide"


def tide_url(day: date, station: str, kind: TideKind) -> str:
    if not re.fullmatch("[A-Za-z0-9]{2}", station) or not 2000 <= day.year <= 2099:
        raise ValueError("地点記号または年が不正です")
    if kind == "predicted":
        return f"{BASE}/suisan/txt/{day.year}/{station}.txt"
    if kind == "observed":
        return f"{BASE}/genbo/{day.year}/{day:%Y%m}/hry{day:%Y%m}{station}.txt"
    raise ValueError("潮位種別が不正です")
