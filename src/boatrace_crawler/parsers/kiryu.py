import re
from datetime import date

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment, Rating
from boatrace_crawler.parsers.stadium import mobile_mark


def _rows(
    doc: BeautifulSoup, selector: str, headers: str, width: int, detail: int = 0
) -> dict[int, list[Tag]]:
    tables = doc.select(selector)
    if (
        len(tables) != 1
        or [h.get_text(strip=True) for h in tables[0].select(":scope > thead th")]
        != headers.split()
    ):
        raise ValueError("桐生の見出しが不正です")
    rows = tables[0].select(":scope > tbody > tr")
    if detail:
        if len(rows) != 12 or any(
            len(r.find_all("td", recursive=False)) != detail for r in rows[1::2]
        ):
            raise ValueError("桐生の明細行が不正です")
        rows = rows[::2]
    entries = {}
    for row in rows:
        cells = row.find_all("td", recursive=False)
        if len(cells) != width:
            raise ValueError("桐生の列数が不正です")
        lane = int(cells[0].get_text(strip=True))
        if (
            lane not in range(1, 7)
            or lane in entries
            or f"im_color{lane}" not in cells[0].get("class", [])
        ):
            raise ValueError("桐生の艇番が不正です")
        entries[lane] = cells
    if len(entries) != 6:
        raise ValueError("桐生の艇数が不正です")
    return entries


def _racers(rows: dict[int, list[Tag]]) -> dict[int, int]:
    racers = {}
    for lane, cells in rows.items():
        link = cells[1].select_one("a.pname")
        match = re.search(
            r"\?toban=([1-9][0-9]{3})$", link.get("href", "") if link else ""
        )
        if not match or int(match[1]) in racers.values():
            raise ValueError("桐生の登録番号が不正です")
        racers[lane] = int(match[1])
    return racers


def _hayami_day_matches(programs: dict[int, list[Tag]], day: date) -> bool:
    days = set()
    for cells in programs.values():
        for link in cells[7].select("a[href]"):
            match = re.search(r"[?&]day=(\d{8})", link.get("href", ""))
            if match:
                days.add(match[1])
    return bool(days) and days == {day.strftime("%Y%m%d")}


def parse_kiryu(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    doc = BeautifulSoup(body.decode(), "lxml")
    if (
        doc.select(".not_odds .error")
        and not doc.table
        and set(doc.stripped_strings) == {"更新までしばらくお待ちください"}
    ):
        return [], [], []
    if page == "kiryu_race":
        if "半周・まわり足・直線タイムはBOATRACE桐生独自計測値です" not in doc.get_text(
            strip=True
        ):
            raise ValueError("桐生の独自展示ではありません")
        # スタート展示は進入順のため艇番を使って突き合わせる。
        racers = _racers(
            _rows(
                doc, ".sttenji > table.bdr_l_n", "艇番 選手名 並び スタート展示 ST", 7
            )
        )
        rows = _rows(
            doc,
            ".cyoku1 > table.bdr_l_n",
            "艇番 体重 チルト 展示タイム オリジナル展示データ 調整 半周 まわり足 直線",
            7,
            1,
        )
        times = []
        for lane, cells in rows.items():
            half, turn, straight = (decimal_value(cell_value(c)) for c in cells[4:7])
            times.append(
                Exhibition(
                    lane,
                    None,
                    turn,
                    straight,
                    racer_number=racers[lane],
                    half_lap_time_sec=half,
                )
            )
        if not any(
            v is not None
            for t in times
            for v in (t.half_lap_time_sec, t.turn_time_sec, t.straight_time_sec)
        ):
            times = []
        return [], times, []
    if page != "kiryu_ratings":
        raise ValueError("桐生の対象画面が不正です")
    programs = _rows(
        doc,
        ".racer > table.bdr_l_n",
        "艇番 登録番号/選手名級別/支部/出身地/年齢 FL 平均ST 全国 当地 モーター 早見 勝率２連対率 番号２連対率",
        8,
        3,
    )
    racers = _racers(programs)
    rows = _rows(
        doc, ".motor_sujou > table.bdr_l_n", "艇番 No モーター素性 記者コメント 履歴", 5
    )
    ratings = []
    for lane, cells in rows.items():
        # 欠場艇は番組と素性の機番が空。機番は作らず、その枠の評価だけを除く。
        if "欠場" in programs[lane][1].get_text() and not cells[1].get_text(strip=True):
            if programs[lane][6].get_text(strip=True):
                raise ValueError("桐生の機番・登録番号が一致しません")
            continue
        motor = int(cells[1].get_text(strip=True))
        link = cells[1].select_one("a[data-motornum]")
        number = programs[lane][1].select_one(".toban-fsize")
        if (
            motor <= 0
            or not link
            or int(link["data-motornum"]) != motor
            or int(programs[lane][6].get_text(strip=True)) != motor
            or not number
            or int(number.get_text(strip=True)) != racers[lane]
        ):
            raise ValueError("桐生の機番・登録番号が一致しません")
        dates = cells[4].select(".item-date")
        if dates:
            shown = dates[0].get_text(strip=True)
            requested = day.strftime("%Y/%m/%d")
            if shown != requested:
                # 節の2日目以降、履歴の先頭は前日以前の記者コメント日。
                # 早見リンクの day が要求日なら、そのページの評価だけを使う。
                try:
                    shown_day = date.fromisoformat(shown.replace("/", "-"))
                except ValueError as exc:
                    raise ValueError("桐生の表示日が一致しません") from exc
                if shown_day >= day or not _hayami_day_matches(programs, day):
                    raise ValueError("桐生の表示日が一致しません")
        mark = mobile_mark(cells[2])
        if mark == "×":
            raise ValueError("桐生のモーター素性は3段階です")
        ratings.append(Rating(lane, racers[lane], motor, mark, None, None, None))
    return ratings if any(r.motor_rating for r in ratings) else [], [], []
