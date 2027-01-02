from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import StaticPool

from boatrace_crawler.jobs import daily, previous
from boatrace_crawler.jobs.runner import JobReport

DAY = date(2026, 12, 27)
START = datetime(2026, 12, 27, 0, 0)

SCHEMA = [
    """CREATE TABLE source_fetches (id INTEGER PRIMARY KEY, source_kind TEXT,
    source_url TEXT, fetched_at_utc TEXT, available_at_utc TEXT, raw_path TEXT)""",
    """CREATE TABLE races (id INTEGER PRIMARY KEY, race_date TEXT,
    stadium_number INTEGER, race_number INTEGER)""",
    """CREATE TABLE race_programs (race_id INTEGER, fetch_id INTEGER, day_label TEXT)""",
    """CREATE TABLE race_conditions (race_id INTEGER, fetch_id INTEGER,
    race_status TEXT, is_cancelled INTEGER)""",
    """CREATE TABLE race_results (race_id INTEGER, fetch_id INTEGER,
    result_status TEXT)""",
    """CREATE TABLE odds_snapshots (race_id INTEGER, fetch_id INTEGER,
    page_kind TEXT, is_closing INTEGER)""",
    """CREATE TABLE collection_attempts (id INTEGER PRIMARY KEY, source_kind TEXT,
    target TEXT, status TEXT, target_date TEXT, stadium_number INTEGER,
    race_number INTEGER, fetch_id INTEGER, error_message TEXT)""",
]


class Store:
    def __init__(self):
        self.engine = create_engine("sqlite://", poolclass=StaticPool)

        @event.listens_for(self.engine, "before_cursor_execute", retval=True)
        def iso_dates(conn, cursor, statement, parameters, context, executemany):
            return statement, tuple(
                value.isoformat() if isinstance(value, date) else value
                for value in parameters
            )

        self.next_id = 0
        for statement in SCHEMA:
            self.run(statement)

    def run(self, sql: str, **params) -> None:
        with self.engine.begin() as connection:
            connection.execute(text(sql), params)

    def race(self, rid: int, stadium: int = 10, race: int = 1) -> int:
        self.run(
            "INSERT INTO races VALUES (:id, :day, :s, :r)",
            id=rid,
            day=DAY.isoformat(),
            s=stadium,
            r=race,
        )
        return rid

    def fetch(
        self,
        source: str,
        *,
        url: str | None = None,
        published: bool = True,
        target: str | None = None,
        status: str | None = None,
        stadium: int | None = None,
        race: int | None = None,
        error: str | None = None,
        day: date = DAY,
    ) -> int:
        self.next_id += 1
        fid = self.next_id
        stamp = (START + timedelta(seconds=fid)).isoformat(sep=" ")
        self.run(
            "INSERT INTO source_fetches VALUES (:id, :s, :u, :t, :a, :p)",
            id=fid,
            s=source,
            u=url or f"https://example.invalid/{source}",
            t=stamp,
            a=stamp if published else None,
            p=f"{source}/{day.isoformat()}/{fid}.gz",
        )
        if target is not None:
            self.run(
                """INSERT INTO collection_attempts (source_kind, target, status,
                target_date, stadium_number, race_number, fetch_id, error_message)
                VALUES (:s, :t, :st, :d, :stadium, :race, :f, :e)""",
                s=source,
                t=target,
                st=status or ("success" if published else "failed"),
                d=day.isoformat(),
                stadium=stadium,
                race=race,
                f=fid,
                e=error,
            )
        return fid

    def odds(
        self,
        rid: int,
        mode: str,
        *,
        page: str = "odds3t",
        published: bool = True,
        status: str | None = None,
        race: int = 1,
        error: str | None = None,
    ) -> int:
        fid = self.fetch(
            page,
            url=f"https://example.invalid/{page}?rno={race}",
            published=published,
            target=f"{mode}:10:{race}R",
            status=status,
            stadium=10,
            race=race,
            error=error,
        )
        if published and status != "no_event":
            self.run(
                "INSERT INTO odds_snapshots VALUES (:r, :f, :p, :c)",
                r=rid,
                f=fid,
                p=page,
                c=int(mode == "closing"),
            )
        return fid

    def result(self, rid: int, status: str = "finished") -> None:
        fid = self.fetch("raceresult", url=f"https://example.invalid/result/{rid}")
        self.run("INSERT INTO race_results VALUES (:r, :f, :s)", r=rid, f=fid, s=status)

    def program(self, rid: int, label: str, source: str = "open_api", **kw) -> None:
        fid = self.fetch(source, **kw)
        self.run("INSERT INTO race_programs VALUES (:r, :f, :l)", r=rid, f=fid, l=label)

    def condition(self, rid: int, status: str | None, cancelled: int | None) -> None:
        fid = self.fetch("beforeinfo", url=f"https://example.invalid/before/{rid}")
        self.run(
            "INSERT INTO race_conditions VALUES (:r, :f, :s, :c)",
            r=rid,
            f=fid,
            s=status,
            c=cancelled,
        )

    def complete(self, rid: int = 1, race: int = 1) -> int:
        self.race(rid, race=race)
        self.result(rid)
        self.odds(rid, "closing", race=race)
        return rid

    def check(self) -> previous.PreviousDayCheck:
        return previous.check_previous_day(self.engine, DAY, START + timedelta(days=1))


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(previous, "missed_odds", lambda engine, day, now: [1, 2])
    return Store()


