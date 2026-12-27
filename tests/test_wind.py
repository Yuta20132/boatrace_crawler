import json
from datetime import date

from bs4 import BeautifulSoup
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.official import weather
from boatrace_crawler.parsers.open_api import parse_daily
from boatrace_crawler.parsers.wind import VERSION, classify_wind
from boatrace_crawler.repositories.wind import backfill_wind_day

DAY = date(2026, 12, 17)


def test_all_stadiums_and_official_images():
    for n, expected in enumerate(
        ["横風"] * 2
        + ["追い風"] * 5
        + ["横風"] * 3
        + ["向かい風"] * 5
        + ["横風", "無風"],
        1,
    ):
        row = {
            "racers": {"1": {}},
            "preview": {"wind_direction_number": n},
            "result": {"wind_direction_number": n},
        }
        stadiums = {str(s): {"races": {"1": row}} for s in range(1, 25)}
        races = parse_daily(
            json.dumps({"programs": {"stadiums": stadiums}}).encode(), DAY
        )
        assert len(races) == 24
        for race in races:
            assert [
                (w.phase, w.relative_wind_direction, w.wind_mapping_version)
                for w in race.weather
            ] == [("preview", expected, VERSION), ("result", expected, VERSION)]
        soup = BeautifulSoup(
            f'<div class="weather1_bodyUnit is-windDirection"><p class="is-wind{n}"></p></div>',
            "lxml",
        )
        for phase in ("preview", "result"):
            (obs,) = weather(soup, phase)
            assert obs.wind_direction_label == f"is-wind{n}"
            assert obs.wind_direction_number == n
            assert obs.relative_wind_direction == expected


def test_wind_unknown_and_legacy():
    for n in (None, 0, 18, 99):
        assert classify_wind("open_api", n, None) is None
    assert classify_wind("open_api", 7, "北") is None
    assert classify_wind("results_v2", 7, "南東") is None
    assert classify_wind("archive_zip", None, "南東") == "追い風"
    assert classify_wind("beforeinfo", None, "is-wind99") is None


def test_backfill_existing_weather():
    with Session(create_engine("sqlite://")) as session:
        for sql in [
            "CREATE TABLE races(id, race_date)",
            "CREATE TABLE source_fetches(id, source_kind, available_at_utc)",
            "CREATE TABLE race_weather(race_id, fetch_id, phase, wind_direction_number, wind_direction_label, relative_wind_direction, wind_mapping_version)",
            "INSERT INTO races VALUES(1,'2026-12-17'),(2,'2026-12-18')",
            "INSERT INTO source_fetches VALUES(1,'open_api',1),(2,'beforeinfo',2),(3,'open_api',NULL)",
            """INSERT INTO race_weather VALUES
            (1,1,'preview',7,'南東',NULL,NULL),
            (1,1,'result',11,'南西',NULL,NULL),
            (1,2,'preview',NULL,'is-wind1','右横風','legacy-0293661-05'),
            (1,3,'preview',7,NULL,NULL,NULL),
            (2,1,'preview',7,NULL,NULL,NULL),
            (1,2,'result',NULL,'is-wind3','独自','other')""",
        ]:
            session.execute(text(sql))
        assert backfill_wind_day(session, DAY) == 3
        assert backfill_wind_day(session, DAY) == 0
        assert session.execute(
            text(
                "SELECT relative_wind_direction, wind_mapping_version FROM race_weather ORDER BY rowid"
            )
        ).all() == [
            ("追い風", VERSION),
            ("向かい風", VERSION),
            ("横風", VERSION),
            (None, None),
            (None, None),
            ("独自", "other"),
        ]
