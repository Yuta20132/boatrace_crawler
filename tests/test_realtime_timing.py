from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_daily_import import db as db
from test_odds import html, mysql, program

from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.jobs import realtime
from boatrace_crawler.jobs.collect import fetch_odds
from boatrace_crawler.jobs.query import load_races
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.jobs.select import RaceClock, plan_realtime, result_due
from boatrace_crawler.repositories.attempts import finish, start
from boatrace_crawler.repositories.odds import Target
from boatrace_crawler.services import collect_odds

DAY = date(2026, 9, 10)
CLOSE = datetime(2026, 9, 10, 6, 0, tzinfo=UTC)
TARGET = Target(1, DAY, 24, 3)
ON_SALE = "オッズ更新時間 14:59"


class Harness:
    def __init__(self, monkeypatch, root):
        self.root = root
        self.now = CLOSE
        self.latency = timedelta(seconds=9)
        self.label = ON_SALE
        self.closes = [CLOSE.replace(tzinfo=None)]
        self.calls = 0
        self.attempts = []
        self.saved = []
        self.published = []
        harness = self

        class Clock:
            @staticmethod
            def now(tz):
                return harness.now

        session = SimpleNamespace(execute=lambda *a, **k: None)

        class Sessions:
            @contextmanager
            def begin(self):
                yield session

        @contextmanager
        def lock(engine, key):
            yield Sessions()

        def deadline(session, rid, at):
            return self.closes.pop(0) if len(self.closes) > 1 else self.closes[0]

        def publish(sessions, fid, save):
            save(session)
            self.published.append(fid)
            return True

        patches = dict(
            datetime=Clock,
            job_lock=lock,
            deadline=deadline,
            existing=lambda *a: None,
            no_event_fetch=lambda *a: None,
            start=lambda *a: 7,
            finish=lambda s, a, status, **k: self.attempts.append((status, k)),
            register_fetch=lambda sessions, raw: 11,
            publish_fetch=publish,
            save_odds=lambda *a: self.saved.append(a),
        )
        for name, value in patches.items():
            monkeypatch.setattr(collect_odds, name, value)
        self.engine = SimpleNamespace(url=SimpleNamespace(database="test"))

    def get(self, url):
        self.calls += 1
        return FetchedBody(
            url, html("odds3t", DAY, self.label), self.now + self.latency
        )

    def run(self, mode, realtime=True):
        return collect_odds.collect_page(
            self.engine, self.root, self, TARGET, "odds3t", mode, realtime=realtime
        )


@pytest.fixture
def harness(monkeypatch, tmp_path):
    return Harness(monkeypatch, tmp_path)


def test_closing_page_still_on_sale_is_deferred(harness):
    harness.now = CLOSE + timedelta(minutes=1)
    with pytest.raises(collect_odds.OddsDeferred) as caught:
        harness.run("closing")
    assert caught.value.reason == "not_closed_yet"
    assert harness.saved == []
    assert harness.published == [11]
    status, detail = harness.attempts[0]
    assert status == "skipped" and detail["error"]

    harness.label = "締切時オッズ"
    harness.now = CLOSE + timedelta(minutes=2)
    assert harness.run("closing") == (11, 120)
    assert harness.attempts[-1][0] == "success"


def test_closing_page_never_closing_fails_after_grace(harness):
    harness.now = CLOSE + collect_odds.CLOSING_GRACE
    with pytest.raises(ValueError, match="発売状態"):
        harness.run("closing")
    assert harness.attempts[0][0] == "failed"
    assert harness.published == []


@pytest.mark.parametrize(
    "offset,label,realtime_mode",
    [
        (timedelta(minutes=1), "", True),
        (timedelta(minutes=-2), ON_SALE, True),
        (timedelta(minutes=1), ON_SALE, False),
    ],
)
def test_other_closing_mismatches_still_fail(harness, offset, label, realtime_mode):
    harness.now = CLOSE + offset
    harness.label = label
    with pytest.raises(ValueError, match="発売状態"):
        harness.run("closing", realtime_mode)
    assert harness.saved == []


