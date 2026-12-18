import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from random import SystemRandom

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.clients.open_api import daily_url
from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.database import make_engine, make_sessions
from boatrace_crawler.repositories.daily import pre_race_observations, seed_stadiums
from boatrace_crawler.services import import_daily
from boatrace_crawler.services.import_daily import import_day
from boatrace_crawler.services.publication import register_fetch
from boatrace_crawler.storage.raw_storage import save_raw, write_metadata

pytestmark = pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase34_test",
    reason="専用の boatrace_phase34_test が必要",
)


@pytest.fixture
def db():
    settings = DatabaseSettings()
    assert settings.db_name == "boatrace_phase34_test"
    engine = make_engine(settings)
    with engine.begin() as c:
        assert c.scalar(text("SELECT DATABASE()")) == "boatrace_phase34_test"
        day = date(2100, 1, 1) + timedelta(days=SystemRandom().randrange(30000))
        days = [day, day - timedelta(days=1)]
        number = SystemRandom().randrange(40000, 65000)
        assert not c.scalar(
            text("SELECT COUNT(*) FROM racers WHERE racer_number=:n"), {"n": number}
        )
        for d in days:
            assert not c.scalar(
                text("SELECT COUNT(*) FROM races WHERE race_date=:d"), {"d": d}
            )
            assert not c.scalar(
                text("SELECT COUNT(*) FROM source_fetches WHERE raw_path LIKE :path"),
                {"path": f"open_api/{d}/%"},
            )
    with make_sessions(engine).begin() as session:
        seed_stadiums(session)
    try:
        yield engine, day, number
    finally:
        with engine.begin() as c:
            for d in days:
                for table in [
                    "payouts",
                    "entry_results",
                    "race_results",
                    "race_weather",
                    "entry_previews",
                    "entry_programs",
                    "race_programs",
                    "race_entries",
                ]:
                    c.execute(
                        text(
                            f"DELETE t FROM {table} t JOIN races r ON r.id=t.race_id WHERE r.race_date=:d"
                        ),
                        {"d": d},
                    )
                c.execute(text("DELETE FROM races WHERE race_date=:d"), {"d": d})
                c.execute(
                    text("DELETE FROM source_fetches WHERE raw_path LIKE :path"),
                    {"path": f"open_api/{d}/%"},
                )
            c.execute(text("DELETE FROM racers WHERE racer_number=:n"), {"n": number})
        engine.dispose()


def capture(root, day, minute, row, metadata=True):
    payload = {"programs": {"stadiums": {"24": {"races": {"3": row}}}}}
    raw = save_raw(
        root,
        "open_api",
        day,
        FetchedBody(
            daily_url(day),
            json.dumps(payload).encode(),
            datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=minute),
        ),
    )
    if metadata:
        write_metadata(root, raw)
    return raw


