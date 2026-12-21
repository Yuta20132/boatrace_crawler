import json
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.parsers.archive import year_members
from boatrace_crawler.parsers.open_api.legacy import parse_legacy
from boatrace_crawler.services import backfill

DAY = date(2026, 12, 17)


def test_plan(monkeypatch):
    monkeypatch.setattr(backfill, "today_jst", lambda: date(2026, 12, 19))
    assert list(backfill.plan(date(2023, 12, 31), date(2025, 1, 1))) == [
        (date(2023, 12, 31), "archive"),
        (date(2024, 1, 1), "archive_zip"),
        (date(2025, 1, 1), "open_api"),
    ]
    for first, last, source in [
        (DAY, DAY, "archive_zip"),
        (DAY, DAY, "archive"),
        (DAY, date(2026, 12, 19), "auto"),
        (DAY, date(2026, 12, 1), "auto"),
        (DAY, DAY, "../bad"),
    ]:
        with pytest.raises(ValueError):
            list(backfill.plan(first, last, source))


def test_local_bounds(monkeypatch, tmp_path):
    from boatrace_crawler import cli
    from boatrace_crawler.services.import_daily import Counts

    monkeypatch.setenv("DB_NAME", "boatrace")
    monkeypatch.setenv("DB_PASSWORD", "test")
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(backfill, "today_jst", lambda: date(2026, 12, 19))
    calls = []

    def collect(engine, root, day, source, fetcher, force):
        calls.append((engine.url.database, day, source))
        return 1, Counts(races=1, entries=6)

    monkeypatch.setattr(cli, "collect_day", collect)
    call = CliRunner().invoke(
        app, ["backfill", "--start-date", "2026-10-31", "--end-date", "2026-11-01"]
    )
    assert call.exit_code == 0, call.output
    assert calls == [
        ("boatrace", date(2026, 10, 31), "open_api"),
        ("boatrace", date(2026, 11, 1), "open_api"),
    ]


def test_legacy_program():
    row = {
        "date": str(DAY),
        "stadium_number": 24,
        "number": 1,
        "boats": [
            {
                "racer_boat_number": 2,
                "racer_number": 4500,
                "racer_assigned_boat_number": 65,
                "racer_national_top_1_percent": 5.23,
            },
            {"racer_boat_number": 1},
        ],
    }

    def parse():
        return parse_legacy(
            json.dumps({"programs": [row]}).encode(), DAY, "programs_v3"
        )[0]

    a, b = parse().entries
    assert (a.entry_number, a.boat_number, a.national_win_rate) == (
        2,
        65,
        Decimal("5.23"),
    )
    assert b.boat_number is None
    row["boats"].append({"racer_boat_number": 1})
    with pytest.raises(ValueError, match="重複"):
        parse()
    row["date"] = "2026-12-16"
    with pytest.raises(ValueError, match="開催日"):
        parse()


@pytest.mark.parametrize("actual", [True, False])
def test_results(actual):
    row = {
        "race_date": str(DAY),
        "race_stadium_number": 24,
        "race_number": 1,
        "race_wind": 0,
        "refunds": [1],
        "payouts": {
            "win": [
                {"combination": "2", "payout": 0},
                {"combination": "3", "payout": 120},
            ]
        },
    }
    if actual:
        row["boats"] = [
            {
                "racer_boat_number": 1,
                "racer_number": 4501,
                "racer_start_timing": -0.02,
                "racer_place_number": 7,
            }
        ]
    else:
        row["race_results"] = [
            {"boat_number": 1, "racer_number": 4501, "start_timing": -0.02, "result": 7}
        ]
    race = parse_legacy(json.dumps({"results": [row]}).encode(), DAY, "results_v2")[0]
    assert race.entries[0].racer_number is None
    assert race.weather[0].wind_speed_mps == 0
    assert race.result.entries[0].actual_st == Decimal("-0.02")
    assert race.result.entries[0].place_code == 7
    assert race.result.refund_entries == [1]
    assert [p.amount_yen for p in race.result.payouts] == [0, 120]


def test_leap_archive():
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        for n in range(366):
            day = date(2024, 1, 1) + timedelta(days=n)
            z.writestr(f"2024/{day:%Y%m%d}.json", '{"programs":{"stadiums":{}}}')
    assert len(list(year_members(buf.getvalue(), 2024))) == 366
    with pytest.raises(ValueError):
        list(year_members(buf.getvalue(), 2023))


def test_cli_continues_after_failure(monkeypatch, tmp_path):
    from boatrace_crawler import cli
    from boatrace_crawler.services.import_daily import Counts

    monkeypatch.setenv("DB_PASSWORD", "test")
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(backfill, "today_jst", lambda: date(2026, 12, 19))
    calls = []

    def collect(engine, root, day, source, fetcher, force):
        calls.append(day)
        if len(calls) == 1:
            raise ValueError("invalid")
        return 1, Counts()

    monkeypatch.setattr(cli, "collect_day", collect)
    result = CliRunner().invoke(
        app, ["backfill", "--start-date", "2026-12-16", "--end-date", "2026-12-17"]
    )
    assert result.exit_code == 1
    assert calls == [date(2026, 12, 16), DAY]
    assert "completed=1 skipped=0 failed=1" in result.output
