import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating


@dataclass(frozen=True)
class MiyajimaRating(Rating):
    approach_rating: str | None
    acceleration_turn_rating: str | None


# 公式の kaisai_reload のPC用断片。別タブの予想印と今節結果は使わない。
_TABLES = {
    1: (
        "枠番 選手名級別/登番/支部/出身地/年齢 モーター ボート モーター評価 番号 モーター前節使用者 番号 ボート前節使用者",
        "番号 2連対率 番号 2連対率 行足 出足回足 伸び 着順成績 着順成績",
        13,
    ),
    4: ("枠番 選手名級別/登番/支部/出身地/年齢 印 選手コメント", "", 4),
    7: (
        "枠 選手名級別/登番/支部/出身地/年齢 体重 チルト 展示 一周 まわり足 直線",
        "調整",
        8,
    ),
}


def _entries(html: str, index: int, race: int) -> dict[int, tuple[int, list[Tag]]]:
    first, second, width = _TABLES[index]
    doc = BeautifulSoup(html, "lxml")
    tables = doc.select("table.top_playertable")
    if len(tables) != 1 or [
        a.get_text(strip=True) for a in doc.select("li.tablist3.active")
    ] != [f"{race}R"]:
        raise ValueError("宮島の対象R・表が不正です")
    rows = tables[0].select("tr")
    step = 2 if second else 1
    if len(rows) != step * 7 or [
        [c.get_text(strip=True) for c in r.select("th,td")] for r in rows[:step]
    ] != [h.split() for h in (first, second) if h]:
        raise ValueError("宮島の表の見出し・行数が不正です")
    entries = {}
    for row in rows[step::step]:
        c = row.find_all("td", recursive=False)
        if len(c) != width:
            raise ValueError("宮島の列数が不正です")
        lane = int(c[0].get_text(strip=True))
        info = c[1].select_one(".player_number,.player_number_white")
        link = c[1].select_one(".player_name a[href],.player_name_white a[href]")
        m = (
            re.match(r"[AB][12]/([1-9]\d{3})/", info.get_text(strip=True))
            if info
            else None
        )
        if (
            lane not in range(1, 7)
            or lane in entries
            or not m
            or not link
            or not link["href"].endswith("?toban=" + m[1])
        ):
            raise ValueError("宮島の枠または登録番号が不正です")
        entries[lane] = (int(m[1]), c)
    return entries


def _time(cell: Tag) -> Decimal | None:
    value = cell_value(cell)
    # 宮島は欠場艇のタイム欄を「欠　場」と表示する。他場の評価・コメント欄に
    # 影響しないよう、空白の除去は宮島のタイム欄に限る。
    if value is not None and re.fullmatch(r"欠\s*場", value):
        return None
    return decimal_value(value)


def parse_miyajima(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    parts = body.decode().split("####")
    if (
        page != "miyajima_race"
        or len(parts) != 49
        or parts[48].strip() != str(race)
        or [
            o.get("value")
            for o in BeautifulSoup(parts[46], "lxml").select("option[selected]")
        ]
        != [day.strftime("%Y%m%d")]
    ):
        raise ValueError("宮島の開催日・R番号が不一致です")
    motors, messages, exhibits = (_entries(parts[i], i, race) for i in (1, 4, 7))
    ratings = []
    comments = []
    times = []
    for lane, (racer, c) in motors.items():
        r1, msg = messages[lane]
        r2, ex = exhibits[lane]
        motor = int(c[2].get_text(strip=True))
        if racer != r1 or racer != r2 or motor != int(c[9].get_text(strip=True)):
            raise ValueError("宮島の表間で登録番号または機番が不一致です")
        approach, combined, straight = (cell_value(t) for t in c[6:9])
        if approach or combined or straight:
            ratings.append(
                MiyajimaRating(
                    lane, racer, motor, None, None, straight, None, approach, combined
                )
            )
        # 更新時刻には日付が付かないため公開日時を推測しない。
        for stamp in msg[3].select("span"):
            if re.fullmatch(r"\d{1,2}:\d{2}更新", stamp.get_text(strip=True)):
                stamp.decompose()
        if message := cell_value(msg[3]):
            comments.append(Comment(racer, message, "before_race", None, lane))
        values = [_time(t) for t in ex[5:8]]
        if any(v is not None for v in values):
            times.append(Exhibition(lane, *values, racer_number=racer))
    return ratings, times, comments


def parse_draw(
    notice: bytes, draw: bytes, start: date, received: date
) -> dict[str, list[int]]:
    text = BeautifulSoup(notice.decode(), "lxml").get_text(strip=True)
    doc = BeautifulSoup(draw.decode(), "lxml")
    current = doc.select(".titblock_raceinfo .right li.day.on")
    month = doc.select_one(".titblock_raceinfo .right .month")
    # 抽選表に年がないので、告知と同年の取得分かつ表示日一致の場合だけ使う。
    if (
        start != date(2026, 10, 20)
        or "ボートレース宮島では2026年10月20日" not in text
        or "新モーター・新ボート・新プロペラを使用" not in text
        or start.year != received.year
        or received < start
        or len(current) != 1
        or not month
        or int(month.get_text(strip=True).rstrip("/")) != received.month
        or int(next(current[0].stripped_strings, "")) != received.day
    ):
        raise ValueError("宮島の交換告知または抽選日が不一致です")
    table = doc.select_one("#under_base_raceinfo table.raceinfotable")
    if (
        not table
        or not doc.title
        or not doc.title.get_text(strip=True).endswith("ボートレース宮島")
    ):
        raise ValueError("宮島の抽選表がありません")
    rows = [
        [c.get_text(strip=True) for c in r.select("td")] for r in table.select("tr")
    ]
    if len(rows) < 3 or rows[:2] != [
        "順位 登録番号 選手名 級別 モーター ボート 前検タイム".split(),
        "番号 2連対率 番号 2連対率".split(),
    ]:
        raise ValueError("宮島の抽選見出しが不正です")
    result = {}
    for kind, index in (("motor", 4), ("boat", 6)):
        numbers = {int(row[index]) for row in rows[2:] if len(row) == 9}
        if len(numbers) != len(rows) - 2 or not all(1 <= v <= 65535 for v in numbers):
            raise ValueError("宮島の機材番号が不正です")
        result[kind] = sorted(numbers)
    return result
