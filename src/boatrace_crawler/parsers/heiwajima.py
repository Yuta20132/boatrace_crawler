import re
from dataclasses import dataclass
from datetime import date, datetime

from bs4 import BeautifulSoup

from boatrace_crawler.parsers.exhibition import cell_value
from boatrace_crawler.parsers.gamagori import MotorMarks


@dataclass(frozen=True)
class Assessment:
    updated: date
    start: date
    marks: dict[tuple[int, int], MotorMarks]


def parse_heiwajima(body: bytes) -> Assessment:
    doc = BeautifulSoup(body.decode(), "lxml")
    tables = doc.select("table#ta_motor.ta_motor_h")
    heads = "順位 機番▼ 今節使用者▼ 前検タイム▼ ２連率(モーター)▼ 優出▼ 優勝▼ 評価▼ 出足▼ 伸び▼ おかぺん短評"
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != "モーター情報｜ボートレース平和島オフィシャルサイト"
        or len(tables) != 1
        or [c.get_text(strip=True) for c in tables[0].select("thead th")]
        != heads.split()
    ):
        raise ValueError("平和島のモーター評価表が一致しません")
    dates = re.findall(
        r"集計…(\d+年\d+月\d+日)～(\d+年\d+月\d+日)\s*◆更新日時：(\d+年\d+月\d+日)",
        doc.get_text(strip=True),
    )
    if len(dates) != 1:
        raise ValueError("平和島の集計期間・更新日が不正です")
    first, last, updated = (
        datetime.strptime(x, "%Y年%m月%d日").date() for x in dates[0]
    )
    if not first <= last <= updated:
        raise ValueError("平和島の集計期間と更新日が矛盾します")
    grades = "SS S A+ A A- B+ B B- C D E".split()
    symbols = "◉◎○▲△×"
    legend = doc.select_one("div.read.big")
    if (
        not legend
        or [s.get_text(strip=True) for s in legend.select(".hyoka")] != grades
        or "出足・伸び順…" + symbols not in "".join(legend.get_text().split())
    ):
        raise ValueError("平和島の評価順が不明です")
    marks = {}
    motors = set()
    racers = set()
    for row in tables[0].select(":scope > tbody > tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != 11 or not (number := cells[2].select_one("span.no")):
            raise ValueError("平和島の機番・使用者欄が不正です")
        motor = int(cells[1].get_text(strip=True))
        racer = int(number.get_text(strip=True))
        if (
            not 1 <= motor <= 65535
            or motor in motors
            or not 1000 <= racer <= 9999
            or racer in racers
        ):
            raise ValueError("平和島の機番・登録番号が範囲外または重複しています")
        motors.add(motor)
        racers.add(racer)
        grade, accel, straight = map(cell_value, cells[7:10])
        if (grade and grade not in grades) or any(
            v and v not in tuple(symbols) for v in (accel, straight)
        ):
            raise ValueError("平和島のモーター評価が不明です")
        marks[racer, motor] = (grade, accel, straight, None)
    if not marks:
        raise ValueError("平和島の機番が未掲載です")
    return Assessment(updated, first, marks)


def motor_roster(notice: bytes, body: bytes, start: date) -> list[int]:
    doc = BeautifulSoup(notice.decode(), "lxml")
    # 集計起点だけでは一斉交換を確定せず、告知本文・掲載年も照合する。
    events = []
    for header in doc.select("dt"):
        detail = header.find_next_sibling()
        if not detail or detail.name != "dd" or not header.span:
            continue
        match = re.search(
            r"ボートレース平和島では、(\d+)月(\d+)日より新モーターでのレースを開催",
            detail.get_text(strip=True),
        )
        if match:
            posted = datetime.strptime(
                header.span.get_text(strip=True), "%Y/%m/%d"
            ).date()
            if (
                posted <= start
                and date(posted.year, int(match[1]), int(match[2])) == start
            ):
                events.append(posted)
    report = parse_heiwajima(body)
    if len(events) != 1 or report.start != start:
        raise ValueError("平和島の新モーター告知・集計開始日と指定日が一致しません")
    return sorted(motor for _, motor in report.marks)
