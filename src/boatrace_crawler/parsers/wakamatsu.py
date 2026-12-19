import re
from datetime import date

from bs4 import Tag

from boatrace_crawler.parsers.equipment import check_wakamatsu_motor
from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import race_document, tagged_comments

_PAGES = {
    "wakamatsu_race": (
        2,
        "オリジナル展示データ",
        ".category-oriten table",
        "枠 登録番号 体重 チルト 展示タイム 一周 まわり足 直線 調整",
    ),
    "wakamatsu_ratings": (
        0,
        "選手成績",
        "table.syussou",
        "記者印 JLC印 枠 登録番号 FL 平均ST 全国 当地 モーター ボート 選手コメント モーター評価 早見",
    ),
}


def _racer(cell: Tag) -> int:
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
        raise ValueError("若松の登録番号が不正です")
    return int(value)


def _rating(group: Tag, lane: int, racer: int, cell: Tag) -> Rating:
    link = cell.select_one("a[data-url]")
    if not link:
        raise ValueError("若松の機番がありません")
    motor = int(link.get_text(strip=True))
    check_wakamatsu_motor(link["data-url"], motor)
    # 伸足のtdはtrの外にあるため、艇ごとのtbodyから評価欄を拾う。
    marks = []
    for label, item in zip(
        ("出足：", "伸足：", "回足："), group.select("td.col11"), strict=True
    ):
        value = cell_value(item)
        if not value or not value.startswith(label):
            raise ValueError("若松のモーター評価欄が不正です")
        mark = value.removeprefix(label).strip()
        if len(mark) > 32:
            raise ValueError("若松の評価が長すぎます")
        marks.append(None if mark in ("", "-", "--", "―") else mark)
    return Rating(lane, racer, motor, None, *marks)


def parse_wakamatsu(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, selector, header = _PAGES[page]
    doc = race_document(body, day, race, kind, title, "若松")
    tables = doc.select(selector)
    if not tables and "更新までしばらくお待ちください" in doc.get_text():
        return [], [], []
    if len(tables) != 1:
        raise ValueError("若松の対象表を特定できません")
    table = tables[0]
    expected = header.split()
    index = expected.index("枠")
    actual = [h.get_text(strip=True) for h in table.select("thead th")]
    if len(actual) < len(expected) or "登録番号" not in actual[index + 1]:
        raise ValueError("若松の登録番号欄がありません")
    actual[index + 1] = "登録番号"
    if actual[: len(expected)] != expected:
        raise ValueError("若松の見出しが不正です")
    groups = table.select(":scope > tbody")
    if kind == 2:
        rows = table.select(":scope > tbody > tr")
        if len(rows) != 12 or any(len(row.select("td")) != 1 for row in rows[1::2]):
            raise ValueError("若松の調整重量行が不正です")
        groups = rows[::2]
    if len(groups) != 6:
        raise ValueError("若松の艇数が不正です")
    entries = {}
    ratings = []
    exhibitions = []
    comments = []
    for group in groups:
        cells = group.select(
            ":scope > td" if kind == 2 else ":scope > tr:first-child > td"
        )
        if len(cells) != (8 if kind == 2 else 13) or "waku" not in cells[index].get(
            "class", []
        ):
            raise ValueError("若松の列数または枠欄が不正です")
        lane = int(cells[index].get_text(strip=True))
        racer = _racer(cells[index + 1])
        if lane not in range(1, 7) or lane in entries or racer in entries.values():
            raise ValueError("若松の枠または登録番号が不正です")
        entries[lane] = racer
        if kind == 2:
            values = [decimal_value(cell_value(c)) for c in cells[5:8]]
            exhibitions.append(Exhibition(lane, *values, racer_number=racer))
        else:
            ratings.append(_rating(group, lane, racer, cells[8]))
            current = cells[10].select_one("table.comment-table01 > tbody")
            if current is None:
                raise ValueError("若松のコメント表がありません")
            comments.extend(tagged_comments(current, lane, racer))
    if not any(
        r.acceleration_rating or r.straight_rating or r.turn_rating for r in ratings
    ):
        ratings = []
    if not any(
        v is not None
        for e in exhibitions
        for v in (e.lap_time_sec, e.turn_time_sec, e.straight_time_sec)
    ):
        exhibitions = []
    return ratings, exhibitions, comments
