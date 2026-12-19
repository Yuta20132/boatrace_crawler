import json
from datetime import date
from decimal import Decimal

from . import Object, Race, _object, _race, _unique


def _number(value: object, high: int) -> int:
    if type(value) is not int or not 1 <= value <= high:
        raise ValueError(f"番号が不正です {value}")
    return value


def _boats(row: Object, program: bool) -> Object:
    boats = row.get("boats", row.get("race_results"))
    if not isinstance(boats, list):
        raise ValueError("boats 配列が必要です")
    racers = {}
    for item in boats:
        boat = _object(item, "boats[]")
        lane = str(_number(boat.get("racer_boat_number", boat.get("boat_number")), 6))
        if lane in racers:
            raise ValueError(f"枠番重複 {lane}")
        fields = {
            k.removeprefix("racer_").removeprefix("assigned_"): v
            for k, v in boat.items()
            if k.startswith("racer_") and k != "racer_boat_number"
        }
        if program:
            fields["rank_number"] = fields.get("class_number")
            # 旧v3の top_1_percent はv1の勝率と同じ点数（全国・当地）。
            for area in ("national", "local"):
                fields[area + "_win_rate"] = fields.get(area + "_top_1_percent")
        else:
            for k in ("course_number", "start_timing", "place_number"):
                fields.setdefault(k, boat.get(k))
            place = boat.get("result", boat.get("place", boat.get("rank")))
            if place is not None:
                fields["place_number_source"] = str(place)
                if fields.get("place_number") is None and str(place).isdecimal():
                    fields["place_number"] = int(place)
            if fields.get("course_number") is None:
                fields["course_number"] = boat.get("course")
            if fields.get("start_timing") is None:
                fields["start_timing"] = boat.get("st")
        racers[lane] = fields
    return racers


def _payouts(raw: object) -> Object:
    output = {}
    if isinstance(raw, list):
        grouped = {}
        for row in raw:
            item = _object(row, "payouts[]")
            bet = item.get("bet_type", item.get("type", item.get("name")))
            if not isinstance(bet, str):
                raise ValueError("払戻の賭式が不明です")
            grouped.setdefault(bet, []).append(item)
        raw = grouped
    for bet, items in _object(raw, "payouts").items():
        if bet == "quinellaPlace":
            bet = "quinella_place"
        for row in items if isinstance(items, list) else [items]:
            item = _object(row, "payouts[]")
            amount = next(
                (
                    item[k]
                    for k in ("payout", "amount", "pay", "yen")
                    if item.get(k) is not None
                ),
                None,
            )
            combination = next(
                (
                    item[k]
                    for k in ("combination", "number", "numbers", "result")
                    if item.get(k) is not None
                ),
                None,
            )
            if isinstance(combination, int):
                combination = str(combination)
            output.setdefault(bet, []).append(
                {**item, "amount": amount, "combination": combination}
            )
    return output


def _result(row: Object, boats: Object) -> Object:
    fields = {k.removeprefix("race_"): v for k, v in row.items()}
    refunds = fields.get("refunds")
    amounts = fields.get("payouts", fields.get("payout", {}))
    if isinstance(refunds, dict) or (
        isinstance(refunds, list) and refunds and isinstance(refunds[0], dict)
    ):
        if amounts:
            raise ValueError("払戻と返還の構造が重複しています")
        amounts, refunds = refunds, None
    return {
        **fields,
        "racers": boats,
        "refunds": refunds,
        "payouts": _payouts(amounts),
        "wind_speed": fields.get("wind", fields.get("wind_speed")),
        "wave_height": fields.get("wave", fields.get("wave_height")),
        "air_temperature": fields.get("temperature", fields.get("air_temperature")),
        "weather_number_source": fields.get("weather"),
        "wind_direction_number_source": fields.get("wind_direction"),
    }


def parse_legacy(body: bytes, day: date, source: str) -> list[Race]:
    if source not in ("programs_v3", "results_v2"):
        raise ValueError("旧APIの取得元が不正です")
    program = source == "programs_v3"
    key = "programs" if program else "results"
    payload = _object(
        json.loads(body, parse_float=Decimal, object_pairs_hook=_unique), "JSON"
    )
    if not isinstance(payload.get(key), list):
        raise ValueError(f"{key} 配列が必要です")
    races = []
    seen = set()
    for item in payload[key]:
        row = _object(item, key)
        if row.get("date", row.get("race_date")) != day.isoformat():
            raise ValueError(f"{day}: 開催日が一致しません")
        stadium = _number(row.get("stadium_number", row.get("race_stadium_number")), 24)
        number = _number(row.get("number", row.get("race_number")), 12)
        if (stadium, number) in seen:
            raise ValueError(f"{day} 場{stadium} {number}R 重複")
        seen.add((stadium, number))
        boats = _boats(row, program)
        if program:
            data = {
                **row,
                "racers": boats,
                "grade_number_source": row.get("grade_label"),
                "day_number_source": row.get("day_label"),
            }
        else:
            # 枠だけを用意し、結果側の登録番号を出走表に転記しない。
            data = {
                "racers": {lane: {} for lane in boats},
                "result": _result(row, boats),
            }
        races.append(_race(data, day, stadium, number, source=source))
    return races
