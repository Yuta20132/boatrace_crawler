from datetime import date
from decimal import Decimal


def parse_period(body: bytes, year: int, half: int) -> list[tuple[dict, dict]]:
    rows = []
    for line in body.splitlines():
        if not line:
            continue
        if len(line) != 416 or int(line[174:178]) != year or int(line[178:179]) != half:
            raise ValueError("期別成績の長さまたは適用期が不一致です")
        era = {b"S": 1925, b"H": 1988, b"R": 2018}.get(line[41:42])
        if not era:
            raise ValueError("生年月日の元号が不明です")
        n = int(line[:4])
        profile = dict(
            racer_number=n,
            name=line[4:20].decode("cp932").strip(),
            gender_code=int(line[48:49]),
            birth_date=date(era + int(line[42:44]), int(line[44:46]), int(line[46:48])),
            height_cm=int(line[51:54]),
            registration_period=int(line[195:198]),
        )
        stat = dict(
            racer_number=n,
            period_year=year,
            period_half=half,
            start_date=date.fromisoformat(line[179:187].decode()),
            end_date=date.fromisoformat(line[187:195].decode()),
            class_label=line[39:41].decode().strip(),
            win_rate=Decimal(int(line[58:62])) / 100,
            top2_percent=Decimal(int(line[62:66])) / 10,
            starts=int(line[72:75]),
            average_st=Decimal(int(line[79:82])) / 100,
        )
        rows.append((profile, stat))
    if not rows or len(set(p["racer_number"] for p, _ in rows)) != len(rows):
        raise ValueError("期別成績が空または重複しています")
    return rows
