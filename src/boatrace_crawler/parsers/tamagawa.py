import re
from datetime import date

from bs4 import BeautifulSoup

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.stadium import racer_number


def parse_tamagawa(body: bytes, day: date, race: int) -> list[Exhibition]:
    # 開催日は取得URLで照合する。R番号は親画面用のタブにのみ載る。
    html = body.decode("utf-8")
    doc = BeautifulSoup(html, "html.parser")
    if not doc.title or doc.title.get_text(strip=True) != "BOAT RACE 多摩川":
        raise ValueError("多摩川のページではありません")
    tables = doc.select("table.par-table01.normal")
    if not doc.table and "次節開催までしばらくお待ちください" in doc.get_text():
        return []
    selected = re.findall(
        r'<li class="js-race-num com-tab-list [^"]*\bcurrent" race="(\d+)"',
        html.replace(r"\"", '"'),
    )
    if (
        selected != [str(race)]
        or len(tables) != 1
        or [th.get_text(strip=True) for th in tables[0].select("thead th")]
        != "枠 級別/登録番号選手名支部/出身地/年齢 体重 調整 チルト 展示 オリジナル展示データ 一周 まわり足 直線".split()
    ):
        raise ValueError("多摩川のR番号・独自展示表が不正です")
    result = []
    rows = tables[0].select("tbody tr")
    # 未掲載時だけ、独自展示の3列が6艇分まとめて1セルになる。
    unavailable = False
    for index, row in enumerate(rows):
        cells = row.find_all("td", recursive=False)
        if index == 0 and len(cells) == 7:
            notice = cells[-1]
            unavailable = (
                notice.get("colspan") == "3"
                and notice.get("rowspan") == "6"
                and notice.get_text(strip=True) == "表示するデータがありません"
                and not notice.img
            )
        width = (7 if index == 0 else 6) if unavailable else 9
        if len(cells) != width or "waku" not in cells[0].get("class", []):
            raise ValueError("多摩川の展示行が不正です")
        lane = int(cells[0].get_text(strip=True))
        racer = racer_number(cells[1])
        profile = cells[1].select_one(".com-rname a[href]")
        if not profile or not profile["href"].endswith(f"?toban={racer}"):
            raise ValueError("多摩川の登録番号が一致しません")
        times = (
            (None, None, None)
            if unavailable
            else tuple(
                None if (value := cell_value(c)) == "-.--" else decimal_value(value)
                for c in cells[6:9]
            )
        )
        result.append(
            Exhibition(
                lane,
                *times,
                racer_number=racer,
            )
        )
    if sorted(x.entry_number for x in result) != list(range(1, 7)):
        raise ValueError("多摩川の枠番が不正です")
    return [] if unavailable else result
