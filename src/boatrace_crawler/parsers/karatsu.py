from datetime import date

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import motor_number, profile_number

_PAGES = {
    "karatsu_race": (
        2,
        "展示タイム",
        "cyokuzen",
        "枠 登番選手名級別/支部/年齢 体重 調整 チルト 展示 オリジナル展示データ 展示評価 一周 まわり足 直線",
        10,
        0,
    ),
    "karatsu_comments": (
        3,
        "選手コメント",
        "normal",
        "枠 登番選手名級別/支部/年齢 選手コメント（前日/直前） 履歴",
        4,
        1,
    ),
    "karatsu_ratings": (
        0,
        "出走表・前日予想",
        "syussou",
        "印 枠 登番選手名級別/支部/年齢 FL 平均ST 全国 当地 モーター ボート モーター評価 選手コメント 早見 勝率/2連対率 No/2連対率",
        12,
        4,
    ),
}
_MARKS = {
    f"/modules/yosou/images/ico-mark-0{i}.svg": mark for i, mark in enumerate("◎○△×", 1)
}


def _mark(cell: Tag, cls: str) -> str | None:
    spans = cell.select(f"span.{cls}")
    if len(spans) != 1:
        raise ValueError("唐津の機力欄が不正です")
    icons = spans[0].select(":scope > img")
    # 伸び足のspan内には素性のspanも含まれる。
    if not icons and not spans[0].find(string=lambda s: s.strip(), recursive=False):
        return None
    if len(icons) != 1 or icons[0].get("src") not in _MARKS:
        raise ValueError("唐津の機力記号が不明です")
    return _MARKS[icons[0]["src"]]


def parse_karatsu(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, css, header, width, detail = _PAGES[page]
    doc = BeautifulSoup(body.decode(), "lxml")
    tabs = doc.select("li.current[data-kind] > a")
    group = "syussou" if kind == 0 else "cyokuzen"
    href = f"/modules/yosou/group-{group}.php?day={day:%Y%m%d}&race={race}&if=1&kind={kind}"
    if (
        not doc.title
        or doc.title.get_text(strip=True) != "BOAT RACE からつ"
        or len(tabs) != 1
        or tabs[0].get_text(strip=True) != title
        or tabs[0].parent["data-kind"] != str(kind)
        or tabs[0].get("href") != href
    ):
        raise ValueError("唐津の開催日・R番号・画面が一致しません")
    tables = doc.select(f"table.com-table01.{css}")
    if not tables and "更新までしばらくお待ちください" in doc.get_text():
        return [], [], []
    if (
        len(tables) != 1
        or [
            h.get_text(strip=True).replace(" ", "")
            for h in tables[0].select(":scope > thead th")
        ]
        != header.split()
    ):
        raise ValueError("唐津の表の見出しが不正です")
    rows = tables[0].select(":scope > tbody > tr")
    stride = 2 if detail else 1
    if len(rows) != 6 * stride or (
        detail
        and any(
            len(row.find_all("td", recursive=False)) != detail for row in rows[1::2]
        )
    ):
        raise ValueError("唐津の明細行が不正です")
    idx = header.split().index("枠")
    entries = {}
    ratings, times, comments = [], [], []
    for i in range(0, len(rows), stride):
        cells = rows[i].find_all("td", recursive=False)
        if len(cells) != width or "waku" not in cells[idx].get("class", []):
            raise ValueError("唐津の艇別列が不正です")
        lane = int(cells[idx].get_text(strip=True))
        racer = profile_number(cells[idx + 1])
        if lane not in range(1, 7) or lane in entries or racer in entries.values():
            raise ValueError("唐津の枠・登録番号が不正です")
        entries[lane] = racer
        if kind == 2:
            score = decimal_value(cell_value(cells[9]))
            if score is not None and (
                score not in range(1, 6)
                or "展示評価は5段階評価" not in doc.get_text(strip=True)
            ):
                raise ValueError("唐津の展示評価が不正です")
            times.append(
                Exhibition(
                    lane,
                    *(decimal_value(cell_value(c)) for c in cells[6:9]),
                    exhibition_rating=score,
                    rating_max=5 if score is not None else None,
                    racer_number=racer,
                )
            )
        elif kind == 0:
            # 欠場でも出足・伸び足の印は残る。機番が消えた艇を番組の機材と結び付けない。
            if (
                "state-missed" in cells[0].get("class", [])
                and "欠場" in cells[2].get_text()
                and not cells[7].get_text(strip=True)
                and not cells[7].a
            ):
                continue
            cell = cells[9]
            traits = cell.select("span.sujyo")
            if len(traits) != 1:
                raise ValueError("唐津の素性欄が不正です")
            trait = cell_value(traits[0])
            if trait == "－":
                trait = None
            if trait and len(trait) > 32:
                raise ValueError("唐津の素性が不正です")
            ratings.append(
                Rating(
                    lane,
                    racer,
                    motor_number(cells[7]),
                    trait,
                    _mark(cell, "deashi"),
                    _mark(cell, "nobiashi"),
                    None,
                )
            )
        else:
            for c, cls, label in [
                (cells[2], "zComment", "previous_day"),
                (rows[i + 1].td, "cComment", "update"),
            ]:
                if cls not in c.get("class", []):
                    raise ValueError("唐津のコメント区分が不正です")
                if message := cell_value(c):
                    comments.append(Comment(racer, message, label, None, lane))
    if not any(
        v is not None
        for e in times
        for v in (
            e.lap_time_sec,
            e.turn_time_sec,
            e.straight_time_sec,
            e.exhibition_rating,
        )
    ):
        times = []
    if not any(
        r.motor_rating or r.acceleration_rating or r.straight_rating for r in ratings
    ):
        ratings = []
    return ratings, times, comments
