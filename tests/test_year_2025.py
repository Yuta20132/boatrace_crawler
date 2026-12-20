import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.base import FetchedBody, HttpFetcher
from boatrace_crawler.clients.official import odds_url, official_url
from boatrace_crawler.clients.open_api import daily_url, source_url
from boatrace_crawler.parsers.open_api import parse_daily
from boatrace_crawler.services import backfill
from boatrace_crawler.services.collect_raw import collect_raw
from boatrace_crawler.services.import_daily import Counts, check_day
from boatrace_crawler.storage.raw_storage import read_raw

DAY = date(2025, 6, 1)


def daily_body(day: date = DAY) -> bytes:
    return json.dumps(
        {
            "programs": {
                "stadiums": {
                    "24": {
                        "stadium_number": 24,
                        "date": day.isoformat(),
                        "races": {
                            "3": {
                                "date": day.isoformat(),
                                "stadium_number": 24,
                                "race_number": 3,
                                "closed_at": f"{day} 08:55:00",
                                "racers": {
                                    "1": {
                                        "entry_number": 1,
                                        "number": 5001,
                                        "motor_number": 23,
                                    }
                                },
                                "preview": {
                                    "racers": {
                                        "1": {
                                            "course_number": 2,
                                            "start_timing": -0.02,
                                            "parts": [],
                                        }
                                    }
                                },
                                "result": {
                                    "racers": {
                                        "1": {
                                            "course_number": 3,
                                            "start_timing": -0.01,
                                            "place_number": 1,
                                        }
                                    },
                                    "payouts": {
                                        "win": [{"combination": "1", "amount": 150}]
                                    },
                                },
                            }
                        },
                    }
                }
            }
        }
    ).encode()


def test_2025_urls_use_existing_patterns():
    assert daily_url(DAY) == (
        "https://boatraceopenapi.github.io/api/v1/2025/20250601.json"
    )
    assert source_url("open_api", DAY) == daily_url(DAY)
    assert source_url("archive", DAY) == (
        "https://boatraceopenapi.github.io/api-archive/v1/2025/20250601.json"
    )
    assert source_url("archive_zip", date(2025, 1, 1)) == (
        "https://github.com/boatraceopenapi/api-archive/releases/download/"
        "v1-2025/v1-2025.zip"
    )
    assert odds_url(DAY, 24, 3) == (
        "https://boatrace.jp/owpc/pc/race/odds3t?hd=20250601&jcd=24&rno=3"
    )
    assert official_url(DAY, 24, 3, "racelist") == (
        "https://www.boatrace.jp/owpc/pc/race/racelist?hd=20250601&jcd=24&rno=3"
    )


def test_2025_plan(monkeypatch):
    monkeypatch.setattr(backfill, "today_jst", lambda: date(2026, 12, 21))
    assert list(backfill.plan(DAY, DAY)) == [(DAY, "open_api")]
    assert list(backfill.plan(DAY, DAY, "archive")) == [(DAY, "archive")]
    assert list(backfill.plan(date(2025, 1, 1), date(2025, 12, 31))) == [
        (date(2025, 1, 1), "archive_zip")
    ]


def test_2025_parse_daily_fixture():
    (race,) = parse_daily(daily_body(), DAY)
    assert race.race_date == DAY
    assert race.stadium_number == 24 and race.race_number == 3
    assert race.entries[0].racer_number == 5001
    assert race.previews[0].exhibition_course == 2
    assert race.result is not None
    assert race.result.entries[0].actual_course == 3
    with pytest.raises(ValueError, match="date"):
        parse_daily(daily_body(date(2025, 6, 2)), DAY)


def test_2025_raw_collection_without_network(tmp_path):
    body = daily_body()
    urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(200, content=body)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        snapshot = collect_raw(HttpFetcher(client, min_interval=0), tmp_path, DAY)

    assert urls == [daily_url(DAY)]
    assert snapshot.raw_path.startswith("open_api/2025-06-01/")
    assert snapshot.fetched_at_utc.tzinfo is UTC
    assert read_raw(tmp_path, snapshot) == body


def test_2025_inspect_api_fixture(tmp_path, monkeypatch):
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))
    urls = []

    def get(self, url):
        urls.append(url)
        return FetchedBody(url, daily_body(), datetime(2026, 12, 21, tzinfo=UTC))

    monkeypatch.setattr(HttpFetcher, "get", get)
    result = CliRunner().invoke(app, ["inspect-api", "--date", str(DAY)])
    assert result.exit_code == 0, result.output
    assert urls == [daily_url(DAY)]
    assert f"{DAY} races=1" in result.output


def test_check_day_keeps_boatrace_window_and_allows_other_schema():
    with pytest.raises(ValueError, match="対象期間外"):
        check_day(SimpleNamespace(url=SimpleNamespace(database="boatrace")), DAY)
    check_day(SimpleNamespace(url=SimpleNamespace(database="boatrace_history")), DAY)
    check_day(
        SimpleNamespace(url=SimpleNamespace(database="boatrace")), date(2026, 11, 1)
    )


def test_2025_cli_rejects_development_schema(monkeypatch):
    monkeypatch.setenv("DB_NAME", "boatrace")
    monkeypatch.setenv("DB_PASSWORD", "test")
    monkeypatch.setattr(backfill, "today_jst", lambda: date(2026, 12, 21))
    runner = CliRunner()
    calls = [
        runner.invoke(
            app, ["backfill", "--start-date", str(DAY), "--end-date", str(DAY)]
        ),
        runner.invoke(app, ["open-api", "--date", str(DAY)]),
        runner.invoke(app, ["import-raw", "--date", str(DAY)]),
        runner.invoke(app, ["fetch-raw", "--date", str(DAY)]),
    ]
    for call in calls:
        assert call.exit_code != 0
        assert "対象期間外" in call.output


def test_2025_cli_backfill_uses_other_schema(monkeypatch, tmp_path):
    from boatrace_crawler import cli

    monkeypatch.setenv("DB_NAME", "boatrace_history")
    monkeypatch.setenv("DB_PASSWORD", "test")
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(backfill, "today_jst", lambda: date(2026, 12, 21))
    calls = []

    def collect(engine, root, day, source, fetcher, force):
        calls.append((engine.url.database, day, source, force))
        return 1, Counts(races=1, entries=6)

    monkeypatch.setattr(cli, "collect_day", collect)
    result = CliRunner().invoke(
        app, ["backfill", "--start-date", str(DAY), "--end-date", str(DAY)]
    )
    assert result.exit_code == 0, result.output
    assert calls == [("boatrace_history", DAY, "open_api", False)]
    assert "completed=1 skipped=0 failed=0" in result.output
