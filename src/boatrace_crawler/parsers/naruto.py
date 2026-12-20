import re
from datetime import date

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.edogawa import MarkedExhibition
from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import motor_number, racer_number

_PAGES = {
    "naruto_race": (
        "2",
        "オリジナル展示データ",
        "oriten",
        "枠 級別/登録番号選手名支部/出身地/年齢 体重 チルト 各タイム 調整 展示 一周 まわり足 直線",
        8,
    ),
    "naruto_ratings": (
        "0",
        "出走表",
        "syussou",
        "印 枠 級別/登録番号選手名支部/出身地/年齢 FL 平均ST 全国 当地 モーター ボート 選手コメント モーター評価 早見 勝率2連対率 No2連対率",
        12,
    ),
    "naruto_before": (
        "0",
        "直前情報・予想",
        "group.cyokuzen",
        "枠 級別/登録番号選手名支部/出身地/年齢 体重 調整 モーター チルト 前走成績 展示評価 No 2連対率 レース コース ST 着順 部品交換",
        12,
    ),
}


def _mark(cell: Tag, label: str) -> str | None:
    if cell.get_text(strip=True) not in (label + "：", "") or "col11" not in cell.get(
        "class", []
    ):
        raise ValueError("鳴門の機力評価欄が不正です")
    if not cell.img:
        return None
    # 公式画像は番号順に◎○×△。印欄の画像とは別に扱う。
    match = re.fullmatch(
        r"/cdn/pc/images/yosou/ico_([1-4])\.png", cell.img.get("src", "")
    )
    if (
        not match
        or len(cell.select("img")) != 1
        or cell.get_text(strip=True) != label + "："
    ):
        raise ValueError("鳴門の機力評価画像が不明です")
    return "◎○×△"[int(match[1]) - 1]


def parse_naruto(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, cls, headers, width = _PAGES[page]
    doc = BeautifulSoup(body.decode(), "lxml")
    tabs = doc.select(f'li.link[data-kind="{kind}"] > a')
    if (
        not doc.title
        or doc.title.get_text(strip=True) != "BOAT RACE 鳴門"
        or len(tabs) != 1
        or tabs[0].get_text(strip=True) != title
        or tabs[0].get("data-kind") != kind
        or tabs[0].get("data-day") != day.strftime("%Y%m%d")
        or tabs[0].get("data-race") != str(race)
    ):
        raise ValueError("鳴門の場・開催日・R番号・画面が不一致です")
    if not doc.table and "次節開催までしばらくお待ちください" in doc.get_text():
        return [], [], []
    tables = doc.select(f"table.par-table01.{cls}")
    if (
        doc.select("li.link.selected > a") != tabs
        or len(tables) != 1
        or [th.get_text(strip=True) for th in tables[0].select("thead th")]
        != headers.split()
    ):
        raise ValueError("鳴門の表の見出しが不正です")
    rows = tables[0].select(":scope > tbody > tr")
    if len(rows) != 12:
        raise ValueError("鳴門の行数が不正です")
    ratings = []
    times = []
    comments = []
    seen = set()
    for upper, lower in zip(rows[::2], rows[1::2], strict=True):
        c = upper.find_all("td", recursive=False)
        sub = lower.find_all("td", recursive=False)
        idx = 1 if page == "naruto_ratings" else 0
        if len(c) != width or len(sub) != 1 or "waku" not in c[idx].get("class", []):
            raise ValueError("鳴門の艇別行が不正です")
        lane = int(c[idx].get_text(strip=True))
        if lane not in range(1, 7) or lane in seen:
            raise ValueError("鳴門の枠が範囲外または重複しています")
        seen.add(lane)
        racer = racer_number(c[idx + 1])
        if page == "naruto_ratings":
            motor = motor_number(c[7])
            acceleration = _mark(c[10], "出足")
            straight = _mark(sub[0], "伸足")
            if acceleration or straight:
                ratings.append(
                    Rating(lane, racer, motor, None, acceleration, straight, None)
                )
            if message := cell_value(c[9]):
                comments.append(Comment(racer, message, "before_race", None, lane))
        elif page == "naruto_before":
            if mark := cell_value(c[11]):
                if not re.fullmatch("[A-Z]", mark):
                    raise ValueError("鳴門の展示評価が不明です")
                times.append(
                    MarkedExhibition(
                        lane,
                        None,
                        None,
                        None,
                        racer_number=racer,
                        exhibition_rating_mark=mark,
                    )
                )
        else:
            values = [decimal_value(cell_value(cell)) for cell in c[5:8]]
            if any(v is not None for v in values):
                times.append(Exhibition(lane, *values, racer_number=racer))
    return ratings, times, comments