def test_missing_result_and_closing_are_reported(store):
    store.race(1, stadium=12, race=3)
    check = store.check()
    assert check.counts["missing_results"] == 1
    assert check.counts["missing_closing"] == 1
    assert check.counts["missed_odds"] == 2
    assert [(g.kind, g.stadium, g.race) for g in check.gaps] == [
        ("missing_results", 12, 3),
        ("missing_closing", 12, 3),
    ]


@pytest.mark.parametrize("label", ["中止", "順延"])
def test_day_label_excludes_cancelled_race(store, label):
    store.race(1)
    store.program(1, "３日目", source="racelist")
    store.program(1, label)
    check = store.check()
    assert check.gaps == []
    assert check.counts["cancelled_races"] == 1


def test_label_from_other_source_is_kept_per_source(store):
    store.race(1)
    store.program(1, "順延", source="racelist")
    store.program(1, "３日目")
    assert store.check().counts["cancelled_races"] == 1


def test_superseded_or_unpublished_label_is_ignored(store):
    store.race(1)
    store.program(1, "順延")
    store.program(1, "３日目")
    store.program(1, "中止", published=False)
    check = store.check()
    assert check.counts["cancelled_races"] == 0
    assert check.counts["missing_results"] == 1


@pytest.mark.parametrize(
    ("status", "flag"), [("cancelled", 1), ("postponed", 0), (None, 1)]
)
def test_race_condition_excludes_cancelled_race(store, status, flag):
    store.race(1)
    store.condition(1, status, flag)
    assert store.check().gaps == []


def test_unrelated_condition_does_not_exclude(store):
    store.race(1)
    store.condition(1, None, None)
    assert store.check().counts["missing_results"] == 1


@pytest.mark.parametrize("status", ["cancelled", "postponed"])
def test_result_status_excludes_cancelled_race(store, status):
    store.race(1)
    store.result(1, status)
    assert store.check().gaps == []


def test_finished_result_keeps_closing_check(store):
    store.race(1)
    store.program(1, "順延")
    store.result(1, "finished")
    check = store.check()
    assert check.counts["cancelled_races"] == 0
    assert check.counts["missing_closing"] == 1


def test_odds_no_event_excludes_cancelled_race(store):
    store.race(1)
    store.odds(1, "closing", published=False, error="オッズ表を特定できません")
    store.odds(1, "closing", status="no_event")
    check = store.check()
    assert check.gaps == []
    assert check.counts["cancelled_races"] == 1
    assert check.counts["recovered"] == 1


def test_official_no_event_is_not_cancellation(store):
    store.race(1)
    store.fetch(
        "raceresult", target="raceresult:10:1", status="no_event", stadium=10, race=1
    )
    check = store.check()
    assert check.counts["cancelled_races"] == 0
    assert check.counts["missing_results"] == 1


def test_recovered_closing_odds_do_not_fail(store):
    store.race(1)
    store.result(1)
    store.odds(
        1, "closing", published=False, error="closing とオッズの発売状態が一致しません"
    )
    store.odds(1, "closing")
    check = store.check()
    assert check.gaps == []
    assert check.counts["recovered"] == 1


def test_scheduled_success_does_not_recover_closing(store):
    store.complete()
    fid = store.odds(1, "closing", page="odds3f", published=False, error="x")
    store.odds(1, "scheduled", page="odds3f")
    check = store.check()
    assert check.counts["unpublished"] == 1
    assert f"fetch_id={fid}" in check.gaps[0].detail


def test_deferred_closing_odds_do_not_recover_failure(store):
    store.complete()
    fid = store.odds(1, "closing", page="odds3f", published=False, error="x")
    store.fetch(
        "odds3f",
        url="https://example.invalid/odds3f?rno=1",
        target="closing:10:1R",
        status="skipped",
        stadium=10,
        race=1,
        error="締切直後のため発売中の表示です。後で再取得します",
    )
    check = store.check()
    assert check.counts["unpublished"] == 1
    assert check.counts["recovered"] == 0
    assert f"fetch_id={fid}" in check.gaps[0].detail
    store.odds(1, "closing", page="odds3f")
    assert store.check().gaps == []


def test_reprocessed_odds_still_recover_failure(store):
    store.complete()
    store.odds(1, "live", page="odds3f", published=False, error="x")
    store.odds(1, "live", page="odds3f", status="skipped")
    check = store.check()
    assert check.gaps == []
    assert check.counts["recovered"] == 1


