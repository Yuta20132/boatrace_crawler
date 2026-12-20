from datetime import date

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import race_document, racer_number

_PAGES = {
    "mikuni_race": (
        2,
        "オリジナル展示データ",
        "oriten",
        "枠 級別/登録番号選手名支部/出身地/年齢 体重 チルト 展示タイム 一周 まわり足 直線 調整",
        8,
        1,
    ),
    "mikuni_comments": (
        0,
        "選手成績",
        "syussou",
        "評価 枠 級別/登録番号選手名支部/出身地/年齢 FL 平均ST 全国 当地 モーター ボート 選手コメント 早見 勝率2連対率 No.2連対率",
        11,
        4,
    ),
}


def parse_mikuni(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    kind, title, css, header, width, detail = _PAGES[page]
    doc = race_document(body, day, race, kind, title, "三国")
    tables = doc.select(f"table.{css}")
    if not tables and "更新までしばらくお待ちください" in doc.get_text():
        return [], [], []
    if (
        len(tables) != 1
        or [h.get_text(strip=True) for h in tables[0].select(":scope > thead th")]
        != header.split()
    ):
        raise ValueError("三国の見出しが不正です")
    rows = tables[0].select(":scope > tbody > tr")
    if len(rows) != 12 or any(
        len(row.find_all("td", recursive=False)) != detail for row in rows[1::2]
    ):
        raise ValueError("三国の明細行が不正です")
    idx = header.split().index("枠")
    entries = {}
    times, comments = [], []
    for row in rows[::2]:
        cells = row.find_all("td", recursive=False)
        if len(cells) != width or "waku" not in cells[idx].get("class", []):
            raise ValueError("三国の艇別列が不正です")
        lane = int(cells[idx].get_text(strip=True))
        racer = racer_number(cells[idx + 1])
        if lane not in range(1, 7) or lane in entries or racer in entries.values():
            raise ValueError("三国の枠・登録番号が不正です")
        entries[lane] = racer
        if kind == 2:
            times.append(
                Exhibition(
                    lane,
                    *(decimal_value(cell_value(c)) for c in cells[5:8]),
                    racer_number=racer,
                )
            )
        else:
            # 同じセル内の履歴には別日の発言も含まれる。
            for history in cells[9].select("div.comment_history"):
                history.decompose()
            if cells[9].select_one("table"):
                raise ValueError("三国の過去コメント欄が不正です")
            if message := cell_value(cells[9]):
                comments.append(Comment(racer, message, "before_race", None, lane))
    if not any(
        v is not None
        for e in times
        for v in (e.lap_time_sec, e.turn_time_sec, e.straight_time_sec)
    ):
        times = []
    return [], times, comments
