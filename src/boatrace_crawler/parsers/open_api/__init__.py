import json
import re
from datetime import date
from decimal import Decimal
from typing import Any

from .models import (
    EntryProgram,
    EntryResult,
    Payout,
    Preview,
    Race,
    RaceProgram,
    Result,
    Weather,
)

type Object = dict[str, Any]


def _object(value: object, path: str) -> Object:
    if not isinstance(value, dict):
        raise ValueError(f"{path}: オブジェクトが必要です")
    return value


def _unique(items: list[tuple[str, Any]]) -> Object:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("JSONキーが重複しています")
    return result


def _numbered(value: object, path: str, limit: int) -> dict[int, Object]:
    rows = {}
    for key, item in _object(value, path).items():
        if (
            not re.fullmatch("[0-9]{1,2}", key)
            or not 1 <= int(key) <= limit
            or int(key) in rows
        ):
            raise ValueError(f"{path}[{key}]: 番号の範囲外または重複")
        rows[int(key)] = _object(item, f"{path}[{key}]")
    return rows


def _check(row: Object, expected: Object, path: str) -> None:
    for field, value in expected.items():
        if field in row and (
            type(row[field]) is not type(value) or row[field] != value
        ):
            raise ValueError(f"{path}.{field}: {value} と一致しません")


def _entries[T: (EntryProgram, Preview, EntryResult)](
    block: Object, path: str, model: type[T], lanes: set[int] | None = None
) -> list[T]:
    rows = _numbered(
        block.get("racers", {} if lanes is not None else None), f"{path}.racers", 6
    )
    entries = []
    for lane, row in rows.items():
        key = f"{path}.racers[{lane}]"
        if lanes is not None and lane not in lanes:
            raise ValueError(f"{key}: 出走表にない枠番")
        _check(row, {"entry_number": lane}, key)
        try:
            entries.append(model.model_validate({**row, "entry_number": lane}))
        except ValueError as exc:
            raise ValueError(f"{key}: {exc}") from exc
    return entries


def _result(block: Object, lanes: set[int]) -> Result | None:
    entries = _entries(block, "result", EntryResult, lanes)
    payouts = []
    for bet, items in _object(block.get("payouts", {}), "result.payouts").items():
        if not isinstance(items, list):
            raise ValueError(f"result.payouts.{bet}: 配列が必要です")
        for index, item in enumerate(items):
            row = _object(item, f"result.payouts.{bet}[{index}]")
            payout = Payout.model_validate(
                {**row, "bet_type": bet, "item_index": index}
            )
            if payout.amount_yen is not None or payout.label or payout.combination:
                payouts.append(payout)
    result = Result.model_validate({**block, "entries": entries, "payouts": payouts})
    # 選手名や登録番号だけが掲載されていても結果とはみなさない。
    if (
        result.technique_number is not None
        or result.technique_label
        or result.result_status
        or result.remarks
        or result.refund_entries
        or payouts
        or any(
            e.place_code is not None
            or e.place_label
            or e.actual_st is not None
            or e.actual_course is not None
            for e in entries
        )
    ):
        return result
    return None


def _race(
    row: Object, day: date, stadium: int, number: int, *, source: str = "open_api"
) -> Race:
    identity = {
        "date": day.isoformat(),
        "stadium_number": stadium,
        "race_number": number,
    }
    _check(row, identity, "program")
    entries = _entries(row, "program", EntryProgram)
    lanes = {e.entry_number for e in entries}
    weather = []
    previews = []
    result = None
    for phase in ("preview", "result"):
        if row.get(phase) is None:
            continue
        block = _object(row[phase], phase)
        _check(block, identity, phase)
        observation = Weather.model_validate({**block, "phase": phase})
        observation.derive_wind(source)
        if observation.model_dump(exclude={"phase"}, exclude_none=True):
            weather.append(observation)
        if phase == "preview":
            for p in _entries(block, phase, Preview, lanes):
                # 展示前にも parts=[] が配信される。
                if p.parts or p.model_dump(
                    exclude={"entry_number", "parts"}, exclude_none=True
                ):
                    previews.append(p)
        else:
            result = _result(block, lanes)
    return Race(
        race_date=day,
        stadium_number=stadium,
        race_number=number,
        program=RaceProgram.model_validate(row),
        entries=entries,
        previews=previews,
        weather=weather,
        result=result,
    )


def parse_daily(body: bytes, day: date) -> list[Race]:
    path = "programs"
    races = []
    try:
        payload = _object(
            json.loads(body, parse_float=Decimal, object_pairs_hook=_unique), "JSON"
        )
        programs = _object(payload.get("programs"), path)
        for stadium, block in _numbered(
            programs.get("stadiums"), "programs.stadiums", 24
        ).items():
            path = f"programs.stadiums[{stadium}]"
            _check(block, {"stadium_number": stadium, "date": day.isoformat()}, path)
            for number, row in _numbered(
                block.get("races"), f"{path}.races", 12
            ).items():
                path = f"programs.stadiums[{stadium}].races[{number}]"
                races.append(_race(row, day, stadium, number))
    except ValueError as exc:
        raise ValueError(f"{day} {path}: {exc}") from exc
    return races
