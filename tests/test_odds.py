import gzip
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import combinations, permutations
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from test_daily_import import capture
from test_daily_import import db as db
from test_inspection import odds_page
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.base import FetchedBody, HttpFetcher
from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.parsers.odds import parse_odds
from boatrace_crawler.repositories.odds import live_fetch, targets
from boatrace_crawler.services import collect_odds, publication
from boatrace_crawler.services.import_daily import import_day

DAY = date(2026, 9, 10)
LANES = range(1, 7)
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAVED_DAY = date(2026, 12, 26)


def matrix(label, size, ordered, raw):
    head = "".join(f'<th>{i}</th><th colspan="{size - 1}">選手</th>' for i in LANES)
    rows = [""] * (10 if size == 3 else 5)
    for first in LANES:
        options = [j for j in LANES if j != first and (ordered or j > first)]
        keys = list((permutations if ordered else combinations)(options, size - 1))
        for i in range(len(rows)):
            if i >= len(keys):
                rows[i] += f'<td class="is-disabled" colspan="{size}"></td>'
            else:
                rows[i] += (
                    "".join(f"<td>{v}</td>" for v in keys[i])
                    + f'<td class="oddsPoint">{raw}</td>'
                )
    return (
        f"<h3>{label}オッズ</h3><table><tr>{head}</tr>"
        + "".join(f"<tr>{r}</tr>" for r in rows)
        + "</table>"
    )


def single(label, raw):
    return (
        f"<h3>{label}オッズ</h3><table><tr><th colspan='3'>選手</th></tr>"
        + "".join(
            f'<tr><td>{i}</td><td>選手</td><td class="oddsPoint">{raw}</td></tr>'
            for i in LANES
        )
        + "</table>"
    )


def html(page, day=DAY, label="締切時オッズ"):
    if page == "odds3t":
        return (
            odds_page(label)
            .replace(b"20260910", day.strftime("%Y%m%d").encode())
            .replace("欠場".encode(), b"10.1")
        )
    body = {
        "odds3f": matrix("3連複", 3, False, "12.7"),
        "odds2tf": matrix("2連単", 2, True, "3.1")
        + matrix("2連複", 2, False, "発売停止"),
        "oddsk": matrix("拡連複", 2, False, "1.2-2.3"),
        "oddstf": single("単勝", "") + single("複勝", "１．０－２．０"),
    }[page]
    return f'<p class="tab4_time">{label}</p><table><tr><th><a href="{page}?rno=3&jcd=24&hd={day:%Y%m%d}">3R</a></th></tr></table>{body}'.encode()


def test_seven_bets():
    entries = [
        e
        for page in ("odds3f", "odds2tf", "oddsk", "oddstf")
        for e in parse_odds(html(page), DAY, 24, 3, page).entries
    ]
    assert Counter(e.bet_type for e in entries) == dict(
        trio=20, exacta=30, quinella=15, quinella_place=15, win=6, place=6
    )
    by_key = {(e.bet_type, e.combination): e for e in entries}
    assert by_key["exacta", "2-1"].odds == Decimal("3.1")
    assert by_key["quinella", "1=2"].raw_odds == "発売停止"
    assert by_key["quinella", "1=2"].odds is None
    assert by_key["win", "1"].odds is None
    assert by_key["place", "1"].maximum_odds == 2
    assert by_key["quinella_place", "1=2"].minimum_odds == Decimal("1.2")
    assert by_key["trio", "1=2=3"].odds == Decimal("12.7")


@pytest.mark.parametrize(
    "old,new",
    [
        ("複勝オッズ", "単勝オッズ"),
        ("１．０－２．０", "3-1"),
        ("１．０－２．０", "3-"),
        ("oddstf?", "oddsk?"),
    ],
)
def test_reject_wrong_page_or_broken_second_table(old, new):
    with pytest.raises(ValueError):
        parse_odds(
            html("oddstf").replace(old.encode(), new.encode()), DAY, 24, 3, "oddstf"
        )


mysql = pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase34_test",
    reason="専用MySQL",
)


def program(root, engine, day, minute=0):
    capture(
        root,
        day,
        minute,
        {
            "closed_at": f"{day} 15:{minute:02}:00",
            "racers": {str(i): {} for i in LANES},
        },
    )
    import_day(engine, root, day)
    with Session(engine) as s:
        return targets(s, day, 24, 3)[0]