def test_scheduled_fetch_too_close_to_deadline_is_not_started(harness):
    harness.now = CLOSE - timedelta(seconds=10)
    assert harness.run("scheduled") == (None, 0)
    assert harness.calls == 0 and harness.attempts == []
    harness.now = CLOSE - collect_odds.FETCH_BUDGET
    assert harness.run("scheduled") == (11, 120)


@pytest.mark.parametrize("label", [ON_SALE, "締切時オッズ"])
def test_scheduled_response_after_close_is_missed(harness, label):
    harness.now = CLOSE - timedelta(seconds=12)
    harness.latency = timedelta(seconds=12)
    harness.label = label
    with pytest.raises(collect_odds.OddsDeferred) as caught:
        harness.run("scheduled")
    assert caught.value.reason == "missed_slot"
    assert harness.saved == []
    assert harness.attempts[0][0] == "skipped"


def test_deadline_moved_earlier_during_fetch_is_missed(harness):
    close = CLOSE.replace(tzinfo=None)
    harness.closes = [close, close - timedelta(minutes=5)]
    harness.now = CLOSE - timedelta(minutes=5)
    with pytest.raises(collect_odds.OddsDeferred):
        harness.run("scheduled")
    assert harness.saved == []


def test_scheduled_closing_page_before_close_still_fails(harness):
    harness.now = CLOSE - timedelta(minutes=5)
    harness.label = "締切時オッズ"
    with pytest.raises(ValueError, match="発売状態"):
        harness.run("scheduled")
    assert harness.saved == []


def test_deferred_odds_do_not_fail_the_job(harness):
    report = JobReport("realtime", DAY, CLOSE)
    harness.now = CLOSE + timedelta(minutes=1)
    outcome = fetch_odds(
        report,
        harness.engine,
        harness.root,
        harness,
        TARGET,
        "odds3t",
        "closing",
        realtime=True,
    )
    assert outcome == "not_closed_yet"
    assert report.failed == 0
    assert report.events[0].status == "skipped"
    assert "not_closed_yet fetch_id=11" in report.events[0].detail


def test_plan_prioritizes_scheduled_odds():
    close = CLOSE.replace(tzinfo=None)
    done = RaceClock(1, DAY, 1, 1, close - timedelta(minutes=20))
    first = RaceClock(2, DAY, 2, 1, close + timedelta(minutes=5), has_exhibition=True)
    second = RaceClock(3, DAY, 3, 1, close + timedelta(minutes=1))
    actions = plan_realtime(close, [done, first, second])
    kinds = [a.kind for a in actions]
    assert kinds[:10] == ["odds_scheduled"] * 10
    assert [(a.page, a.race_id) for a in actions[:2]] == [("odds3t", 3), ("odds3t", 2)]
    assert kinds[10:12] == ["beforeinfo", "stadium_exhibition"]
    assert set(kinds[12:]) == {"odds_closing", "raceresult"}


def test_plan_skips_unreachable_and_early_closing():
    close = CLOSE.replace(tzinfo=None)
    race = RaceClock(1, DAY, 15, 1, close)
    assert plan_realtime(close - timedelta(seconds=5), [race]) == []
    assert plan_realtime(close, [race]) == []
    kinds = {a.kind for a in plan_realtime(close + timedelta(minutes=1), [race])}
    assert kinds == {"odds_closing"}


def test_result_polling_waits_and_backs_off():
    close = CLOSE.replace(tzinfo=None)
    race = RaceClock(1, DAY, 15, 1, close)
    assert not result_due(close + timedelta(minutes=5, seconds=59), race)
    assert result_due(close + timedelta(minutes=6), race)
    race.result_checked_at = close + timedelta(minutes=6)
    assert not result_due(close + timedelta(minutes=7), race)
    assert result_due(close + timedelta(minutes=8), race)
    race.result_checked_at = close + timedelta(minutes=30)
    assert not result_due(close + timedelta(minutes=35), race)
    assert result_due(close + timedelta(minutes=40), race)
    race.result_ready = True
    assert not result_due(close + timedelta(hours=1), race)


