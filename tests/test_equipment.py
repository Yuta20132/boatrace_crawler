import os
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.database import make_engine
from boatrace_crawler.parsers.equipment import parse_notice, parse_roster
from boatrace_crawler.parsers.open_api.models import EntryProgram, Race, RaceProgram
from boatrace_crawler.repositories.daily import pre_race_observations, save_daily
from boatrace_crawler.repositories.equipment import generations, save_generation

START = date(2026, 5, 24)
NOTICE = """<title>ボートレース大村</title><div class="midashi">2026/05/24の展望</div>
<div class="nextrace_tenbou">今節から新エンジン、新ボートが使用される。</div>"""
ROW = """<tr><td rowspan="2">17</td><td>2026/06/01〜2026/11/30</td></tr>
<tr><td></td><td></td><td></td></tr>"""
ROSTER = (
    """<title>ボートレース大村 > モーター成績表</title>
<p id="datacomment">令和8年5月24日からの通算成績です。</p>
<table><tr><th>No.</th><th>算出期間</th></tr><tr><th>4着</th></tr>"""
    + ROW
    + "</table>"
)


def test_equipment_sources():
    parse_notice(NOTICE.encode(), START)
    assert parse_roster(ROSTER.encode(), START, "motor") == [17]
    assert parse_roster(
        ROSTER.replace("モーター", "ボート").encode(), START, "boat"
    ) == [17]
    with pytest.raises(ValueError):
        parse_notice(NOTICE.replace("今節", "次節").encode(), START)
    with pytest.raises(ValueError):
        parse_notice(NOTICE.encode(), date(2026, 6, 1))
    for bad in [
        ROSTER.replace(ROW, ROW * 2),
        ROSTER.replace(ROW, ""),
        ROSTER.replace("5月", "6月"),
        ROSTER.replace("06/01", "04/01"),
        ROSTER.replace("大村", "津"),
    ]:
        with pytest.raises(ValueError):
            parse_roster(bad.encode(), START, "motor")


def test_equipment_accepts_dates_on_boatrace_schema(monkeypatch, tmp_path):
    from boatrace_crawler import cli

    monkeypatch.setenv("DB_NAME", "boatrace")
    monkeypatch.setenv("DB_PASSWORD", "fixture")
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))
    calls = []

    def collect(engine, root, fetcher, start, metadata=None, *, stadium=24, kind=None):
        calls.append((engine.url.database, start, stadium, kind))
        return {"notice": 1, "motor": 1, "boat": 1}

    monkeypatch.setattr(cli, "collect_equipment_sources", collect)
    result = CliRunner().invoke(app, ["collect-equipment", "--start-date", str(START)])
    assert result.exit_code == 0, result.output
    assert calls == [("boatrace", START, 24, None)]


@pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase7_test",
    reason="大村専用MySQL",
)
def test_equipment_history():
    engine = make_engine(DatabaseSettings())
    # 世代境界と既存番組はテスト終了時にロールバックする。
    with Session(engine) as session:
        assert session.scalar(text("SELECT DATABASE()")) == "boatrace_phase7_test"

        def fetch(kind: str, day: date) -> int:
            return session.execute(
                text("""INSERT INTO source_fetches
            (source_kind,source_url,raw_path,fetched_at_utc,available_at_utc,body_sha256)
            VALUES(:kind,'fixture',:path,:day,:day,UNHEX(SHA2('fixture',256)))"""),
                dict(kind=kind, path=str(uuid4()), day=day),
            ).lastrowid

        day = date(2031, 1, 2)
        earlier = day - timedelta(days=1)
        later = day + timedelta(days=1)
        first = fetch("omura_motor", earlier)
        second = fetch("omura_motor", later)
        notice = fetch("omura_notice", later)
        save_generation(
            session, earlier, "motor", [17, 18], first, fetch("omura_notice", earlier)
        )
        save_generation(session, day, "motor", [17], second, notice)
        save_generation(session, day, "motor", [17], second, notice)
        save_generation(session, day, "boat", [19], fetch("omura_boat", later), notice)
        save_generation(
            session,
            earlier,
            "boat",
            [19],
            fetch("omura_boat", earlier),
            fetch("omura_notice", earlier),
        )
        # 同じ機番でも浜名湖の交換で大村の使用期間を変更しない。
        hama_motor = fetch("hamanako_motor", earlier)
        hama_boat = fetch("hamanako_boat", day)
        save_generation(
            session, earlier, "motor", [17], hama_motor, hama_motor, stadium=6
        )
        save_generation(session, day, "boat", [19], hama_boat, hama_boat, stadium=6)
        hama = generations(session, day, stadium=6)
        assert hama["motor", 17][1] == hama_motor
        assert hama["boat", 19][1] == hama_boat
        assert (
            generations(session, earlier, stadium=6).get(("boat", 19))
            != hama["boat", 19]
        )
        old = generations(session, earlier)
        new = generations(session, day)
        assert old["motor", 17][1] == first
        assert new["motor", 17][1] == second
        assert old["boat", 19] != new["boat", 19]
        assert ("motor", 18) not in new
        race = Race(
            race_date=day,
            stadium_number=24,
            race_number=2,
            program=RaceProgram(),
            entries=[EntryProgram(entry_number=1, motor_number=17, boat_number=19)],
            previews=[],
            weather=[],
            result=None,
        )
        program = fetch("open_api", day)
        save_daily(session, day, [race], program)
        rid, motor, boat = session.execute(
            text(
                "SELECT race_id,motor_id,boat_id FROM entry_programs WHERE fetch_id=:f"
            ),
            dict(f=program),
        ).one()
        assert (motor, boat) == (new["motor", 17][0], new["boat", 19][0])
        for at, expected in [(day, old), (later, new)]:
            row = pre_race_observations(
                session, rid, datetime.combine(at, datetime.min.time(), UTC)
            )["entry_programs"][0]
            assert row["motor_id"] == expected["motor", 17][0]
            assert row["field_fetch_ids"]["motor_id"] == expected["motor", 17][1]
            assert row["boat_id"] == expected["boat", 19][0]
    engine.dispose()
