import hashlib
import json
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.clients.open_api import source_url
from boatrace_crawler.parsers.archive import year_members
from boatrace_crawler.parsers.open_api.legacy import parse_legacy
from boatrace_crawler.services import backfill, import_daily
from boatrace_crawler.storage.raw_storage import RawSnapshot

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


class _Begin:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _Sessions:
    def begin(self):
        return _Begin()


class _Engine:
    url = type("url", (), {"database": "boatrace_phase34_test"})()


def _year_zip(year: int) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        day = date(year, 1, 1)
        while day.year == year:
            archive.writestr(
                f"{year}/{day:%Y%m%d}.json", '{"programs":{"stadiums":{}}}'
            )
            day += timedelta(days=1)
    return buf.getvalue()


def _snapshot(source: str, day: date, body: bytes) -> RawSnapshot:
    suffix = "zip" if source == "archive_zip" else "json"
    return RawSnapshot(
        source,
        source_url(source, day),
        datetime(2026, 1, 1, tzinfo=UTC),
        f"{source}/{day.isoformat()}/fixture.{suffix}.gz",
        hashlib.sha256(body).digest(),
    )


def _stub_publish(monkeypatch, body: bytes) -> None:
    monkeypatch.setattr(import_daily, "read_raw", lambda *_: body)
    monkeypatch.setattr(import_daily, "save_daily", lambda *_: None)
    monkeypatch.setattr(import_daily, "start", lambda *_, **__: 1)
    monkeypatch.setattr(import_daily, "finish", lambda *_, **__: None)
    monkeypatch.setattr(
        import_daily,
        "publish_fetch",
        lambda sessions, fid, save: save(None) or True,
    )


def test_year_import_prints_progress_for_each_saved_day(monkeypatch, capsys, tmp_path):
    year = 2025
    start = date(year, 1, 1)
    body = _year_zip(year)
    raw = _snapshot("archive_zip", start, body)
    _stub_publish(monkeypatch, body)

    @contextmanager
    def lock(engine, key):
        yield _Sessions()

    monkeypatch.setattr(import_daily, "job_lock", lock)
    monkeypatch.setattr(import_daily, "_queue", lambda *_, **__: [(7, raw, False)])
    assert import_daily.import_day(_Engine(), tmp_path, start, "archive_zip") == [7]
    lines = capsys.readouterr().out.splitlines()
    saved = [line for line in lines if " saved races=" in line]
    days = (date(year + 1, 1, 1) - start).days
    assert lines[0] == f"{start} archive_zip importing {days} days"
    assert len(saved) == days
    assert saved[0] == f"{start} archive_zip {start} saved races=0 1/{days}"
    assert saved[-1] == (
        f"{start} archive_zip {date(year, 12, 31)} saved races=0 {days}/{days}"
    )


def test_year_import_failure_still_raises(monkeypatch, capsys, tmp_path):
    start = date(2025, 1, 1)
    body = _year_zip(2025)
    raw = _snapshot("archive_zip", start, body)
    _stub_publish(monkeypatch, body)
    original = import_daily.year_members

    def members(payload, year):
        for index, item in enumerate(original(payload, year)):
            if index == 1:
                raise ValueError("corrupt")
            yield item

    monkeypatch.setattr(import_daily, "year_members", members)
    with pytest.raises(ValueError, match="corrupt"):
        import_daily._publish(_Sessions(), tmp_path, start, raw, 7)
    saved = [line for line in capsys.readouterr().out.splitlines() if " saved " in line]
    assert saved == [f"{start} archive_zip {start} saved races=0 1/365"]


def test_daily_import_keeps_quiet(monkeypatch, capsys, tmp_path):
    day = date(2025, 6, 1)
    body = b'{"programs":{"stadiums":{}}}'
    raw = _snapshot("open_api", day, body)
    _stub_publish(monkeypatch, body)
    import_daily._publish(_Sessions(), tmp_path, day, raw, 3)
    assert capsys.readouterr().out == ""


def test_year_collect_prints_download_progress(monkeypatch, capsys, tmp_path):
    start = date(2025, 1, 1)
    body = b"year-zip"

    @contextmanager
    def lock(engine, key):
        yield _Sessions()

    class Fetcher:
        def get(self, url, progress=None):
            assert progress is not None
            progress(0, len(body))
            progress(len(body), len(body))
            return FetchedBody(url, body, datetime(2026, 1, 1, tzinfo=UTC))

    monkeypatch.setattr(import_daily, "job_lock", lock)
    monkeypatch.setattr(import_daily, "start", lambda *_, **__: 1)
    monkeypatch.setattr(import_daily, "finish", lambda *_, **__: None)
    monkeypatch.setattr(import_daily, "_queue", lambda *_, **__: [])
    monkeypatch.setattr(
        import_daily,
        "save_raw",
        lambda *_, **__: _snapshot("archive_zip", start, body),
    )
    monkeypatch.setattr(import_daily, "write_metadata", lambda *_, **__: None)
    monkeypatch.setattr(import_daily, "register_fetch", lambda *_, **__: 9)
    monkeypatch.setattr(
        import_daily, "_publish", lambda *_, **__: import_daily.Counts()
    )
    fid, counts = import_daily.collect_day(
        _Engine(), tmp_path, start, "archive_zip", Fetcher()
    )
    assert fid == 9 and counts.races == 0
    lines = capsys.readouterr().out.splitlines()
    url = source_url("archive_zip", start)
    assert lines[0] == f"{start} archive_zip downloading {url}"
    assert f"{start} archive_zip download {len(body)}/{len(body)} bytes" in lines
    assert lines[-1] == f"{start} archive_zip downloaded {len(body)} bytes"
