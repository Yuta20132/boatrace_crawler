import re
from datetime import date

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import motor_number, racer_number

# 公式画像は ico-mark-01～03 が凡例の◎○△。04の×と05の▲は印欄用で機力には使わない。
_MARKS = {
    f"/modules/yosou/images/ico-mark-0{i}.png": mark for i, mark in enumerate("◎○△", 1)
}
_RACE_HEADER = (
    "枠",
    "選手情報級別／支部／出身地／年齢登録番号／選手名",
    "体重",
    "モーター",
    "チルト",
    "展示",
    "一周",
    "まわり足",
)
_RATING_HEADER = "印 枠 級別/登録番号選手名支部/出身地/年齢 FL 平均ST 全国 当地 モーター ボート 選手コメント モーター評価 早見 勝率2連対率 No2連対率".split()


def _mark(cell: Tag, label: str) -> str | None:
    text = cell.get_text(strip=True)
    if text == label + "：" and not cell.img:
        return None
    src = cell.img.get("src", "") if cell.img else ""
    if text != label + "：" or len(cell.select("img")) != 1 or src not in _MARKS:
        raise ValueError("徳山の機力評価画像が不明です")
    return _MARKS[src]


def _lane(cell: Tag) -> int:
    classes = [c for c in cell.get("class", []) if re.fullmatch(r"col[1-6]", c)]
    if len(classes) != 1:
        raise ValueError("徳山の枠番が不正です")
    return int(classes[0][3])


def parse_tokuyama(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    doc = BeautifulSoup(body.decode(), "lxml")
    if page == "tokuyama_race":
        return [], _exhibitions(doc, day, race), []
    if page == "tokuyama_ratings":
        ratings, comments = _ratings(doc, day, race)
        return ratings, [], comments
    raise ValueError("徳山の画面が不正です")


def _exhibitions(doc: BeautifulSoup, day: date, race: int) -> list[Exhibition]:
    selected = doc.select("a.rbtn.on")
    current = doc.select_one(".currentRace .child")
    if (
        not doc.title
        or doc.title.get_text(strip=True) != "ボートレース徳山 展示情報"
        or len(selected) != 1
        or selected[0].get("href") != f"./?day={day:%Y%m%d}&race={race:02d}"
        or not current
        or current.get_text(strip=True) != str(race)
        or "一周・まわり足タイムは" not in doc.get_text()
        or "BOATRACE徳山独自計測値" not in doc.get_text()
    ):
        raise ValueError("徳山の場・開催日・R番号・画面が不一致です")
    if "表示するデータがありません" in doc.get_text() and not doc.select("span.kyu"):
        return []
    tables = doc.select("table.t_left")
    if (
        len(tables) != 1
        or [
            th.get_text(strip=True)
            for th in tables[0].select("thead tr")[0].select("th")
        ]
        != list(_RACE_HEADER)
        or "直線" in tables[0].get_text()
    ):
        raise ValueError("徳山の独自展示表が不正です")
    rows = tables[0].select(":scope > tbody > tr")
    if len(rows) != 12:
        raise ValueError("徳山の展示行数が不正です")
    times = []
    seen = set()
    for upper, lower in zip(rows[::2], rows[1::2], strict=True):
        lane_cell = upper.select_one("th.cel1")
        racer_cell = upper.select_one("td.cel2 span.kyu")
        lap, turn = upper.select_one("td.cel7"), upper.select_one("td.cel8")
        if (
            not lane_cell
            or not racer_cell
            or not lap
            or not turn
            or len(lower.find_all("td", recursive=False)) != 1
        ):
            raise ValueError("徳山の展示行が不正です")
        lane = _lane(lane_cell)
        racer = racer_cell.get_text(strip=True)
        if (
            lane not in range(1, 7)
            or lane in seen
            or not re.fullmatch(r"[1-9][0-9]{3}", racer)
        ):
            raise ValueError("徳山の枠または登録番号が不正です")
        seen.add(lane)
        values = (decimal_value(cell_value(lap)), decimal_value(cell_value(turn)))
        if any(v is not None for v in values):
            times.append(
                Exhibition(lane, values[0], values[1], None, racer_number=int(racer))
            )
    if len(seen) != 6:
        raise ValueError("徳山の枠が不足しています")
    return times


def _ratings(
    doc: BeautifulSoup, day: date, race: int
) -> tuple[list[Rating], list[Comment]]:
    if not doc.title or doc.title.get_text(strip=True) != "BOAT RACE 徳山":
        raise ValueError("徳山のページではありません")
    if not doc.table and "次節開催までしばらくお待ちください" in doc.get_text():
        return [], []
    script = " ".join(s.get_text() for s in doc.select("script"))
    # 潮見の見出しは月日をゼロ埋めする（例: 2027年01月02日）。
    tide = f"{day.year}年{day.month:02d}月{day.day:02d}日の潮見"
    if (
        f'current\\" race=\\"{race}\\"' not in script
        or tide not in doc.get_text()
        or "モーター評価は◎,○,△の順番となります" not in doc.get_text()
    ):
        raise ValueError("徳山の開催日・R番号・評価凡例が不一致です")
    tables = doc.select("table.c_table.syussou")
    if (
        len(tables) != 1
        or [th.get_text(strip=True) for th in tables[0].select("thead th")]
        != _RATING_HEADER
    ):
        raise ValueError("徳山の出走表の見出しが不正です")
    rows = tables[0].select(":scope > tbody > tr")
    if len(rows) != 18:
        raise ValueError("徳山の出走表の行数が不正です")
    ratings = []
    comments = []
    seen = set()
    for i in range(0, 18, 3):
        top, mid, low = rows[i : i + 3]
        lane_cell = top.select_one("td.waku")
        profile = top.select_one("td.col3")
        motor_cell = top.select_one("td.col8")
        comment = top.select_one("td.comment")
        start = top.select_one("td.col11")
        straight = mid.select_one("td.col11-2")
        turn = low.select_one("td.col11-3")
        if not all((lane_cell, profile, motor_cell, comment, start, straight, turn)):
            raise ValueError("徳山の出走表の艇別行が不正です")
        lane = int(lane_cell.get_text(strip=True))
        racer = racer_number(profile)
        if lane not in range(1, 7) or lane in seen:
            raise ValueError("徳山の枠が範囲外または重複しています")
        seen.add(lane)
        acceleration, straight_mark, turn_mark = (
            _mark(start, "出足"),
            _mark(straight, "伸足"),
            _mark(turn, "回足"),
        )
        if acceleration or straight_mark or turn_mark:
            ratings.append(
                Rating(
                    lane,
                    racer,
                    motor_number(motor_cell),
                    None,
                    acceleration,
                    straight_mark,
                    turn_mark,
                )
            )
        if message := cell_value(comment):
            comments.append(Comment(racer, message, "before_race", None, lane))
    if len(seen) != 6:
        raise ValueError("徳山の枠が不足しています")
    return ratings, comments
