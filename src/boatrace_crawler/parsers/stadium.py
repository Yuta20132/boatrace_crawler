import re
from datetime import date
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag


def race_document(
    body: bytes, day: date, race: int, kind: int, title: str, venue: str
) -> BeautifulSoup:
    doc = BeautifulSoup(body.decode("utf-8"), "lxml")
    tabs = doc.select(f'li.selected[data-kind="{kind}"] a')
    if (
        not doc.title
        or doc.title.get_text(strip=True) != f"BOAT RACE {venue}"
        or len(tabs) != 1
        or tabs[0].get_text(strip=True) != title
        or tabs[0].get("data-day") != day.strftime("%Y%m%d")
        or tabs[0].get("data-race") != str(race)
    ):
        raise ValueError("場・画面・開催日・R番号が一致しません")
    return doc


def racer_number(cell: Tag) -> int:
    number = cell.select_one(".com-toban")
    match = (
        re.search(r"/([1-9][0-9]{3})$", number.get_text(strip=True)) if number else None
    )
    if not match:
        raise ValueError("選手登録番号が不正です")
    return int(match[1])


def motor_number(group: Tag) -> int:
    link = group.select_one('a[data-url*="index_motor_hist"]')
    if not link or not link.get_text(strip=True).isdecimal():
        raise ValueError("機番がありません")
    motor = int(link.get_text(strip=True))
    if parse_qs(urlsplit(link["data-url"]).query).get("motor_no") not in (
        [str(motor)],
        [f"{motor:02d}"],
    ):
        raise ValueError("モーター履歴の番号が一致しません")
    return motor
