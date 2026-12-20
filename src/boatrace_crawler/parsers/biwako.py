import re
from datetime import date

from bs4 import BeautifulSoup

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value


def parse_biwako(body: bytes, day: date, race: int) -> list[Exhibition]:
    doc = BeautifulSoup(body.decode("utf-8"), "lxml")
    if not doc.title or doc.title.get_text(strip=True) != "BOAT RACE びわこ":
        raise ValueError("びわこのページではありません")
    href = f"/modules/yosou/cyokuzen.php?day={day:%Y%m%d}&race={race}&if=1&kind=2"
    tabs = doc.select(f'li.link a[href="{href}"]')
    if len(tabs) != 1 or tabs[0].get_text(strip=True) != "オリジナル展示":
        raise ValueError("びわこの開催日・R番号・画面が一致しません")
    message = doc.select_one("li.message")
    if (
        not doc.table
        and message
        and "次節開催までしばらくお待ちください" in message.get_text()
    ):
        return []
    tables = doc.select("table.com-table01.oriten")
    if (
        doc.select("li.link.current a") != tabs
        or len(tables) != 1
        or [th.get_text(strip=True) for th in tables[0].select("thead th")]
        != "枠 登番選手名級別/支部/出身地/年齢 体重 チルト 展示 一周 まわり足 直線 調整".split()
    ):
        raise ValueError("びわこの独自展示表が不正です")
    rows = tables[0].select("tbody tr")
    if len(rows) != 12:
        raise ValueError("びわこの展示行数が不正です")
    result = []
    # 体重の下段は調整重量で、独自展示は上段にのみ記載される。
    for row, adjustment in zip(rows[::2], rows[1::2], strict=True):
        cells = row.find_all("td", recursive=False)
        if (
            len(cells) != 8
            or "waku" not in cells[0].get("class", [])
            or len(adjustment.select("td")) != 1
        ):
            raise ValueError("びわこの展示行が不正です")
        lane = int(cells[0].get_text(strip=True))
        number = cells[1].select_one(".com-toban")
        if not number or not re.fullmatch(
            r"[1-9][0-9]{3}", number.get_text(strip=True)
        ):
            raise ValueError("びわこの登録番号が不正です")
        result.append(
            Exhibition(
                lane,
                *(decimal_value(cell_value(c)) for c in cells[5:8]),
                racer_number=int(number.get_text(strip=True)),
            )
        )
    if sorted(x.entry_number for x in result) != list(range(1, 7)):
        raise ValueError("びわこの枠番が不正です")
    return result
