import re
from datetime import date

from bs4 import BeautifulSoup

from boatrace_crawler.parsers.exhibition import Exhibition, cell_value, decimal_value
from boatrace_crawler.parsers.omura import Comment


def parse_times(body: bytes, day: date, race: int) -> list[Exhibition]:
    doc = BeautifulSoup(body.decode(), "lxml")
    tables = doc.select("table.ta_kyogi")
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != "オリジナル展示｜BOAT RACE 蒲郡オフィシャルサイト"
        or len(tables) != 1
    ):
        raise ValueError("蒲郡のオリジナル展示ではありません")
    rows = tables[0].select("tr")
    if len(rows) != 7 or [c.get_text(strip=True) for c in rows[0].select("th")] != [
        "予想",
        "枠番",
        "選手名登番（期）支部 / 年齢",
        "級別",
        "モーター素性(10段階)",
        "出足",
        "伸び",
        "回り足",
        "展示タイム",
        "一周",
        "まわり足",
        "直線",
    ]:
        raise ValueError("蒲郡の展示表が不正です")
    entries = {}
    result = []
    for row in rows[1:]:
        cells = row.find_all("td", recursive=False)
        if len(cells) != 12 or "waku" not in cells[1].get("class", []):
            raise ValueError("蒲郡の艇別列が不正です")
        lane = int(cells[1].get_text(strip=True))
        link = cells[2].select_one(".name a[onclick]")
        number = cells[2].select_one(".number")
        match = number and re.match(r"([1-9][0-9]{3})（", number.get_text(strip=True))
        if (
            not match
            or not link
            or f"'a#sensyu{day:%Y%m%d}{race:02d}{lane:02d}'" not in link["onclick"]
        ):
            raise ValueError("蒲郡の開催日・R・枠または登録番号が不正です")
        racer = int(match[1])
        if not 1 <= lane <= 6 or lane in entries or racer in entries.values():
            raise ValueError("蒲郡の枠・登録番号が不正です")
        entries[lane] = racer
        times = [
            decimal_value(None if v == "─" else v) for v in map(cell_value, cells[9:])
        ]
        result.append(Exhibition(lane, *times, racer_number=racer))
    return (
        result
        if any(
            v is not None
            for e in result
            for v in (e.lap_time_sec, e.turn_time_sec, e.straight_time_sec)
        )
        else []
    )


def _values(js: str, function: str, key: str, field: str) -> dict[int, str]:
    # 配信スクリプトは実行せず、該当関数の番号別の文字列代入だけを読む。
    blocks = re.findall(
        rf"function\s+{function}\s*\([^)]*\)\s*\{{(.*?)return\s+{field}\s*;", js, re.S
    )
    if len(blocks) != 1:
        raise ValueError(f"蒲郡の{function}が不正です")
    block = blocks[0]
    pattern = rf"""if\s*\(\s*{key}\s*===\s*(['"])([0-9]+)\1\s*\)\s*\{{\s*{field}\s*=\s*(['"])([^\r\n]*?)\3\s*;?\s*\}}"""
    values = {}
    for _, number, _, value in re.findall(pattern, block):
        n = int(number)
        if n in values or not (
            1 <= n <= 99 if key == "strMotor" else 1000 <= n <= 9999
        ):
            raise ValueError("蒲郡の機番または登録番号が不正です")
        values[n] = value
    if len(values) != len(re.findall(r"\bif\s*\(", block)):
        raise ValueError("蒲郡の配信形式が不正です")
    return values


def parse_daily_comments(body: bytes) -> list[Comment]:
    js = body.decode()
    return [
        Comment(racer, message, kind, None)
        for func, kind in (
            ("funcBeforeComment", "previous_day"),
            ("funcToDayComment", "same_day"),
        )
        # 開催初日は前日記事の関数自体がない。
        if func != "funcBeforeComment" or func in js
        for racer, message in _values(js, func, "strTouban", "strComment").items()
        if message.strip()
    ]


type MotorMarks = tuple[str | None, str | None, str | None, str | None]


def parse_motor_marks(body: bytes) -> dict[int, MotorMarks]:
    js = body.decode()
    powers = _values(js, "funcSujo", "strMotor", "strSujo")
    marks = _values(js, "funcHyoka", "strMotor", "strHyoka")
    # 番記者の機力診断の表示処理。10は空欄、0は満点の10。画像はaltの表記に戻す。
    symbols = (None, "◎", "○", "△", "★", "×")
    result = {}
    for motor in powers.keys() | marks.keys():
        power = powers.get(motor, "10")
        code = marks.get(motor, "000")
        if not re.fullmatch("10|[0-9新]", power) or not re.fullmatch("[0-5]{3}", code):
            raise ValueError("蒲郡の機力評価が不正です")
        values = (
            {"10": None, "0": "10"}.get(power, power),
            *(symbols[int(c)] for c in code),
        )
        if any(values):
            result[motor] = values
    return result
