import gzip
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.jobs import collect, daily
from boatrace_crawler.jobs.query import general_grade, meeting_registered
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.services import official

DAY = date(2026, 12, 2)
pytestmark = pytest.mark.filterwarnings("ignore:The default date:DeprecationWarning")


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        for ddl in (
            "CREATE TABLE races (id INTEGER PRIMARY KEY, race_date DATE, stadium_number INT)",
            "CREATE TABLE race_programs (race_id INT, fetch_id INT, grade_number INT)",
            "CREATE TABLE source_fetches (id INTEGER PRIMARY KEY, fetched_at_utc TEXT, available_at_utc TEXT)",
            "CREATE TABLE meetings (id INTEGER PRIMARY KEY, stadium_number INT, start_date DATE, end_date DATE, grade_number INT)",
            """CREATE TABLE collection_attempts (id INTEGER PRIMARY KEY, source_kind TEXT, target TEXT,
            target_date DATE, source_url TEXT, status TEXT, started_at_utc TEXT, finished_at_utc TEXT,
            fetch_id INT, stadium_number INT, race_number INT, http_status INT,
            response_size_bytes INT, error_message TEXT)""",
        ):
            c.execute(text(ddl))
        c.execute(
            text("INSERT INTO source_fetches VALUES (1, '2026-12-01', '2026-12-01')")
        )
        for stadium, grade in ((1, 5), (12, 6), (24, 5)):
            c.execute(
                text("INSERT INTO races VALUES (:s, :d, :s)"), dict(s=stadium, d=DAY)
            )
            c.execute(
                text("INSERT INTO race_programs VALUES (:s, 1, :g)"),
                dict(s=stadium, g=grade),
            )
    yield engine
    engine.dispose()


def _meeting(engine, stadium: int, grade: int | None = None) -> None:
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO meetings VALUES (:s, :s, :d, :d, :g)"),
            dict(s=stadium, d=DAY, g=grade),
        )


@pytest.fixture
def calls(engine, monkeypatch, tmp_path):
    calls: list[tuple] = []

    @contextmanager
    def runtime():
        yield engine, tmp_path, None

    def page(report, engine, root, fetcher, day, stadium, race, kind, **kwargs):
        calls.append((stadium, kind))

    def schedules(report, engine, root, fetcher, day, stadiums):
        calls.append((tuple(stadiums), "meeting_schedule"))
        for stadium in stadiums:
            _meeting(engine, stadium)

    def stadium_pages(report, engine, root, fetcher, day, stadium, races, keys):
        calls.append((stadium, "stadium"))

    monkeypatch.setattr(daily, "today_jst", lambda: DAY)
    monkeypatch.setattr(daily, "crawl_runtime", runtime)
    monkeypatch.setattr(daily, "fetch_open_api", lambda *a, **k: None)
    monkeypatch.setattr(daily, "fetch_official", page)
    monkeypatch.setattr(daily, "fetch_meeting_schedules", schedules)
    monkeypatch.setattr(daily, "fetch_stadium_pages", stadium_pages)
    monkeypatch.setattr(daily, "_races", lambda *a: [1])
    return calls


def _report(job: str) -> JobReport:
    return JobReport(job, DAY, datetime.now(UTC))


def test_morning_program_shares_schedule_and_skips_general(calls):
    report = _report("morning-program")
    daily.morning_program(report)
    assert calls == [
        ((1, 12, 24), "meeting_schedule"),
        (1, "racelist"),
        (12, "information"),
        (12, "pointrank"),
        (12, "racelist"),
        (24, "racelist"),
    ]
    assert [e.stadium for e in report.events if e.status == "skipped"] == [1, 24]


def test_general_grade_requires_agreement(engine):
    with Session(engine) as s:
        assert general_grade(s, DAY, 1)
        assert not general_grade(s, DAY, 12)
        assert not general_grade(s, DAY, 2)
    _meeting(engine, 1, 4)
    with engine.begin() as c:
        c.execute(text("INSERT INTO source_fetches VALUES (2, '2026-12-02', NULL)"))
        c.execute(text("INSERT INTO race_programs VALUES (24, 2, 1)"))
    with Session(engine) as s:
        assert not general_grade(s, DAY, 1)
        # 未公開の取得は判定に使わない。
        assert general_grade(s, DAY, 24)


def test_morning_detail_registers_missing_meetings(engine, calls):
    _meeting(engine, 1)
    report = _report("morning-detail")
    daily.morning_detail(report)
    assert calls[0] == ((12, 24), "meeting_schedule")
    assert [s for s, kind in calls if kind == "rankingmotor"] == [1, 12, 24]
    assert report.failed == 0
    with Session(engine) as s:
        assert meeting_registered(s, DAY, 24)


