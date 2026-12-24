import re
from dataclasses import dataclass
from decimal import Decimal

from bs4 import Tag


@dataclass(frozen=True)
class Exhibition:
    entry_number: int
    lap_time_sec: Decimal | None
    turn_time_sec: Decimal | None
    straight_time_sec: Decimal | None
    start_type: str | None = None
    exhibition_rating: Decimal | None = None
    rating_max: int | None = None
    racer_number: int | None = None
    half_lap_time_sec: Decimal | None = None


def cell_value(cell: Tag) -> str | None:
    value = cell.get_text(strip=True)
    if cell.img:
        raise ValueError("未確認の画像表記です")
    # 全角ハイフンは未掲載、`--.--` と `未計測`・`測定不能` は未計測。数値0とは区別する。
    return (
        None
        if value in ("", "-", "--", "--.--", "―", "－", "欠場", "未計測", "測定不能")
        else value
    )


def decimal_value(value: str | None) -> Decimal | None:
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3})?", value):
        raise ValueError("展示の数値が不正です")
    return Decimal(value)