def test_failed_scheduled_odds_are_informational(store):
    store.complete()
    store.odds(1, "scheduled", published=False, error="締切前の受信を確認できません")
    store.odds(1, "scheduled", page="oddsk", published=False)
    check = store.check()
    assert check.gaps == []
    assert check.counts["scheduled_odds_failed"] == 2


def test_unresolved_failures_are_grouped_per_target(store):
    store.complete()
    url = "https://example.invalid/fukuoka/1"
    kwargs = dict(url=url, target="fukuoka_race:22:1", stadium=22, race=1)
    store.fetch("fukuoka_race", **kwargs)
    store.fetch("fukuoka_race", published=False, error="ValueError", **kwargs)
    last = store.fetch("fukuoka_race", published=False, error="ValueError", **kwargs)
    store.fetch(
        "fukuoka_race",
        url="https://example.invalid/fukuoka/2",
        target="fukuoka_race:22:2",
        stadium=22,
        race=2,
    )
    check = store.check()
    assert check.counts["unpublished"] == 1
    (gap,) = check.gaps
    assert (gap.stadium, gap.race) == (22, 1)
    assert gap.detail == (
        f"unpublished source=fukuoka_race fetch_id={last} attempts=2 "
        "target=fukuoka_race:22:1 attempt_status=failed error=ValueError"
    )
    store.fetch("fukuoka_race", **kwargs)
    assert store.check().gaps == []


def test_open_api_recovery_across_urls(store):
    store.complete()
    store.fetch(
        "open_api",
        url="https://example.invalid/today.json",
        published=False,
        target="open-api",
    )
    store.fetch(
        "open_api", url="https://example.invalid/20261227.json", target="import"
    )
    store.fetch("open_api", published=False, day=DAY - timedelta(days=1))
    check = store.check()
    assert check.gaps == []
    assert check.counts["recovered"] == 1


def test_unattributed_fetch_stays_unresolved(store):
    store.complete()
    store.fetch("kiryu_motor_report", published=False)
    store.fetch("odds3f", url="https://example.invalid/odds3f?rno=1", published=False)
    store.odds(1, "scheduled", page="odds3f")
    check = store.check()
    assert check.counts["unpublished"] == 2
    assert all("url=https://example.invalid/" in gap.detail for gap in check.gaps)


def test_duplicate_races_are_reported(store):
    store.complete()
    store.race(2)
    check = store.check()
    assert check.counts["duplicate_races"] == 1


def _run_job(store, monkeypatch) -> JobReport:
    @contextmanager
    def runtime():
        yield store.engine, None, None

    monkeypatch.setattr(daily, "crawl_runtime", runtime)
    monkeypatch.setattr(daily, "today_jst", lambda: DAY + timedelta(days=1))
    monkeypatch.setattr(daily, "now_utc", lambda: START + timedelta(days=1))
    report = JobReport("check-previous", DAY, datetime.now(UTC))
    daily.check_previous(report)
    return report


def test_job_succeeds_with_only_informational_counts(store, monkeypatch):
    store.complete()
    store.race(2, race=2)
    store.program(2, "順延")
    store.odds(1, "scheduled", published=False)
    report = _run_job(store, monkeypatch)
    assert report.failed == 0
    assert report.registered == 2
    assert "cancelled_races=1" in report.events[0].detail
    assert "scheduled_odds_failed=1" in report.events[0].detail


def test_job_logs_remaining_gaps(store, monkeypatch):
    store.complete()
    fid = store.fetch(
        "rankingmotor",
        published=False,
        target="rankingmotor:24:None",
        stadium=24,
        error="ValueError",
    )
    report = _run_job(store, monkeypatch)
    assert report.failed
    assert "unpublished=1" in report.events[0].detail
    event = report.events[1]
    assert event.stadium == 24 and event.race is None
    assert f"source=rankingmotor fetch_id={fid}" in event.detail


def test_daily_previous_rechecks_cancelled_results(store, monkeypatch):
    store.race(1)
    store.result(1, "cancelled")
    store.complete(2, race=2)
    calls = []

    @contextmanager
    def runtime():
        yield store.engine, None, None

    def fetch(report, engine, root, fetcher, day, stadium, race, page, **kwargs):
        calls.append((race, page, kwargs))

    monkeypatch.setattr(daily, "crawl_runtime", runtime)
    monkeypatch.setattr(daily, "today_jst", lambda: DAY + timedelta(days=1))
    monkeypatch.setattr(daily, "fetch_open_api", lambda *a, **k: None)
    monkeypatch.setattr(daily, "fetch_official", fetch)
    monkeypatch.setattr(daily, "targets", lambda *a: [])
    daily.daily_previous(JobReport("daily-previous", DAY, datetime.now(UTC)))
    assert calls == [(1, "raceresult", {"resume": False})]