def test_realtime_tick_defers_rest_of_unclosed_race(monkeypatch, tmp_path):
    close = CLOSE.replace(tzinfo=None)
    race = RaceClock(1, DAY, 24, 3, close)

    @contextmanager
    def runtime():
        yield None, tmp_path, None

    @contextmanager
    def session(engine):
        yield None

    seen = []

    def odds(report, engine, root, fetcher, target, page, mode, *, realtime):
        assert realtime
        seen.append((page, mode))
        return "not_closed_yet"

    monkeypatch.setattr(realtime, "now_jst", lambda: datetime(2026, 9, 10, 15, 7))
    monkeypatch.setattr(realtime, "today_jst", lambda: DAY)
    monkeypatch.setattr(realtime, "now_utc", lambda: close + timedelta(minutes=7))
    monkeypatch.setattr(realtime, "crawl_runtime", runtime)
    monkeypatch.setattr(realtime, "load_races", lambda *a: [race])
    monkeypatch.setattr(realtime, "Session", session)
    monkeypatch.setattr(realtime, "targets", lambda *a: [TARGET])
    monkeypatch.setattr(realtime, "fetch_odds", odds)
    monkeypatch.setattr(realtime, "fetch_official", lambda *a: seen.append(a[-1]))
    realtime.realtime_tick(JobReport("realtime", DAY, CLOSE))
    assert seen == [("odds3t", "closing"), "raceresult"]


@mysql
def test_deferred_odds_in_mysql(db, tmp_path, monkeypatch):
    engine, day, _ = db
    job = program(tmp_path, engine, day)
    close = datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=6)
    now = close - timedelta(seconds=12)

    class Clock:
        @staticmethod
        def now(tz):
            return now

    monkeypatch.setattr(collect_odds, "datetime", Clock)

    class Fetch:
        def get(self, url):
            return FetchedBody(
                url, html("odds3t", day, ON_SALE), now + timedelta(seconds=13)
            )

    def run(mode):
        return collect_odds.collect_page(
            engine, tmp_path, Fetch(), job, "odds3t", mode, realtime=True
        )

    with pytest.raises(collect_odds.OddsDeferred, match="missed_slot"):
        run("scheduled")
    now = close + timedelta(minutes=1)
    with pytest.raises(collect_odds.OddsDeferred, match="not_closed_yet"):
        run("closing")
    with Session(engine) as s:
        assert not s.scalar(
            text("SELECT COUNT(*) FROM odds_snapshots WHERE race_id=:r"), {"r": job.id}
        )
        rows = s.execute(
            text("""SELECT a.status, f.available_at_utc FROM collection_attempts a
            JOIN source_fetches f ON f.id=a.fetch_id
            WHERE a.target_date=:d AND a.source_kind='odds3t'"""),
            {"d": day},
        ).all()
        assert [r.status for r in rows] == ["skipped", "skipped"]
        assert all(r.available_at_utc for r in rows)
    later = (close + timedelta(minutes=7)).replace(tzinfo=None)
    (clock,) = load_races(engine, day, later)
    assert clock.closing_pages == set() and clock.scheduled_slots == set()
    assert clock.result_checked_at is None
    with Session(engine) as s, s.begin():
        attempt = start(
            s, "raceresult", day, "raceresult:24:3", "https://example.invalid"
        )
        s.execute(
            text("""UPDATE collection_attempts SET stadium_number=24, race_number=3,
            started_at_utc=:t WHERE id=:a"""),
            {"t": later, "a": attempt},
        )
        finish(s, attempt, "no_event")
    (clock,) = load_races(engine, day, later)
    assert clock.result_checked_at == later
