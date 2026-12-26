from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from boatrace_crawler.jobs.omura_preview import due, ready


def test_preview_deadline_and_asof():
    now = datetime(2026, 12, 26, 10)
    with Session(
        create_engine("sqlite://", connect_args={"detect_types": 1})
    ) as session:
        sql = session.connection().exec_driver_sql
        for columns in [
            "source_fetches(id,available_at_utc,fetched_at_utc)",
            "race_programs(race_id,fetch_id,closed_at_utc timestamp)",
            "race_weather(race_id,fetch_id,phase,wind_direction_number,wind_speed_mps,water_temperature_c,wave_height_cm)",
            "entry_previews(race_id,fetch_id,entry_number,exhibition_course,exhibition_time_sec,exhibition_st)",
        ]:
            sql("create table " + columns)
        sql(
            "insert into source_fetches values (1,?,?),(2,?,?),(3,NULL,?)",
            (now, now, now + timedelta(minutes=1), now, now),
        )
        sql(
            "insert into race_programs values (24,1,?),(24,2,?)",
            (now + timedelta(minutes=16), now + timedelta(minutes=6)),
        )
        assert due(session, 24, now)
        assert not due(session, 24, now + timedelta(minutes=1))
        assert not due(session, 24, now + timedelta(minutes=16))
        for i in range(1, 7):
            sql("insert into entry_previews values(24,1,?,?,6.9,0.0)", (i, i))
        sql(
            "insert into race_weather values (24,1,'result',8,0,14,1),(24,3,'preview',8,0,14,1)"
        )
        assert not ready(session, 24, now)
        sql("insert into race_weather values (24,1,'preview',8,0,14,1)")
        assert ready(session, 24, now)
        sql("insert into entry_previews values (24,2,1,2,6.8,0.1)")
        assert ready(session, 24, now)
        assert not ready(session, 24, now + timedelta(minutes=1))
        sql("update entry_previews set exhibition_st=NULL where entry_number=2")
        assert not ready(session, 24, now)


def test_tick_retries_partial_then_stops(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from boatrace_crawler.jobs import omura_preview as job
    from boatrace_crawler.jobs.runner import JobReport

    now = datetime(2026, 12, 26, 10)
    calls = []
    engine = create_engine("sqlite://")
    monkeypatch.setattr(job, "crawl_runtime", lambda: nullcontext((engine, None, None)))

    def targets(session, day, stadium, race):
        assert stadium == 24 and day == now.date()
        return [SimpleNamespace(id=1, race=7)]

    monkeypatch.setattr(job, "targets", targets)
    monkeypatch.setattr(job, "deadline", lambda *_: now + timedelta(minutes=10))
    monkeypatch.setattr(job, "now_utc", lambda: now)
    monkeypatch.setattr(job, "ready", lambda *_: len(calls) >= 2)

    def collect(report, engine, root, fetcher, day, stadium, race, page, *, resume):
        calls.append((stadium, race, page, resume))
        report.add(status="success", fetched=1)

    monkeypatch.setattr(job, "fetch_official", collect)
    reports = [JobReport("omura-preview", now.date(), now) for _ in range(3)]
    for report in reports:
        job.tick(report)
    assert calls == [(24, 7, "beforeinfo", False)] * 2
    assert reports[0].events[-1].detail == "incomplete_preview"
    assert reports[1].skipped == 0
    assert reports[2].events[0].detail == "no_targets"