@mysql
def test_series(db, tmp_path, monkeypatch):
    engine, day, _ = db
    job = program(tmp_path, engine, day)
    close = datetime.combine(day, datetime.min.time(), UTC) + timedelta(hours=6)
    now = close - timedelta(minutes=10)

    class Clock:
        @staticmethod
        def now(tz):
            return now

    monkeypatch.setattr(collect_odds, "datetime", Clock)
    monkeypatch.setattr(publication, "datetime", Clock)
    calls = []

    class Fetch:
        def get(self, url):
            calls.append(url)
            return FetchedBody(url, html("odds3t", day, "発売中"), now)

    def tick():
        return collect_odds.collect_page(
            engine, tmp_path, Fetch(), job, "odds3t", "scheduled"
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: tick(), range(2)))
    assert sorted(n for _, n in results) == [0, 120]
    first = results[0][0]
    now += timedelta(minutes=1)
    program(tmp_path, engine, day, 2)
    now += timedelta(minutes=1)
    assert tick() == (first, 0)
    now = close - timedelta(minutes=5)
    assert tick() == (None, 0)
    now = close - timedelta(minutes=3) + timedelta(seconds=5)
    second, n = tick()
    assert n == 120
    now = close + timedelta(minutes=1)
    assert tick()[1] == 120
    assert len(calls) == 3
    with Session(engine) as s:
        assert live_fetch(s, job.id, "odds3t", close - timedelta(minutes=3)) == first
        assert live_fetch(s, job.id, "odds3t", close) == second
        for table, count in (("odds_snapshots", 3), ("trifecta_odds", 360)):
            assert (
                s.scalar(
                    text(f"SELECT COUNT(*) FROM {table} WHERE race_id=:r"),
                    {"r": job.id},
                )
                == count
            )


@mysql
def test_resume_and_replay(db, tmp_path, monkeypatch):
    engine, day, _ = db
    job = program(tmp_path, engine, day)
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))
    calls = []

    def get(self, url):
        page = url.split("?")[0].split("/")[-1]
        calls.append(page)
        body = html(page, day)
        if page == "oddstf" and calls.count(page) == 1:
            body = body.replace("複勝オッズ".encode(), b"bad")
        return FetchedBody(url, body, datetime.now(UTC))

    monkeypatch.setattr(HttpFetcher, "get", get)
    args = ["collect-odds", "--date", str(day), "--race", "3"]
    runner = CliRunner()
    assert runner.invoke(app, args).exit_code == 1
    with Session(engine) as s:
        assert (
            s.scalar(
                text("SELECT COUNT(*) FROM odds_snapshots WHERE race_id=:r"),
                {"r": job.id},
            )
            == 4
        )
    call = runner.invoke(app, args)
    assert call.exit_code == 0, call.output
    assert len(calls) == 6 and calls[-1] == "oddstf"
    path = next((tmp_path / "oddsk").rglob("*.meta.json"))
    assert (
        runner.invoke(
            app, args + ["--page", "oddsk", "--metadata", str(path)]
        ).exit_code
        == 0
    )
    assert len(calls) == 6
    with Session(engine) as s:
        for table, count in (
            ("odds_snapshots", 5),
            ("trifecta_odds", 120),
            ("other_odds", 92),
        ):
            assert (
                s.scalar(
                    text(f"SELECT COUNT(*) FROM {table} WHERE race_id=:r"),
                    {"r": job.id},
                )
                == count
            )
    assert runner.invoke(app, args + ["--page", "oddsk", "--force"]).exit_code == 0
    assert len(calls) == 7


def cancelled_page(*, cancel=True, postponed=True, race=12):
    selected = "".join(
        (
            f'<th><a href="odds3t?rno={n}&jcd=10&hd=20261226">{n}R</a></th>'
            if n == race
            else f'<th class="is-thColor2"><a href="odds3t?rno={n}&jcd=10&hd=20261226">{n}R</a></th>'
        )
        for n in range(1, 13)
    )
    tab = "順延" if postponed else "３日目"
    notice = (
        '<h3 class="title12_title is-type1">※ 該当レースは中止になりました。</h3>'
        if cancel
        else ""
    )
    return (
        f'<li class="is-active2"><span class="tab2_inner">12月26日<span>{tab}</span></span></li>'
        f"<table><tr>{selected}</tr></table><h3>3連単オッズ</h3>{notice}"
    ).encode()


def test_cancelled_odds_page_is_not_a_parse_failure():
    snapshot = parse_odds(cancelled_page(), SAVED_DAY, 10, 12)
    assert snapshot.cancelled is True
    assert snapshot.entries == []
    assert snapshot.is_closing is None
    early = parse_odds(cancelled_page(postponed=False), SAVED_DAY, 10, 12)
    assert early.cancelled is True and early.entries == []


def test_missing_odds_table_without_cancel_still_fails():
    with pytest.raises(ValueError, match="オッズ表を特定できません"):
        parse_odds(cancelled_page(cancel=False), SAVED_DAY, 10, 12)
    with pytest.raises(ValueError, match="オッズ表を特定できません"):
        parse_odds(cancelled_page(cancel=False, postponed=True), SAVED_DAY, 10, 12)


