import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import cell_value
from boatrace_crawler.parsers.omura import Comment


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


@dataclass(frozen=True)
class BeforeRating:
    entry_number: int
    racer_number: int
    motor_rating: str | None
    approach_rating: str | None
    turn_rating: str | None
    pit_exit_rating: str | None


def before_rating(group: Tag, lane: int, racer: int) -> BeforeRating:
    cells = group.select("td")
    if len(cells) != 8:
        raise ValueError("直前気配の列数が不正です")
    marks = [cell_value(c) for c in cells[3:7]]
    if any(v and len(v) > 32 for v in marks):
        raise ValueError("直前気配の評価欄が不正です")
    approach, turn, pit, overall = marks
    return BeforeRating(lane, racer, overall, approach, turn, pit)


def tagged_comments(group: Tag, lane: int, racer: int) -> list[Comment]:
    result = []
    # 過去欄の入れ子の表には同日後続Rの発言も含まれる。
    for row in group.find_all("tr", recursive=False):
        tag = row.select_one(":scope > td.tag")
        content = row.select_one(":scope > td.comment")
        if not tag or not content:
            raise ValueError("選手コメント欄が不正です")
        label = tag.get_text(strip=True)
        message = content.get_text(" ", strip=True)
        if not message or message in ("-", "--", "―", "欠場") or label == "記者":
            continue
        kind = {"前日": "before_race", "直前": "update", "前検": "preinspection"}.get(
            label
        )
        if not kind:
            raise ValueError("コメント区分が不明です")
        result.append(Comment(racer, message, kind, None, lane))
    return result


def profile_number(cell: Tag) -> int:
    # 級別の末尾の数字と登録番号が区切り文字なしで隣接する。
    number = cell.select_one(".com-toban")
    value = number.find(string=True, recursive=False) if number else None
    profile = cell.select_one(".com-rname a")
    if (
        not value
        or not re.fullmatch(r"[1-9][0-9]{3}", value.strip())
        or not profile
        or not profile.get("href", "").endswith("?toban=" + value.strip())
    ):
        raise ValueError("登録番号が不正です")
    return int(value)


def mobile_mark(cell: Tag) -> str | None:
    icons = cell.select("img")
    # 画像なしの空欄と未掲載の `－` は評価なし。画像がある場合は従来どおり照合する。
    if not icons and cell_value(cell) is None:
        return None
    marks = {
        f"/sp/page/yosou/images/icon_{key}.png": mark
        for key, mark in zip(("doublecircle", "circle", "triangle", "x"), "◎○△×")
    }
    if len(icons) != 1 or cell.get_text(strip=True) or icons[0].get("src") not in marks:
        raise ValueError("評価画像が不正です")
    return marks[icons[0]["src"]]
