from datetime import date
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import profile_number

_PAGES = {
    "ashiya_race": (
        2,
        "オリジナル展示データ",
        "oriten",
        "枠 級別 登番選手名支部/出身地/年齢 体重 チルト 展示 一周 まわり足 直線 調整",
        9,
        1,
    ),
    "ashiya_ratings": (
        1,
        "モーター履歴",
        "motor_history",
        "枠 級別 登番選手名支部/出身地/年齢 No 1着 2着 3着 平均展示タイム 前節評価 使用選手 節間成績 出走 優出 優勝 短評",
        11,
        4,
    ),
    "ashiya_comments": (
        0,
        "出走表",
        "syussou",
        "印 枠 級別 登番選手名支部/出身地/年齢 FL 平均ST 全国 当地 モーター 選手コメント 早見 勝率2連対率 No.2連対率",
        11,
        3,
    ),
}


def parse_ashiya(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, table_class, headers, width, subwidth = _PAGES[page]
    doc = BeautifulSoup(body.decode(), "lxml")
    tabs = doc.select(f'li.selected[data-kind="{kind}"] a[href]')
    if (
        not doc.title
        or doc.title.get_text(strip=True) != "BOAT RACE 芦屋"
        or len(tabs) != 1
        or tabs[0].get_text(strip=True) != title
    ):
        raise ValueError("芦屋の対象画面ではありません")
    # 芦屋は選択中のタブのリンクに開催日とR番号を持つ。
    link = urlsplit(tabs[0]["href"])
    query = parse_qs(link.query)
    group = "cyokuzen" if page == "ashiya_race" else "syussou"
    if (
        link.path != f"/modules/yosou/group-{group}.php"
        or query.get("day") != [day.strftime("%Y%m%d")]
        or query.get("race") != [str(race)]
        or query.get("kind") != [str(kind)]
    ):
        raise ValueError("芦屋の開催日・R番号・画面が一致しません")
    tables = doc.select(f"table.{table_class}")
    if not tables and "更新までしばらくお待ちください" in doc.get_text():
        return [], [], []
    if (
        len(tables) != 1
        or [c.get_text(strip=True) for c in tables[0].select("thead th")]
        != headers.split()
    ):
        raise ValueError("芦屋の表の見出しが不正です")
    rows = tables[0].select("tbody > tr")
    if len(rows) != 12:
        raise ValueError("芦屋の艇別行数が不正です")
    entries = {}
    ratings, exhibitions, comments = [], [], []
    for row, sub in zip(rows[::2], rows[1::2], strict=True):
        cells = row.find_all("td", recursive=False)
        idx = 1 if page == "ashiya_comments" else 0
        if (
            len(cells) != width
            or len(sub.find_all("td", recursive=False)) != subwidth
            or "waku" not in cells[idx].get("class", [])
        ):
            raise ValueError("芦屋の艇別列が不正です")
        lane = int(cells[idx].get_text(strip=True))
        racer = profile_number(cells[idx + 2])
        if not 1 <= lane <= 6 or lane in entries or racer in entries.values():
            raise ValueError("芦屋の枠・登録番号が不正です")
        entries[lane] = racer
        if page == "ashiya_race":
            times = [decimal_value(cell_value(c)) for c in cells[6:9]]
            exhibitions.append(Exhibition(lane, *times, racer_number=racer))
        elif page == "ashiya_ratings":
            motor = int(cells[3].get_text(strip=True))
            mark = cell_value(cells[8])
            if motor <= 0 or (mark and len(mark) > 32):
                raise ValueError("芦屋の機番・前節評価が不正です")
            ratings.append(Rating(lane, racer, motor, mark, None, None, None))
        elif message := cell_value(cells[9]):
            comments.append(Comment(racer, message, "before_race", None, lane))
    if not any(r.motor_rating for r in ratings):
        ratings = []
    if not any(
        v is not None
        for e in exhibitions
        for v in (e.lap_time_sec, e.turn_time_sec, e.straight_time_sec)
    ):
        exhibitions = []
    return ratings, exhibitions, comments
