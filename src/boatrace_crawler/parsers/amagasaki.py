import re
from datetime import date
from urllib.parse import parse_qs, urlsplit

from bs4 import Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import (
    BeforeRating,
    before_rating,
    motor_number,
    race_document,
    racer_number,
)

# 尼崎公式のモーター評価欄に表示される画像を照合。出走表の記者印とは別。
_ICONS = {
    f"/cdn/pc/images/yosou/icon_{i}.png": mark for i, mark in enumerate("◎○△×", 1)
}
_PAGES = {
    "amagasaki_race": (2, "オリジナル展示データ", ".category-oriten table"),
    "amagasaki_comments": (0, "選手成績", "table.syussou"),
    "amagasaki_ratings": (3, "モーター評価・履歴", "table.motor_history"),
    "amagasaki_before": (1, "直前予想", "table.tbl_cyokuzen"),
}


def _racer(group: Tag, kind: int) -> int:
    if kind == 1:
        return racer_number(group)
    number = group.select_one(".com-toban")
    link = group.select_one(".com-rname a[href]")
    match = (
        re.search(r"\s([1-9][0-9]{3})$", number.get_text().strip()) if number else None
    )
    if (
        not match
        or not link
        or parse_qs(urlsplit(link["href"]).query).get("toban") != [match[1]]
    ):
        raise ValueError("尼崎の登番と選手リンクが一致しません")
    return int(match[1])


def _comments(group: Tag, n: int, racer: int) -> list[Comment]:
    result = []
    # 過去欄の発言は対象Rに紐づけない。
    rows = group.select("table.comment_area > tbody > tr:not(.comment_history_area)")
    if not rows:
        raise ValueError("尼崎のコメント欄がありません")
    for row in rows:
        tag = row.select_one(".comment_tag_area")
        content = row.select_one(".comment_text")
        if not tag or not content:
            raise ValueError("尼崎のコメント欄が不正です")
        text = content.get_text(" ", strip=True)
        label = tag.get_text(strip=True)
        if (
            text in ("", "-", "--", "―", "欠場")
            or "記者の目" in text
            or label == "記者"
        ):
            continue
        category = {
            "前日": "before_race",
            "前検": "preinspection",
            "当日": "update",
        }.get(label)
        if not category:
            raise ValueError("尼崎のコメント区分が不明です")
        # 特訓後と本番後を区別し、事後の発言は事前予測の対象から外す。
        if re.match(r"^[（(]?(?:[0-9０-９]+(?:走目?|[RＲ])|レース)後", text):
            category = "post_race"
        result.append(Comment(racer, text, category, None, n))
    return result


def _rating(group: Tag, n: int, racer: int) -> Rating:
    marks = group.select("td.icon_mark")
    if len(marks) != 1:
        raise ValueError("尼崎のモーター評価欄が不正です")
    cell = marks[0]
    if cell.img:
        mark = _ICONS.get(cell.img.get("src"))
        if not mark or len(cell.select("img")) != 1:
            raise ValueError("未確認のモーター評価画像です")
    else:
        mark = cell_value(cell)
    return Rating(n, racer, motor_number(group), mark, None, None, None)


def parse_amagasaki(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating | BeforeRating], list[Exhibition], list[Comment]]:
    kind, title, selector = _PAGES[page]
    doc = race_document(body, day, race, kind, title, "尼崎")
    tables = doc.select(selector)
    if not tables and "更新までしばらくお待ちください" in doc.get_text():
        return [], [], []
    if len(tables) != 1:
        raise ValueError("尼崎の対象表を特定できません")
    table = tables[0]
    headers = [h.get_text(strip=True) for h in table.select("thead th")]
    valid = {
        0: headers[7:11] == ["モーター", "ボート", "選手コメント", "早見"],
        1: headers[-4:] == ["行き足", "回り足", "ピット離れ", "モーター評価"],
        2: headers[:1] == ["枠"]
        and headers[2:]
        == [
            "体重",
            "調整",
            "チルト",
            "展示タイム",
            "オリジナル展示データ",
            "一周",
            "まわり足",
        ],
        3: headers[2:4] == ["評価", "No."],
    }
    if not valid[kind]:
        raise ValueError("尼崎の表の見出しが不正です")
    groups = (
        table.select("tbody tr")
        if kind == 2
        else table.find_all("tbody", recursive=False)
    )
    ratings = []
    exhibitions = []
    comments = []
    entries = {}
    for group in groups:
        slot = group.select_one("td.waku")
        if not slot or not re.fullmatch("[1-6]", slot.get_text(strip=True)):
            raise ValueError("尼崎の枠が不正です")
        n = int(slot.get_text(strip=True))
        racer = _racer(group, kind)
        if n in entries or racer in entries.values():
            raise ValueError("尼崎の枠または選手が重複しています")
        entries[n] = racer
        if kind == 2:
            cells = group.find_all("td", recursive=False)
            if len(cells) != 8:
                raise ValueError("尼崎の展示列数が不正です")
            # 直線欄はなく、全国共通展示タイムも独自計測には含めない。
            lap, turn = (decimal_value(cell_value(c)) for c in cells[6:])
            exhibitions.append(Exhibition(n, lap, turn, None, racer_number=racer))
        elif kind == 0:
            comments.extend(_comments(group, n, racer))
        elif kind == 3:
            ratings.append(_rating(group, n, racer))
        else:
            ratings.append(before_rating(group, n, racer))
    if len(entries) != 6:
        raise ValueError("尼崎の枠が不足しています")
    if all(e.lap_time_sec is None and e.turn_time_sec is None for e in exhibitions):
        exhibitions = []
    if not any(
        r.motor_rating
        or (
            isinstance(r, BeforeRating)
            and (r.approach_rating or r.turn_rating or r.pit_exit_rating)
        )
        for r in ratings
    ):
        ratings = []
    return ratings, exhibitions, comments