def test_versions_and_prediction(db, tmp_path):
    engine, day, n = db
    row = {"racers": {"1": {"number": n, "name": "現名"}, "2": {}}}
    capture(tmp_path, day, 1, row)
    row["preview"] = {
        "wind_speed": 0,
        "racers": {"1": {"course_number": 2, "parts": [], "start_timing": -0.02}},
    }
    capture(tmp_path, day, 2, row)
    row["result"] = {
        "wind_speed": 3,
        "racers": {
            "1": {"course_number": 3, "place_number": 1},
            "2": {"place_number": 2},
        },
        "refunds": [],
        "payouts": {
            "win": [
                {"combination": "1", "amount": 100},
                {"combination": "2", "amount": 130},
            ]
        },
    }
    capture(tmp_path, day, 3, row)
    row["result"]["payouts"]["win"][0]["amount"] = 110
    capture(tmp_path, day, 4, row)
    capture(tmp_path, day, 5, row)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: import_day(engine, tmp_path, day), range(2)))
    assert sorted(map(len, results)) == [0, 5]
    ids = results[0] or results[1]
    with Session(engine) as s:
        rid = s.scalar(text("SELECT id FROM races WHERE race_date=:d"), {"d": day})
        times = [
            s.scalar(
                text("SELECT available_at_utc FROM source_fetches WHERE id=:i"),
                {"i": fid},
            ).replace(tzinfo=UTC)
            for fid in ids
        ]
        for table, count in {
            "race_entries": 2,
            "race_programs": 1,
            "entry_programs": 2,
            "entry_previews": 1,
            "race_weather": 2,
            "race_results": 2,
            "entry_results": 4,
            "payouts": 4,
        }.items():
            assert (
                s.scalar(
                    text(f"SELECT COUNT(*) FROM {table} WHERE race_id=:r"), {"r": rid}
                )
                == count
            ), table
        assert s.execute(
            text(
                "SELECT fetch_id,amount_yen FROM payouts WHERE race_id=:r AND item_index=0 ORDER BY fetch_id"
            ),
            {"r": rid},
        ).all() == [(ids[2], 100), (ids[3], 110)]
        assert not any(
            pre_race_observations(s, rid, times[0] - timedelta(microseconds=1)).values()
        )
        assert not pre_race_observations(s, rid, times[0])["entry_previews"]
        for cutoff in times[1:]:
            view = pre_race_observations(s, rid, cutoff)
            assert set(view) == {
                "race_programs",
                "entry_programs",
                "entry_previews",
                "race_weather",
            }
            assert view["entry_previews"][0]["exhibition_st"] == Decimal("-0.02")
            assert view["entry_previews"][0]["parts"] == []
            assert [w["wind_speed_mps"] for w in view["race_weather"]] == [0]
    assert import_day(engine, tmp_path, day) == []
    row["racers"]["1"]["name"] = "旧名"
    earlier = day - timedelta(days=1)
    capture(tmp_path, earlier, 6, row)
    import_day(engine, tmp_path, earlier)
    with Session(engine) as s:
        assert (
            s.scalar(text("SELECT name FROM racers WHERE racer_number=:n"), {"n": n})
            == "現名"
        )
        assert s.scalar(
            text("SELECT available_at_utc FROM source_fetches WHERE id=:i"),
            {"i": ids[0]},
        ) == times[0].replace(tzinfo=None)
    capture(tmp_path, day, 0, row)
    with pytest.raises(ValueError, match="遅延投入"):
        import_day(engine, tmp_path, day)


def test_rollback_and_resume(db, tmp_path, monkeypatch):
    engine, day, n = db
    row = {"racers": {"1": {"number": n}}}
    later = capture(tmp_path, day, 2, row, metadata=False)
    later_id = register_fetch(make_sessions(engine), later)
    first = capture(tmp_path, day, 1, row)
    original = import_daily.save_daily

    def fail(*args):
        original(*args)
        raise RuntimeError("test")

    with monkeypatch.context() as m:
        m.setattr(import_daily, "save_daily", fail)
        with pytest.raises(ValueError, match="RuntimeError"):
            import_day(engine, tmp_path, day)
    with Session(engine) as s:
        assert (
            s.scalar(text("SELECT COUNT(*) FROM races WHERE race_date=:d"), {"d": day})
            == 0
        )
        assert s.scalars(
            text(
                "SELECT available_at_utc FROM source_fetches WHERE raw_path LIKE :path"
            ),
            {"path": f"open_api/{day}/%"},
        ).all() == [None, None]
    assert (tmp_path / first.raw_path).exists()
    ids = import_day(engine, tmp_path, day)
    assert ids[0] > later_id and ids[1] == later_id


def test_invalid_input_blocks_successor(db, tmp_path):
    engine, day, n = db
    capture(tmp_path, day, 1, {"racers": {"7": {}}})
    capture(tmp_path, day, 2, {"racers": {"1": {"number": n}}})
    with pytest.raises(ValueError, match="racers"):
        import_day(engine, tmp_path, day)
    with Session(engine) as s:
        assert s.scalars(
            text(
                "SELECT available_at_utc FROM source_fetches WHERE raw_path LIKE :path"
            ),
            {"path": f"open_api/{day}/%"},
        ).all() == [None, None]
