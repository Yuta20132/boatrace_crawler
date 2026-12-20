from datetime import datetime, timedelta
from pathlib import Path

from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.jobs.backup import restore_database
from boatrace_crawler.jobs.runner import OverlapError, job_lock
from boatrace_crawler.jobs.select import (
    RaceClock,
    exhibition_page_keys,
    in_operating_hours,
    missed_slots,
    morning_detail_page_keys,
    plan_realtime,
)
from boatrace_crawler.services.collect_odds import due
from boatrace_crawler.services.import_daily import check_day

ROOT = Path(__file__).resolve().parents[1]


def test_job_help_lists_phase9_commands():
    result = CliRunner().invoke(app, ["job", "--help"])
    assert result.exit_code == 0
    assert "daily-previous" in result.stdout
    assert "realtime" in result.stdout
    assert "backup" in result.stdout
    assert "monitor" in result.stdout


def test_missed_slot_is_not_a_realtime_target():
    close = datetime(2026, 12, 21, 6, 0)
    missed_now = close - timedelta(minutes=10) + timedelta(minutes=1)
    race = RaceClock(1, None, 24, 3, close)
    assert due(close, missed_now) is None
    assert plan_realtime(missed_now, [race]) == []
    assert missed_slots(close, missed_now, set()) == [close - timedelta(minutes=10)]


def test_due_slot_selects_all_odds_pages():
    close = datetime(2026, 12, 21, 6, 0)
    now = close - timedelta(minutes=5)
    race = RaceClock(1, None, 12, 1, close)
    kinds = {(a.kind, a.page) for a in plan_realtime(now, [race])}
    assert ("odds_scheduled", "odds3t") in kinds
    assert ("odds_scheduled", "oddstf") in kinds
    assert all(a.kind != "odds_closing" for a in plan_realtime(now, [race]))


def test_exhibition_and_closing_selection():
    close = datetime(2026, 12, 21, 6, 0)
    before = RaceClock(1, None, 24, 1, close, has_exhibition=True)
    actions = plan_realtime(close - timedelta(minutes=20), [before])
    assert {a.kind for a in actions} == {"beforeinfo", "stadium_exhibition"}
    after = RaceClock(1, None, 15, 1, close, closing_pages={"odds3t"})
    closing = plan_realtime(close + timedelta(minutes=1), [after])
    assert all(a.kind in {"odds_closing", "raceresult"} for a in closing)
    assert "odds3t" not in {a.page for a in closing if a.kind == "odds_closing"}
    assert exhibition_page_keys(15) == ()
    assert exhibition_page_keys(24) == ("race",)
    assert morning_detail_page_keys(24) == ("comments",)


def test_operating_hours():
    assert in_operating_hours(datetime(2026, 12, 21, 6, 0))
    assert in_operating_hours(datetime(2026, 12, 21, 23, 59))
    assert not in_operating_hours(datetime(2026, 12, 21, 5, 59))


def test_overlap_lock(tmp_path):
    with job_lock("realtime", tmp_path):
        try:
            with job_lock("realtime", tmp_path):
                raise AssertionError("second lock acquired")
        except OverlapError:
            pass


def test_schema_guard_unchanged():
    class Engine:
        class url:
            database = "boatrace"

    try:
        check_day(Engine(), datetime(2027, 1, 1).date())
        raise AssertionError("guard removed")
    except ValueError as exc:
        assert "対象期間外" in str(exc)


def test_restore_refuses_same_schema():
    class Settings:
        db_name = "boatrace_prod"
        db_password = None
        db_host = "shared-mysql"
        db_port = 3306
        db_user = "boatrace_user"

    try:
        restore_database(Settings(), Path("missing.sql.gz"), "boatrace_prod")
        raise AssertionError("same schema accepted")
    except ValueError as exc:
        assert "別" in str(exc)


def test_systemd_units_are_noninteractive():
    script = (ROOT / "scripts/run-scheduled-job.sh").read_text(encoding="utf-8")
    service = (ROOT / "deploy/systemd/boatrace-job@.service").read_text(
        encoding="utf-8"
    )
    timer = (ROOT / "deploy/systemd/boatrace-realtime.timer").read_text(
        encoding="utf-8"
    )
    assert "docker compose run --rm -T crawler" in script
    assert "WorkingDirectory=__REPO_ROOT__" in service
    assert "Asia/Tokyo" in timer
    assert "Persistent=false" in timer