def test_morning_detail_skips_schedule_when_registered(engine, calls):
    for stadium in (1, 12, 24):
        _meeting(engine, stadium)
    daily.morning_detail(_report("morning-detail"))
    assert all(kind != "meeting_schedule" for _, kind in calls)


def test_morning_detail_reports_unregistered_meeting(engine, calls, monkeypatch):
    monkeypatch.setattr(daily, "fetch_meeting_schedules", lambda *a: None)
    report = _report("morning-detail")
    daily.morning_detail(report)
    assert report.failed == 3
    assert [kind for _, kind in calls] == ["stadium"] * 3


def _schedule(stadiums: list[int]) -> bytes:
    rows = "".join(
        f"""<tr><th><a href="/data/stadium?jcd={s:02d}">場</a></th><td></td>
        <td colspan="2" class="is-gradeColorIppan"><a href="/race/raceindex?jcd={s:02d}&amp;hd=20261202">節{s}</a></td><td></td></tr>"""
        for s in stadiums
    )
    return f"""<table><thead><tr><th>場</th><th>30</th><th>1</th><th>2</th><th>3</th></tr></thead>
    <tbody>{rows}</tbody></table>""".encode()


@pytest.fixture
def schedule_store(engine, monkeypatch):
    saved: list[tuple[int, int]] = []

    @contextmanager
    def lock(engine, key, also=()):
        yield sessionmaker(engine)

    def register(sessions, raw):
        with sessions.begin() as s:
            return s.execute(
                text("INSERT INTO source_fetches(fetched_at_utc) VALUES ('2026-12-02')")
            ).lastrowid

    def publish(sessions, fid, save):
        with sessions.begin() as s:
            save(s)
            s.execute(
                text(
                    "UPDATE source_fetches SET available_at_utc='2026-12-02' WHERE id=:f"
                ),
                dict(f=fid),
            )
        return True

    monkeypatch.setattr(official, "job_lock", lock)
    monkeypatch.setattr(official, "register_fetch", register)
    monkeypatch.setattr(official, "publish_fetch", publish)
    monkeypatch.setattr(
        official,
        "save_official",
        lambda s, day, stadium, page, obs, fid: saved.append((stadium, fid)),
    )
    return saved


class Fetch:
    def __init__(self, body: bytes):
        self.body = body
        self.urls: list[str] = []

    def get(self, url: str) -> FetchedBody:
        self.urls.append(url)
        return FetchedBody(url, self.body, datetime.now(UTC))


def test_shared_meeting_schedule(engine, schedule_store, tmp_path: Path):
    fetch = Fetch(_schedule([1, 12]))
    report = _report("morning-program")
    collect.fetch_meeting_schedules(report, engine, tmp_path, fetch, DAY, [1, 12, 24])
    assert len(fetch.urls) == 1 and "monthlyschedule?ym=202612" in fetch.urls[0]
    assert [s for s, _ in schedule_store] == [1, 12]
    assert len({fid for _, fid in schedule_store}) == 1
    assert (report.fetched, report.registered, report.failed) == (1, 2, 1)
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT target, stadium_number, status FROM collection_attempts ORDER BY id"
            )
        ).all()
    assert [tuple(r) for r in rows] == [
        ("meeting_schedule:1:None", 1, "success"),
        ("meeting_schedule:12:None", 12, "success"),
        ("meeting_schedule:24:None", 24, "failed"),
    ]
    again = official.collect_meeting_schedules(engine, tmp_path, fetch, DAY, [1, 12])
    assert len(fetch.urls) == 1 and again.fetched is None
    assert set(again.fetches) == {1, 12}


def test_shared_meeting_schedule_all_failed(engine, schedule_store, tmp_path: Path):
    fetch = Fetch(_schedule([2]))
    result = official.collect_meeting_schedules(engine, tmp_path, fetch, DAY, [1, 12])
    assert set(result.errors) == {1, 12} and schedule_store == []
    with engine.connect() as c:
        assert (
            c.scalar(
                text("SELECT available_at_utc FROM source_fetches WHERE id=:f"),
                dict(f=result.fetched),
            )
            is None
        )


def test_empty_general_meeting_page_is_no_event(engine, schedule_store, tmp_path: Path):
    path = Path(__file__).parent / "fixtures/stadium01-kiryu-pointrank-ippan.html.gz"
    fetch = Fetch(gzip.decompress(path.read_bytes()))
    official.collect_official_page(
        engine, tmp_path, fetch, date(2026, 12, 27), 1, None, "pointrank"
    )
    with engine.connect() as c:
        assert c.scalar(text("SELECT status FROM collection_attempts")) == "no_event"
