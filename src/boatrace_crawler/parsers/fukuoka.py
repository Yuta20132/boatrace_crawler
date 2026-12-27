import re
from datetime import date

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating

# 出走表の説明図は◎○△。画像を確認し icon_race1～4 を◎○△×とする。
_MARKS = {
    f"/modules/yosou/images/icon_race{i}.png": mark for i, mark in enumerate("◎○△×", 1)
}
_RACE_TOP = "艇番 級別/支部レーサー名登録番号/出身地/年齢 体重 調整体重 チルト 展示タイム オリジナル展示データ 展示評価".split()
_RACE_SUB = ["一周", "まわり足", "直線"]


def _current_tab(html: str, kind: str, attr: str, value: str) -> bool:
    # 開催中の未終了レースは not-yet、終了後は done で表示される。
    return any(
        f'tab_{kind}_item {state} current\\" {attr}=\\"{value}\\"' in html
        for state in ("done", "not-yet")
    )


def _identity(body: bytes, day: date, race: int) -> None:
    html = body.decode()
    if (
        "common22.css" not in html
        or not _current_tab(html, "nthday", "day", f"{day:%Y%m%d}")
        or not _current_tab(html, "race", "race", str(race))
    ):
        raise ValueError("福岡の場・開催日・R番号が不一致です")


def _racer(cell: Tag) -> int:
    infos = cell.select("li.com-subinfo")
    match = (
        re.match(r"([1-9][0-9]{3})/", infos[-1].get_text(strip=True)) if infos else None
    )
    if not match:
        raise ValueError("福岡の登録番号が不正です")
    return int(match[1])


def _mark(cell: Tag) -> str | None:
    if not cell.img and not cell.get_text(strip=True):
        return None
    src = cell.img.get("src", "") if cell.img else ""
    if len(cell.select("img")) != 1 or cell.get_text(strip=True) or src not in _MARKS:
        raise ValueError("福岡の機力評価画像が不明です")
    return _MARKS[src]


def parse_fukuoka(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    doc = BeautifulSoup(body.decode(), "lxml")
    if not doc.table and "次節開催までしばらくお待ちください" in doc.get_text():
        return [], [], []
    _identity(body, day, race)
    if page == "fukuoka_race":
        return [], _exhibitions(doc), []
    if page == "fukuoka_ratings":
        ratings, comments = _ratings(doc)
        return ratings, [], comments
    raise ValueError("福岡の画面が不正です")


def _exhibitions(doc: BeautifulSoup) -> list[Exhibition]:
    if "BOATRACE 福岡独自計測値" not in doc.get_text():
        raise ValueError("福岡の独自展示ではありません")
    tables = doc.select("table.com-yosou-table.tenji")
    heads = tables[0].select("tr")[:2] if tables else []
    if (
        len(tables) != 1
        or len(heads) != 2
        or [h.get_text(strip=True) for h in heads[0].select("th")] != _RACE_TOP
        or [h.get_text(strip=True) for h in heads[1].select("th")] != _RACE_SUB
    ):
        raise ValueError("福岡の独自展示表が不正です")
    rows = tables[0].select("tr")[2:]
    if len(rows) != 6:
        raise ValueError("福岡の展示行数が不正です")
    times = []
    seen = set()
    for row in rows:
        cells = row.find_all("td", recursive=False)
        if len(cells) != 10 or "col1" not in cells[0].get("class", []):
            raise ValueError("福岡の展示列が不正です")
        lane = int(cells[0].get_text(strip=True))
        racer = _racer(cells[1])
        if lane not in range(1, 7) or lane in seen:
            raise ValueError("福岡の枠が範囲外または重複しています")
        seen.add(lane)
        # 展示評価の満点は画面に無いため保存しない。全国共通の展示タイムも使わない。
        values = [decimal_value(cell_value(c)) for c in cells[6:9]]
        if any(v is not None for v in values):
            times.append(Exhibition(lane, *values, racer_number=racer))
    if len(seen) != 6:
        raise ValueError("福岡の枠が不足しています")
    return times


def _ratings(doc: BeautifulSoup) -> tuple[list[Rating], list[Comment]]:
    tables = doc.select("table.com-yosou-table.syussou")
    if len(tables) != 1:
        raise ValueError("福岡の出走表がありません")
    rows = tables[0].select("tr")
    if len(rows) != 20:
        raise ValueError("福岡の出走表の行数が不正です")
    ratings = []
    comments = []
    seen = set()
    for i in range(2, 20, 3):
        top, comment_row = rows[i], rows[i + 2]
        lane_cell = top.select_one("td.col2")
        profile = top.select_one("td.col3")
        motor_cell = top.select_one("td.col8")
        start, turn, straight = (
            top.select_one("td.col9"),
            top.select_one("td.col11"),
            top.select_one("td.col10"),
        )
        body = comment_row.select_one("td.comment dd.box")
        label = comment_row.select_one("td.comment dt.box")
        if not all(
            (lane_cell, profile, motor_cell, start, turn, straight, body, label)
        ):
            raise ValueError("福岡の出走表の艇別行が不正です")
        if label.get_text(strip=True) != "選手コメント：":
            raise ValueError("福岡のコメント欄が不正です")
        lane = int(lane_cell.get_text(strip=True))
        racer = _racer(profile)
        motor = motor_cell.get_text(strip=True)
        if (
            lane not in range(1, 7)
            or lane in seen
            or not motor.isdecimal()
            or int(motor) <= 0
        ):
            raise ValueError("福岡の枠または機番が不正です")
        seen.add(lane)
        marks = (_mark(start), _mark(turn), _mark(straight))
        if any(marks):
            ratings.append(
                Rating(lane, racer, int(motor), None, marks[0], marks[2], marks[1])
            )
        if message := cell_value(body):
            comments.append(Comment(racer, message, "before_race", None, lane))
    if len(seen) != 6:
        raise ValueError("福岡の枠が不足しています")
    return ratings, comments
