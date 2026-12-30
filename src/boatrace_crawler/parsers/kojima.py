import re
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating

_PAGES = {
    "kojima_race": (
        "st02",
        "オリジナル展示",
        "table_yoso07",
        "枠番 選手名登番/支部/年齢/体重 級別 体重 チルト 展示タイム オリジナル展示データ 調整 一周 まわり足 直線",
    ),
    "kojima_ratings": (
        "syusso01",
        "専属記者予想",
        "table_yoso4",
        "印 枠番 選手名登番/支部/年齢/体重 級別 モーター ボート モーター評価 選手コメント NO.2連率 出足 伸び足",
    ),
}


def _check_day(
    doc: BeautifulSoup, day: date, race: int, fetched_day: date, exhibition: bool
) -> None:
    # 現行画面の「明日」は再処理時も元の取得完了日（JST）から解釈する。
    advice = doc.select_one("#advice")
    text = advice.get_text(strip=True) if advice else ""
    announcement = re.search(r"(明日|本日)（(\d{1,2})/(\d{1,2})）の競技情報", text)
    if announcement:
        expected = fetched_day + timedelta(days=int(announcement[1] == "明日"))
        if expected != day or (int(announcement[2]), int(announcement[3])) != (
            day.month,
            day.day,
        ):
            raise ValueError("児島の競技情報の日付が不一致です")
    elif day != fetched_day or "明日" in text:
        raise ValueError("児島の対象日を確認できません")
    if exhibition:
        videos = doc.select('iframe[src*="raceType=exhibition"]')
        if len(videos) != 1:
            raise ValueError("児島の展示対象が不明です")
        params = parse_qs(urlsplit(videos[0]["src"]).query)
        if (
            params.get("stadium") != ["16kojima"]
            or params.get("raceDate") != [day.strftime("%Y%m%d")]
            or params.get("raceNumber") != [str(race)]
        ):
            raise ValueError("児島の展示と対象レースが不一致です")


def _rating(cell: Tag) -> str | None:
    # 公式の yoso.css と yoso_s01～04.png を照合。先頭の記者予想印は対象外。
    marks = {"yoso00": None, "yoso01": "◎", "yoso02": "○", "yoso03": "△", "yoso04": "×"}
    classes = cell.get("class", [])
    if (
        len(classes) != 1
        or classes[0] not in marks
        or len(cell.select("div.sirusi")) != 1
        or cell_value(cell) is not None
    ):
        raise ValueError("児島の機力評価欄が不正です")
    return marks[classes[0]]


def parse_kojima(
    body: bytes, day: date, race: int, page: str, fetched_day: date
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    key, title, cls, headers = _PAGES[page]
    exhibition = page == "kojima_race"
    doc = BeautifulSoup(body.decode(), "lxml")
    active = doc.select("li.active2 > a")
    if (
        len(active) != 1
        or active[0].get("href")
        != f"https://www.kojimaboat.jp/asp/kyogi/16/pc/{key}{race:02d}.htm"
        or active[0].get_text(strip=True) != title
    ):
        raise ValueError("児島の場・画面・R番号が一致しません")
    _check_day(doc, day, race, fetched_day, exhibition)
    tables = doc.select(f"table.{cls}")
    if (
        len(tables) != 1
        or [c.get_text(strip=True) for c in tables[0].select("thead th")]
        != headers.split()
    ):
        raise ValueError("児島の見出しが不正です")
    rows = tables[0].select("tbody tr")
    if exhibition:
        # 欠場艇の直前に、調整行とは別の1セル「欠場」行が入ることがある。
        rows = [
            row
            for row in rows
            if not (len(row.select("td")) == 1 and row.get_text(strip=True) == "欠場")
        ]
        if len(rows) != 12 or any(len(r.select("td")) != 1 for r in rows[1::2]):
            raise ValueError("児島の調整重量欄が不正です")
        rows = rows[::2]
    ratings = []
    times = []
    comments = []
    seen = set()
    for row in rows:
        c = row.find_all("td", recursive=False)
        if len(c) != 9:
            raise ValueError("児島の列数が不正です")
        lane_cell, profile = c[:2] if exhibition else c[1:3]
        lane = int(lane_cell.get_text(strip=True))
        if (
            lane not in range(1, 7)
            or lane in seen
            or f"waku{lane:02d}" not in lane_cell.get("class", [])
        ):
            raise ValueError("児島の枠番が不正です")
        seen.add(lane)
        info = profile.select_one("li.small")
        m = re.match(r"([1-9][0-9]{3})/", info.get_text(strip=True)) if info else None
        if (
            not m
            or not profile.a
            or parse_qs(urlsplit(profile.a.get("href", "")).query).get("toban")
            != [m[1]]
        ):
            raise ValueError("児島の登録番号が不正です")
        racer = int(m[1])
        if exhibition:
            values = [decimal_value(cell_value(t)) for t in c[6:9]]
            if any(v is not None for v in values):
                times.append(Exhibition(lane, *values, racer_number=racer))
        else:
            acceleration, straight = _rating(c[6]), _rating(c[7])
            if acceleration or straight:
                motor = int(next(c[4].stripped_strings, ""))
                ratings.append(
                    Rating(lane, racer, motor, None, acceleration, straight, None)
                )
            if message := cell_value(c[8]):
                comments.append(Comment(racer, message, "before_race", None, lane))
    if len(seen) != 6:
        raise ValueError("児島の枠が不足しています")
    return ratings, times, comments
