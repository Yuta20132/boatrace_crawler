import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating


def _document(
    body: bytes, day: date, race: int, kind: int, title: str
) -> BeautifulSoup:
    doc = BeautifulSoup(body.decode("utf-8"), "lxml")
    tabs = doc.select(f'li.selected[data-kind="{kind}"] a')
    if (
        not doc.title
        or doc.title.get_text(strip=True) != "BOAT RACE 浜名湖"
        or len(tabs) != 1
        or tabs[0].get_text(strip=True) != title
        or tabs[0].get("data-day") != day.strftime("%Y%m%d")
        or tabs[0].get("data-race") != str(race)
    ):
        raise ValueError("浜名湖の画面・開催日・R番号が一致しません")
    return doc


def _racer(cell: Tag) -> int:
    number = cell.select_one(".com-toban")
    match = (
        re.search(r"/([1-9][0-9]{3})$", number.get_text(strip=True)) if number else None
    )
    if not match:
        raise ValueError("浜名湖の選手登録番号が不正です")
    return int(match[1])


def parse_exhibitions(body: bytes, day: date, race: int) -> list[Exhibition]:
    doc = _document(body, day, race, 2, "オリジナル展示データ")
    tables = [
        table
        for table in doc.select("table")
        if "オリジナル展示データ" in table.get_text()
    ]
    if not tables and doc.find(
        "p", string=lambda s: s and s.strip() == "更新までしばらくお待ちください"
    ):
        return []
    if len(tables) != 1:
        raise ValueError("浜名湖の展示表が特定できません")
    headers = [th.get_text(strip=True) for th in tables[0].select("thead th")]
    if (
        len(headers) != 10
        or headers[0] != "枠"
        or "登録番号" not in headers[1]
        or headers[2:]
        != [
            "体重",
            "調整",
            "チルト",
            "展示タイム",
            "オリジナル展示データ",
            "一周",
            "まわり足",
            "直線",
        ]
    ):
        raise ValueError("浜名湖の展示表の見出しが不正です")
    rows = []
    for tr in tables[0].select("tbody tr"):
        cells = tr.find_all("td", recursive=False)
        if len(cells) != 9:
            raise ValueError("浜名湖の展示列数が不正です")
        lane = cells[0].get_text(strip=True)
        if not re.fullmatch("[1-6]", lane):
            raise ValueError("浜名湖の枠または登録番号が不正です")
        # 全国共通の展示タイムは独自計測に含めない。
        rows.append(
            Exhibition(
                int(lane),
                *(decimal_value(cell_value(td)) for td in cells[6:]),
                racer_number=_racer(cells[1]),
            )
        )
    if (
        sorted(row.entry_number for row in rows) != list(range(1, 7))
        or len({row.racer_number for row in rows}) != 6
    ):
        raise ValueError("浜名湖の枠または選手の重複・不足")
    return rows


@dataclass(frozen=True)
class BeforeRating:
    entry_number: int
    racer_number: int
    motor_rating: str | None
    approach_rating: str | None
    turn_rating: str | None
    pit_exit_rating: str | None


def _mark(value: str | None) -> str | None:
    if value in (None, "", "-", "--", "―", "欠場"):
        return None
    if len(value) > 32:
        raise ValueError("浜名湖の評価欄が不正です")
    return value


def parse_ratings(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating | BeforeRating], list[Comment]]:
    kind, title, selector = {
        "hamanako_comments": (0, "選手成績", "table.syussou"),
        "hamanako_ratings": (3, "モーター評価・履歴", "table.motor_history"),
        "hamanako_before": (1, "直前予想", "table.tbl_cyokuzen"),
    }[page]
    doc = _document(body, day, race, kind, title)
    tables = doc.select(selector)
    if len(tables) != 1:
        if not tables and "更新までしばらくお待ちください" in doc.get_text():
            return [], []
        raise ValueError("浜名湖の評価表が特定できません")
    table = tables[0]
    headers = [h.get_text(strip=True) for h in table.select("thead th")]
    if (
        kind == 0
        and headers[7:11]
        != ["モーター", "ボート", "選手・記者コメント", "モーター評価"]
        or kind == 3
        and headers[2:4] != ["評価", "No."]
        or kind == 1
        and headers[-4:] != ["行き足", "回り足", "ピット離れ", "モーター評価"]
    ):
        raise ValueError("浜名湖の評価表の見出しが不正です")
    ratings = []
    comments = []
    for group in table.find_all("tbody", recursive=False):
        lane = group.select_one("td.waku")
        if not lane or not re.fullmatch("[1-6]", lane.get_text(strip=True)):
            raise ValueError("浜名湖の評価枠が不正です")
        n = int(lane.get_text(strip=True))
        racer = _racer(group)
        if kind == 1:
            cells = group.select("td")
            if len(cells) != 8:
                raise ValueError("直前気配の列数が不正です")
            approach, turn, pit, overall = (_mark(cell_value(c)) for c in cells[3:7])
            ratings.append(BeforeRating(n, racer, overall, approach, turn, pit))
            continue
        link = group.select_one('a[data-url*="index_motor_hist"]')
        if not link or not link.get_text(strip=True).isdecimal():
            raise ValueError("浜名湖の機番がありません")
        motor = int(link.get_text(strip=True))
        if parse_qs(urlsplit(link["data-url"]).query).get("motor_no") not in (
            [str(motor)],
            [f"{motor:02d}"],
        ):
            raise ValueError("モーター履歴の番号が一致しません")
        if kind == 3:
            # 前回以前の評価や使用選手の短評は今回の機力評価に含めない。
            marks = group.select("td.icon_mark")
            if len(marks) != 1:
                raise ValueError("現モーター評価が特定できません")
            ratings.append(
                Rating(n, racer, motor, _mark(cell_value(marks[0])), None, None, None)
            )
            continue
        marks = {}
        for td in group.select("td.col11"):
            label, sep, value = (cell_value(td) or "").partition("：")
            if not sep or label in marks:
                raise ValueError("機力評価の形式が不正です")
            marks[label] = _mark(value.strip())
        if set(marks) != {"出足", "伸足", "回足"}:
            raise ValueError("機力評価の項目が不正です")
        ratings.append(
            Rating(n, racer, motor, None, marks["出足"], marks["伸足"], marks["回足"])
        )
        # 「当日」は直前予想の「試運転記者の目」。選手の発言として登録しない。
        for tr in group.select(".col10_comment tr"):
            tag = tr.select_one("td.tag")
            content = tr.select_one(".comment_text")
            if (
                tag
                and content
                and not tag.get_text(strip=True)
                and not content.get_text(strip=True)
            ):
                continue
            if (
                not tag
                or not content
                or tag.get_text(strip=True) not in ("前日", "当日")
            ):
                raise ValueError("選手と記者のコメントを識別できません")
            message = content.get_text(" ", strip=True)
            if tag.get_text(strip=True) == "前日" and message not in (
                "",
                "-",
                "--",
                "―",
                "欠場",
            ):
                comments.append(Comment(racer, message, "before_race", None))
    if (
        sorted(r.entry_number for r in ratings) != list(range(1, 7))
        or len({r.racer_number for r in ratings}) != 6
    ):
        raise ValueError("浜名湖の評価枠または選手の重複・不足")
    if kind == 1 and not any(
        r.motor_rating or r.turn_rating or r.approach_rating or r.pit_exit_rating
        for r in ratings
    ):
        return [], []
    return ratings, comments
