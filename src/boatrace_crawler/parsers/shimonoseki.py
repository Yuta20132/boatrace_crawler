from datetime import date

from bs4 import Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import race_document, racer_number

# 下関の ico_3 は×、ico_4 は△。尼崎の icon_3、icon_4 とは逆順。
_ICONS = {f"/cdn/pc/images/yosou/ico_{i}.png": mark for i, mark in enumerate("◎○×△", 1)}
_PAGES = {
    "shimonoseki_race": (
        2,
        "オリジナル展示データ",
        "oriten",
        "枠 登録番号 体重 チルト 展示タイム 一周 まわり足 直線 調整",
        8,
        1,
    ),
    "shimonoseki_comments": (
        3,
        "選手コメント",
        "comment",
        "枠 登録番号 前日コメント 過去コメント",
        4,
        0,
    ),
    "shimonoseki_ratings": (
        0,
        "選手成績",
        "syussou",
        "印 枠 登録番号 FL 平均ST 全国 当地 ボート モーター モーター評価 早見",
        11,
        4,
    ),
}


def _mark(item: Tag) -> str | None:
    images = item.select("img")
    if not images:
        return None
    mark = _ICONS.get(images[0].get("src"))
    if len(images) != 1 or not mark:
        raise ValueError("下関の機力評価画像が不明です")
    return mark


def parse_shimonoseki(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, css, header, width, detail = _PAGES[page]
    doc = race_document(body, day, race, kind, title, "下関")
    tables = doc.select(f"table.{css}")
    if not tables and "更新までしばらくお待ちください" in doc.get_text():
        return [], [], []
    if len(tables) != 1:
        raise ValueError("下関の対象表を特定できません")
    table = tables[0]
    headers = [h.get_text(strip=True) for h in table.select("thead th")]
    expected = header.split()
    lane_index = expected.index("枠")
    if len(headers) < len(expected) or "登録番号" not in headers[lane_index + 1]:
        raise ValueError("下関の登録番号欄がありません")
    headers[lane_index + 1] = "登録番号"
    if headers[: len(expected)] != expected:
        raise ValueError("下関の見出しが不正です")
    # 過去コメント内の履歴表と、調整重量・2連対率の明細行を除外する。
    rows = table.select(":scope > tbody > tr")
    if detail:
        if len(rows) != 12 or any(
            len(r.find_all("td", recursive=False)) != detail for r in rows[1::2]
        ):
            raise ValueError("下関の明細行が不正です")
        rows = rows[::2]
    if len(rows) != 6:
        raise ValueError("下関の艇数が不正です")
    entries = {}
    exhibitions = []
    comments = []
    ratings = []
    for row in rows:
        cells = row.find_all("td", recursive=False)
        if len(cells) != width or "waku" not in cells[lane_index].get("class", []):
            raise ValueError("下関の列数または枠欄が不正です")
        lane = int(cells[lane_index].get_text(strip=True))
        racer = racer_number(cells[lane_index + 1])
        if lane not in range(1, 7) or lane in entries or racer in entries.values():
            raise ValueError("下関の枠または登録番号が不正です")
        entries[lane] = racer
        if kind == 2:
            lap, turn, straight = (decimal_value(cell_value(c)) for c in cells[5:8])
            exhibitions.append(
                Exhibition(lane, lap, turn, straight, racer_number=racer)
            )
        elif kind == 3:
            message = cell_value(cells[2])
            if message:
                comments.append(Comment(racer, message, "before_race", None, lane))
        else:
            motor = int(cells[8].get_text(strip=True))
            items = cells[9].select("ul.motor_hyouka_list > li")
            if motor <= 0 or [item.get_text(strip=True) for item in items] != [
                "出足：",
                "伸足：",
                "回足：",
            ]:
                raise ValueError("下関の機番またはモーター評価欄が不正です")
            ratings.append(Rating(lane, racer, motor, None, *map(_mark, items)))
    if not any(
        e.lap_time_sec is not None
        or e.turn_time_sec is not None
        or e.straight_time_sec is not None
        for e in exhibitions
    ):
        exhibitions = []
    if not any(
        r.acceleration_rating or r.straight_rating or r.turn_rating for r in ratings
    ):
        ratings = []
    return ratings, exhibitions, comments
