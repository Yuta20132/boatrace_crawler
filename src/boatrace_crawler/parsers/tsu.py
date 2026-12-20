import re
from datetime import date

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating

_PAGES = {
    "tsu_race": (
        "1",
        "オリジナル展示",
        "oriten",
        "枠 選手名登番/支部/年齢/級 体重 チルト 展示タイム 一周 まわり足 直線 調整",
        8,
    ),
    "tsu_ratings": (
        "0",
        "出走表",
        "syussou",
        "印 枠 選手名登番/支部/年齢/級 FL 平均ST 全国 当地 モーター ボート 早見 勝率2連率 NO.2連率 出足 伸足 NO.2連率",
        12,
    ),
    "tsu_comments": (
        "1",
        "選手コメント",
        "comment",
        "枠 選手名登番/支部/年齢/級 選手コメント 過去コメント",
        4,
    ),
}


def _mark(cell: Tag) -> str | None:
    if not cell.img and cell_value(cell) is None:
        return None
    # 出走表の印欄（白抜き）と機力欄の画像を区別する。
    match = re.fullmatch(
        r"/cdn/pc/images/yosou/ico_mark0([1-4])\.png",
        cell.img.get("src", "") if cell.img else "",
    )
    if not match or len(cell.select("img")) != 1 or cell.get_text(strip=True):
        raise ValueError("津の機力評価が不明です")
    return "◎○△×"[int(match[1]) - 1]


def parse_tsu(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, cls, headers, width = _PAGES[page]
    doc = BeautifulSoup(body.decode(), "lxml")
    tabs = doc.select("li.selected[data-kind] > a")
    if (
        not doc.title
        or doc.title.get_text(strip=True) != "BOAT RACE 津"
        or len(tabs) != 1
        or tabs[0].get_text(strip=True) != title
        or tabs[0].parent["data-kind"] != kind
        or tabs[0].get("data-kind") != kind
        or tabs[0].get("data-day") != day.strftime("%Y%m%d")
        or tabs[0].get("data-race") != str(race)
    ):
        raise ValueError("津の開催日・R番号・画面が一致しません")
    tables = doc.select(f"table.{cls}")
    if (
        len(tables) != 1
        or [c.get_text(strip=True) for c in tables[0].select(":scope > thead th")]
        != headers.split()
    ):
        raise ValueError("津の表の見出しが不正です")
    # 過去コメントとモーター履歴の入れ子の表は除く。
    rows = tables[0].select(":scope > tbody > tr")
    if page == "tsu_race":
        if len(rows) != 12 or any(
            len(r.find_all("td", recursive=False)) != 1 for r in rows[1::2]
        ):
            raise ValueError("津の展示行が不正です")
        rows = rows[::2]
        notice = rows[0].select_one('td.notice[colspan="3"][rowspan="12"]')
        if notice and notice.get_text(strip=True) == "表示するデータがありません":
            return [], [], []
    if len(rows) != 6:
        raise ValueError("津の艇数が不正です")
    entries = {}
    ratings, exhibitions, comments = [], [], []
    for row in rows:
        cells = row.find_all("td", recursive=False)
        idx = 1 if page == "tsu_ratings" else 0
        if len(cells) != width or "waku" not in cells[idx].get("class", []):
            raise ValueError("津の艇別列が不正です")
        lane = int(cells[idx].get_text(strip=True))
        info = cells[idx + 1].select_one(".com-subinfo")
        match = re.match(r"([1-9][0-9]{3})/", info.get_text(strip=True) if info else "")
        if (
            not match
            or not 1 <= lane <= 6
            or lane in entries
            or int(match[1]) in entries.values()
        ):
            raise ValueError("津の枠・登録番号が不正です")
        racer = entries[lane] = int(match[1])
        if page == "tsu_race":
            times = [decimal_value(cell_value(c)) for c in cells[5:8]]
            exhibitions.append(Exhibition(lane, *times, racer_number=racer))
        elif page == "tsu_ratings":
            numbers = cells[7].select(
                ".motor_history > a.mb_link, .motor_history > span"
            )
            if (
                len(numbers) != 1
                or (motor := int(numbers[0].get_text(strip=True))) <= 0
            ):
                raise ValueError("津の機番が不正です")
            ratings.append(
                Rating(lane, racer, motor, None, _mark(cells[8]), _mark(cells[9]), None)
            )
        elif message := cell_value(cells[2]):
            comments.append(Comment(racer, message, "before_race", None, lane))
    if not any(r.acceleration_rating or r.straight_rating for r in ratings):
        ratings = []
    if not any(
        v is not None
        for e in exhibitions
        for v in (e.lap_time_sec, e.turn_time_sec, e.straight_time_sec)
    ):
        exhibitions = []
    return ratings, exhibitions, comments