def test_saved_official_odds_pages():
    ok = parse_odds(
        gzip.decompress(
            (FIXTURES / "stadium07-gamagori-odds3t-r5.html.gz").read_bytes()
        ),
        SAVED_DAY,
        7,
        5,
    )
    assert ok.cancelled is False
    assert len(ok.entries) == 120
    assert ok.is_closing is True
    cancelled_body = gzip.decompress(
        (FIXTURES / "stadium10-mikuni-odds3t-r12-cancelled.html.gz").read_bytes()
    )
    cancelled = parse_odds(cancelled_body, SAVED_DAY, 10, 12)
    assert cancelled.cancelled is True
    assert cancelled.entries == []
    stripped = cancelled_body.replace("※ 該当レースは中止になりました。".encode(), b"")
    with pytest.raises(ValueError, match="オッズ表を特定できません"):
        parse_odds(stripped, SAVED_DAY, 10, 12)


def test_active_race_with_unsold_links():
    body = (
        html("odds3t", label="オッズ更新時間 15:32")
        .replace(b"tab4_time", b"tab4_refreshText")
        .replace(b"is-thColor2", b"is-thColor3")
    )
    snapshot = parse_odds(body, DAY, 24, 3)
    assert snapshot.is_closing is False
    assert snapshot.source_updated_at_utc == datetime(2026, 9, 10, 6, 32, tzinfo=UTC)
    with pytest.raises(ValueError):
        parse_odds(body, DAY, 24, 2)


@pytest.mark.parametrize(
    "mode,label",
    [
        ("closing", "発売中"),
        ("closing", ""),
        ("scheduled", "締切時オッズ"),
        ("scheduled", ""),
    ],
)
@mysql
def test_wrong_sale_state_is_not_published(db, tmp_path, monkeypatch, mode, label):
    engine, day, _ = db
    job = program(tmp_path, engine, day)
    now = datetime.combine(day, datetime.min.time(), UTC) + timedelta(
        hours=5, minutes=59
    )

    class Clock:
        @staticmethod
        def now(tz):
            return now

    monkeypatch.setattr(collect_odds, "datetime", Clock)

    class Fetch:
        def get(self, url):
            return FetchedBody(url, html("oddstf", day, label), now)

    with pytest.raises(ValueError, match="発売状態"):
        collect_odds.collect_page(engine, tmp_path, Fetch(), job, "oddstf", mode)
    with Session(engine) as s:
        assert (
            s.scalar(
                text("SELECT COUNT(*) FROM odds_snapshots WHERE race_id=:r"),
                {"r": job.id},
            )
            == 0
        )
        assert (
            s.scalar(
                text("""SELECT COUNT(*) FROM source_fetches f JOIN collection_attempts a ON a.fetch_id=f.id
            WHERE a.target_date=:d AND a.source_kind='oddstf' AND a.status='failed' AND f.available_at_utc IS NULL"""),
                {"d": day},
            )
            == 1
        )


@mysql
def test_rollback_and_retry_same_raw(db, tmp_path, monkeypatch):
    engine, day, _ = db
    job = program(tmp_path, engine, day)

    class Fetch:
        def get(self, url):
            return FetchedBody(url, html("odds2tf", day), datetime.now(UTC))

    def fail(*args):
        raise ValueError("公開失敗")

    with monkeypatch.context() as m:
        m.setattr(publication, "mark_published", fail)
        with pytest.raises(ValueError, match="公開失敗"):
            collect_odds.collect_page(
                engine, tmp_path, Fetch(), job, "odds2tf", "closing"
            )
    with Session(engine) as s:
        fid = s.scalar(
            text(
                "SELECT fetch_id FROM collection_attempts WHERE target_date=:d AND source_kind='odds2tf' AND status='failed'"
            ),
            {"d": day},
        )
        assert fid
        for table in ("odds_snapshots", "other_odds"):
            assert not s.scalar(
                text(f"SELECT COUNT(*) FROM {table} WHERE race_id=:r"), {"r": job.id}
            )
    path = next((tmp_path / "odds2tf").rglob("*.meta.json"))
    assert collect_odds.collect_page(
        engine, tmp_path, Fetch(), job, "odds2tf", "closing", metadata=path
    ) == (fid, 45)


def test_deadline_window():
    close = datetime(2026, 12, 19, 6, 55)
    assert collect_odds.due(None, close) is None
    for minutes in (10, 5, 1):
        slot = close - timedelta(minutes=minutes)
        assert collect_odds.due(close, slot - timedelta(microseconds=1)) is None
        assert collect_odds.due(close, slot) == slot
        assert collect_odds.due(close, slot + timedelta(seconds=59)) == slot
        assert collect_odds.due(close, slot + timedelta(seconds=60)) is None
