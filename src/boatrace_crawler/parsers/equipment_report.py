import re
from dataclasses import dataclass
from datetime import date, datetime

from bs4 import BeautifulSoup


@dataclass(frozen=True)
class EquipmentReport:
    # 算出期間は機番ごとに異なる。世代開始日には転用しない。
    periods: dict[int, tuple[date, date] | None]
    usage_start: date | None = None
    ranking_from: date | None = None


def parse_kiryu_report(body: bytes, kind: str, day: date) -> EquipmentReport:
    doc = BeautifulSoup(body.decode(), "lxml")
    label = {"motor": "モーター", "boat": "ボート"}[kind]
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != "BOAT RACE 桐生 Official Site - データファイル"
        or [h.get_text(strip=True) for h in doc.select("h1.ttl01__inner")]
        != [label + "ランキング"]
    ):
        raise ValueError("桐生の機材画面が一致しません")
    if kind == "motor":
        notices = re.findall(
            r"(\d{4}年\d{1,2}月\d{1,2}日)より新モーターを使用いたします。モーターランキングの表示は(\d{4}年\d{1,2}月\d{1,2}日)からとなります。",
            doc.get_text(strip=True),
        )
        if len(notices) != 1:
            raise ValueError("桐生の新モーター告知が確認できません")
        start, ranking = (
            datetime.strptime(x, "%Y年%m月%d日").date() for x in notices[0]
        )
        if start != day or ranking < start:
            raise ValueError("桐生のモーター使用開始日・掲載日が不正です")
        return EquipmentReport({}, start, ranking)
    tables = doc.select("table.table")
    if (
        [v.get_text(strip=True) for v in doc.select(".item-detail-endpoint")]
        != [f"{day:%Y/%m/%d}終了時点"]
        or len(tables) != 1
        or [c.get_text(strip=True) for c in tables[0].select("thead th")]
        != "ボート番号 算出期間 節数 2連対率 勝率 事故率 1着 2着 3着 出走回数 優出回数 優勝回数".split()
    ):
        raise ValueError("桐生のボート一覧の集計日・見出しが不正です")
    periods = {}
    for row in tables[0].select(":scope > tr, :scope > tbody > tr"):
        cells = [c.get_text(strip=True) for c in row.find_all("td", recursive=False)]
        if len(cells) != 12:
            raise ValueError("桐生のボート一覧の列数が不正です")
        number = int(cells[0])
        if not 1 <= number <= 65535 or number in periods:
            raise ValueError("桐生のボート番号が範囲外または重複しています")
        if cells[1] == "-" and cells[2] == "0":
            periods[number] = None
        else:
            start, end = (
                datetime.strptime(x, "%Y/%m/%d").date() for x in cells[1].split("～")
            )
            if not start <= end <= day or int(cells[2]) <= 0:
                raise ValueError("桐生のボート算出期間が不正です")
            periods[number] = (start, end)
    if not periods:
        raise ValueError("桐生のボート一覧が空です")
    return EquipmentReport(periods)
