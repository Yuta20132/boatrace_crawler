from datetime import date

from bs4 import Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import motor_number, race_document, racer_number


def _comments(group: Tag, lane: int, racer: int) -> list[Comment]:
    result = []
    # 過去欄の入れ子の表には同日後続Rの発言も含まれる。
    for row in group.find_all("tr", recursive=False):
        tag = row.select_one(":scope > td.tag")
        content = row.select_one(":scope > td.comment")
        if not tag or not content:
            raise ValueError("常滑の選手コメント欄が不正です")
        label = tag.get_text(strip=True)
        message = content.get_text(" ", strip=True)
        if not message or message in ("-", "--", "―", "欠場") or label == "記者":
            continue
        kind = {"前日": "before_race", "直前": "update", "前検": "preinspection"}.get(
            label
        )
        if not kind:
            raise ValueError("常滑のコメント区分が不明です")
        result.append(Comment(racer, message, kind, None, lane))
    return result


def parse_tokoname(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, selector, headers = {
        "tokoname_race": (
            2,
            "オリジナル展示データ",
            ".category-oriten table",
            [
                "枠",
                None,
                "体重",
                "チルト",
                "展示タイム",
                "オリジナル展示データ",
                "調整",
                "一周",
                "まわり足",
                "直線",
            ],
        ),
        "tokoname_comments": (
            1,
            "選手コメント",
            "table.syussou-comment",
            ["枠", None, "選手コメント", "過去"],
        ),
        "tokoname_ratings": (
            0,
            "選手成績",
            "table.syussou",
            [
                "記者印",
                "枠",
                None,
                "FL",
                "平均ST",
                "全国",
                "当地",
                "モーター",
                "ボート",
                "モーター評価",
                "早見",
            ],
        ),
        "tokoname_motor_rating": (
            2,
            "モーター履歴",
            "table.motor_history",
            ["枠", None, "評価", "No", "優出回数", "履歴"],
        ),
    }[page]
    doc = race_document(body, day, race, kind, title, "常滑")
    tables = doc.select(selector)
    if not tables and "更新までしばらくお待ちください" in doc.get_text():
        return [], [], []
    if len(tables) != 1:
        raise ValueError("常滑の対象表が特定できません")
    table = tables[0]
    actual = [c.get_text(strip=True) for c in table.select("thead th")]
    if len(actual) < len(headers) or any(
        (v != actual[i] if v else "登録番号" not in actual[i])
        for i, v in enumerate(headers)
    ):
        raise ValueError("常滑の表の見出しが不正です")
    groups = table.find_all("tbody", recursive=False)
    if page == "tokoname_race":
        # 体重の下の調整重量は別行。展示タイムの次から独自計測3列を読む。
        rows = table.select("tbody tr")
        if len(rows) != 12 or any(len(r.select("td")) != 1 for r in rows[1::2]):
            raise ValueError("常滑の展示表の調整行が不正です")
        groups = rows[::2]
    ratings = []
    exhibitions = []
    comments = []
    entries = {}
    for group in groups:
        slot = group.select_one("td.waku")
        if not slot:
            raise ValueError("常滑の枠番がありません")
        lane = int(slot.get_text(strip=True))
        racer = racer_number(group)
        if lane in entries or racer in entries.values() or not 1 <= lane <= 6:
            raise ValueError("常滑の枠・登録番号が不正です")
        entries[lane] = racer
        if page == "tokoname_race":
            cells = group.find_all("td", recursive=False)
            if len(cells) != 8:
                raise ValueError("常滑の展示列数が不正です")
            exhibitions.append(
                Exhibition(
                    lane,
                    *(decimal_value(cell_value(c)) for c in cells[5:]),
                    racer_number=racer,
                )
            )
        elif page == "tokoname_comments":
            comments.extend(_comments(group, lane, racer))
        elif page == "tokoname_ratings":
            cells = group.select("td.col11")
            marks = {
                k.get_text(strip=True): cell_value(v)
                for k, v in zip(cells[::2], cells[1::2], strict=True)
            }
            if len(cells) != 6 or set(marks) != {"出足", "伸足", "回足"}:
                raise ValueError("常滑の機力評価が不正です")
            ratings.append(
                Rating(
                    lane,
                    racer,
                    motor_number(group),
                    None,
                    marks["出足"],
                    marks["伸足"],
                    marks["回足"],
                )
            )
        else:
            marks = group.select("td.col3")
            if len(marks) != 2:
                raise ValueError("常滑のモーター評価が不正です")
            ratings.append(
                Rating(
                    lane,
                    racer,
                    motor_number(group),
                    cell_value(marks[0]),
                    None,
                    None,
                    None,
                )
            )
    if len(entries) != 6:
        raise ValueError("常滑の枠が不足しています")
    if exhibitions and all(
        r.lap_time_sec is None
        and r.turn_time_sec is None
        and r.straight_time_sec is None
        for r in exhibitions
    ):
        exhibitions = []
    if ratings and all(
        r.motor_rating is None
        and r.acceleration_rating is None
        and r.straight_rating is None
        and r.turn_rating is None
        for r in ratings
    ):
        ratings = []
    return ratings, exhibitions, comments
