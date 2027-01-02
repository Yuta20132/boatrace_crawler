import gzip
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from random import SystemRandom
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.database import make_engine
from boatrace_crawler.jobs.previous import check_previous_day
from boatrace_crawler.jobs.query import (
    general_grade,
    load_races,
    meeting_registered,
)
from boatrace_crawler.jobs.select import result_due
from boatrace_crawler.parsers.official import parse_official, seconds
from boatrace_crawler.parsers.period import parse_period
from boatrace_crawler.repositories.daily import (
    pre_race_observations,
    result_observation,
)
from boatrace_crawler.repositories.official import meeting_at
from boatrace_crawler.services.official import (
    collect_meeting_schedules,
    collect_official_page,
    unclassified,
)

DAY = date(2026, 12, 17)


def html(page: str, day: date = DAY, pop: int = 3) -> bytes:
    body = f"""<div class="heading2_area"><img src="/text_place2_24.png"></div>
    <div class="heading2_title is-SGa"><h2>選手権</h2></div>
    <li class="is-active2"><span class="tab2_inner">{day.month}月{day.day}日<span>初日</span></span></li>
    <table><thead><tr><th><a href="/race/{page}?rno=1&amp;jcd=24&amp;hd={day:%Y%m%d}">1R</a></th></tr></thead>
    <tbody><tr><td>締切予定時刻</td><td>15:30</td></tr></tbody></table>
    <div class="title16__add2020"><h3 class="title16_titleDetail__add2020">予選 1800m</h3>進入固定 安定板使用</div>"""
    if page == "racelist":
        body += "<table><thead><tr><th>枠</th></tr></thead>"
        for n in range(1, 7):
            body += f"""<tbody><tr><td>{n}</td><td></td><td><div>800{n} / A1</div>
            <div><a href="/profile?toban=800{n}">選手{n}</a></div><div>東京/大阪<br>25歳/52.0kg</div></td>
            <td>F0<br>L0<br>0.16</td><td>6.0<br>20<br>30</td><td>0<br>0<br>0</td>
            <td>1<br>10<br>20</td><td>2<br>30<br>40</td></tr></tbody>"""
        return (body + "</table>").encode()
    for n in [2, 1, 3] if page == "beforeinfo" else [3, 2, 1]:
        body += f"""<div class="table1_boatImage1"><span class="table1_boatImage1Number">{n}</span><span class="table1_boatImage1Time">F.02</span></div>"""
    if page == "beforeinfo":
        body += """<table><thead><tr><th>枠</th></tr></thead><tbody><tr><td>1</td><td></td><td></td><td>52kg</td>
        <td>6.80</td><td>-0.5</td><td>新</td><td><ul><li>リング×２</li></ul></td></tr>
        <tr><td></td></tr><tr><td>0.0</td></tr></tbody></table>"""
    else:
        body += f"""<table><thead><tr><th>着</th></tr></thead><tbody><tr><td>１</td><td>1</td><td>8001 選手1</td><td>1'48"5</td></tr>
        <tr><td>１</td><td>2</td><td>8002 選手2</td><td>1'48"5</td></tr>
        <tr><td>Ｆ</td><td>3</td><td>8003 選手3</td><td></td></tr></tbody></table>
        <table><thead><tr><th>勝式</th></tr></thead><tbody>
        <tr><td>単勝</td><td>1</td><td>¥1,000</td><td>{pop}</td></tr>
        <tr><td>2</td><td>¥500</td><td>2</td></tr>
        <tr><td>3連単</td><td>不成立</td><td></td><td></td></tr></tbody></table>
        <table><tr><th>返還</th></tr><tr><td>3</td></tr></table>"""
    return body.encode()


def test_official_identity_and_entries():
    body = html("racelist")
    obs = parse_official(body, DAY, 24, 1, "racelist")
    assert obs.start == DAY and obs.end is None
    assert obs.race.program.closed_at_utc == datetime(2026, 12, 17, 6, 30, tzinfo=UTC)
    assert obs.race.program.grade_number == 1 and obs.grade_number == 1
    entry = obs.race.entries[0]
    assert entry.local_win_rate == 0
    assert (entry.rank_number, entry.branch_number, entry.birthplace_number) == (
        1,
        13,
        27,
    )
    assert obs.conditions == {"is_fixed_entry": True, "has_stabilizer": True}
    for d, s, n in [(DAY, 1, 1), (DAY, 24, 2), (DAY + timedelta(days=1), 24, 1)]:
        with pytest.raises(ValueError):
            parse_official(body, d, s, n, "racelist")
    changed = body.decode().replace("初日", "順延").encode()
    obs = parse_official(changed, DAY, 24, 1, "racelist")
    assert obs.start is None and obs.conditions["race_status"] == "postponed"


def test_courses_and_ties():
    preview = parse_official(
        html("beforeinfo"), DAY, 24, 1, "beforeinfo"
    ).race.previews[0]
    assert (preview.entry_number, preview.exhibition_course, preview.exhibition_st) == (
        1,
        2,
        Decimal("-.02"),
    )
    assert preview.parts == [dict(name="リング", quantity=2)]
    r = parse_official(html("raceresult"), DAY, 24, 1, "raceresult").race.result
    assert r.entries[0].actual_course == 3 and r.entries[0].race_time_sec == Decimal(
        "108.5"
    )
    assert r.entries[2].accident_info == "F" and r.refund_entries == [3]
    assert [(x.item_index, x.amount_yen, x.popularity) for x in r.payouts[:2]] == [
        (0, 1000, 3),
        (1, 500, 2),
    ]
    assert r.payouts[-1].label == "不成立"
    with pytest.raises(ValueError):
        seconds("""1'60"1""")


def test_period_record():
    line = bytearray(b"0" * 416)
    line[:4] = b"4320"
    line[39:49] = b"A1S6001011"
    line[58:66] = b"07560459"
    line[79:82] = b"016"
    line[174:195] = b"202622025110120260430"
    profile, stats = parse_period(bytes(line), 2026, 2)[0]
    assert profile["birth_date"] == date(1985, 1, 1)
    assert [stats[k] for k in ("win_rate", "top2_percent", "average_st")] == list(
        map(Decimal, ("7.56", "45.9", "0.16"))
    )
    with pytest.raises(ValueError):
        parse_period(bytes(line), 2026, 1)


@pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase6_test",
    reason="Phase 6専用MySQL",
)
def test_mysql_official(tmp_path: Path):
    engine = make_engine(DatabaseSettings())
    day = date(2100, 1, 1) + timedelta(days=SystemRandom().randrange(30000))

    class Fetch:
        def get(self, url: str) -> FetchedBody:
            return FetchedBody(url, body, datetime.now(UTC))

    def run(page: str, metadata: Path | None = None) -> int:
        return collect_official_page(
            engine, tmp_path, Fetch(), day, 24, 1, page, metadata=metadata
        )

    with engine.connect() as c:
        assert c.scalar(text("SELECT DATABASE()")) == "boatrace_phase6_test"
    before = datetime.now(UTC)
    body = html("racelist", day)
    with patch(
        "boatrace_crawler.services.publication.mark_published",
        side_effect=RuntimeError("公開直前の失敗"),
    ):
        with pytest.raises(RuntimeError, match="公開直前"):
            run("racelist")
    meta = next(tmp_path.rglob("*.meta.json"))
    with engine.connect() as c:
        assert not c.scalar(
            text("SELECT count(*) FROM races WHERE race_date=:day"), dict(day=day)
        )
        first = c.scalar(
            text(
                "SELECT fetch_id FROM collection_attempts WHERE target_date=:day AND status='failed' AND source_kind='racelist'"
            ),
            dict(day=day),
        )
        assert first
        assert not c.scalar(
            text("SELECT available_at_utc FROM source_fetches WHERE id=:fid"),
            dict(fid=first),
        )
    assert run("racelist", meta) == first
    assert run("racelist", meta) == first
    assert unclassified(engine, day, 24, None) == [1]
    body = html("beforeinfo", day)
    run("beforeinfo")
    body = b"broken"
    with pytest.raises(ValueError):
        run("raceresult")
    body = html("raceresult", day)
    old = run("raceresult")
    run("raceresult")
    body = html("raceresult", day, 4)
    new = run("raceresult")
    assert unclassified(engine, day, 24, None) == []
    with Session(engine) as s:
        rid, mid = s.execute(
            text(
                "SELECT id,meeting_id FROM races WHERE race_date=:d AND stadium_number=24 AND race_number=1"
            ),
            dict(d=day),
        ).one()
        assert meeting_at(s, mid, before) is None
        now = datetime.now(UTC)
        assert meeting_at(s, mid, now)["fetch_id"] == first
        assert (
            s.scalar(
                text("SELECT count(*) FROM race_results WHERE race_id=:r"), dict(r=rid)
            )
            == 2
        )
        assert (
            s.scalar(text("SELECT count(*) FROM payouts WHERE race_id=:r"), dict(r=rid))
            == 6
        )
        assert (
            s.scalar(
                text(
                    "SELECT count(*) FROM collection_attempts a JOIN source_fetches f ON f.id=a.fetch_id WHERE target_date=:d AND status='failed' AND f.available_at_utc IS NULL"
                ),
                dict(d=day),
            )
            == 1
        )
        assert result_observation(s, rid, now)["fetch_id"] == new != old
        data = pre_race_observations(s, rid, now)
        assert data["entry_previews"][0]["parts_changed_count"] == 2
        assert len(data["entry_programs"]) == 6
    engine.dispose()


def test_schedule_boundary():
    body = """<table><thead><tr><th>場</th><th>30</th><th>1</th><th>2</th><th>3</th></tr></thead>
    <tbody><tr><th><a href="/data/stadium?jcd=24">大村</a></th><td></td>
    <td colspan="2" class="is-gradeColorSG"><a href="/race/raceindex?jcd=24&amp;hd=20261202">選手権</a></td><td></td></tr></tbody></table>""".encode()
    obs = parse_official(body, date(2026, 12, 2), 24, None, "meeting_schedule")
    assert (obs.start, obs.end) == (date(2026, 12, 1), date(2026, 12, 2))
    # 日程の SG 色は凡例どおり SG と PG1 を区別しない。
    assert obs.grade == "SG" and obs.grade_number is None and obs.meeting_type is None
    with pytest.raises(ValueError):
        parse_official(body, date(2026, 12, 3), 24, None, "meeting_schedule")
    ippan = body.replace(b"is-gradeColorSG", b"is-gradeColorIppan")
    rookie = body.replace(b"is-gradeColorSG", b"is-gradeColorRookie")
    parsed = parse_official(ippan, date(2026, 12, 2), 24, None, "meeting_schedule")
    assert parsed.grade_number == 5
    lady = parse_official(rookie, date(2026, 12, 2), 24, None, "meeting_schedule")
    assert lady.meeting_type == "ルーキーシリーズ" and lady.grade_number is None


def test_empty_result_and_cancelled():
    body = html("raceresult").decode().split('<div class="table1_boatImage1">')[0]
    assert parse_official(body.encode(), DAY, 24, 1, "raceresult").race.result is None
    cancelled = parse_official(
        body.replace("予選", "中止").encode(), DAY, 24, 1, "raceresult"
    )
    assert cancelled.race.result.result_status == "cancelled"
    assert cancelled.race.result.entries == []


NOTICE = '<div class="title12"><h3 class="title12_title is-type1">{}</h3></div>'


def notice_page(label: str = "レース中止", day: date = DAY) -> str:
    body = html("raceresult", day).decode()
    return body.split('<div class="table1_boatImage1">')[0] + NOTICE.format(label)


def later(body: bytes, race: int = 1, page: str = "raceresult"):
    return parse_official(body, DAY, 24, race, page, fetched_on=DAY + timedelta(1))


def test_result_cancelled_heading():
    obs = later(notice_page().encode())
    result = obs.race.result
    assert (result.result_status, result.entries, result.payouts) == (
        "cancelled",
        [],
        [],
    )
    assert obs.conditions == {
        "is_fixed_entry": True,
        "has_stabilizer": True,
        "race_status": "cancelled",
        "status_label": "レース中止",
        "is_cancelled": True,
    }
    with pytest.raises(ValueError):
        later(notice_page().encode(), 2)


@pytest.mark.parametrize("fetched_on", [None, DAY - timedelta(1), DAY])
def test_cancelled_heading_ignored_until_next_day(fetched_on):
    body = notice_page()
    obs = parse_official(body.encode(), DAY, 24, 1, "raceresult", fetched_on=fetched_on)
    assert obs.race.result is None
    assert obs.conditions == {"is_fixed_entry": True, "has_stabilizer": True}
    # 日タブなどによる従来の中止判定は当日でも有効。
    body = body.replace("初日", "中止").encode()
    obs = parse_official(body, DAY, 24, 1, "raceresult", fetched_on=fetched_on)
    assert obs.race.result.result_status == "cancelled"
    assert obs.conditions["status_label"] == "中止"


def test_postponed_tab_wins_over_cancelled_heading():
    body = notice_page().replace("初日", "順延").encode()
    obs = later(body)
    assert obs.conditions["race_status"] == "postponed"
    assert obs.conditions["is_cancelled"] is False
    assert obs.race.result is None


@pytest.mark.parametrize(
    "body",
    [
        notice_page("※ データはありません。"),
        notice_page("2Rレース中止"),
        notice_page("")
        .replace("title12_title", "other")
        .replace("></h3>", ">レース中止</h3>"),
        notice_page("※ データはありません。") + "<p>レース中止</p>",
    ],
)
def test_other_notices_stay_pending(body):
    obs = later(body.encode())
    assert obs.race.result is None and "race_status" not in obs.conditions


def test_cancelled_heading_ignored_beside_results_or_on_other_pages():
    notice = NOTICE.format("レース中止").encode()
    obs = later(html("raceresult") + notice)
    assert obs.race.result.result_status == "finished"
    obs = later(html("beforeinfo") + notice, page="beforeinfo")
    assert "race_status" not in obs.conditions


@pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase6_test",
    reason="Phase 6専用MySQL",
)
def test_mysql_cancelled_heading(tmp_path: Path):
    engine = make_engine(DatabaseSettings())
    day = date(2001, 1, 1) + timedelta(days=SystemRandom().randrange(3000))
    body = b""
    # JSTの翌日0時はUTCでは開催日の15時。
    midnight = datetime(day.year, day.month, day.day, 15, tzinfo=UTC)
    at = midnight - timedelta(hours=1)

    class Fetch:
        def get(self, url: str) -> FetchedBody:
            return FetchedBody(url, body, at)

    def run(page: str = "raceresult", **kwargs) -> int:
        return collect_official_page(
            engine, tmp_path, Fetch(), day, 24, 1, page, **kwargs
        )

    def state():
        now = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=1)
        (clock,) = load_races(engine, day, now)
        check = check_previous_day(engine, day, now)
        return result_due(now, clock), check.counts

    def statuses(table: str, column: str) -> list:
        with engine.connect() as c:
            return list(
                c.scalars(
                    text(f"""SELECT t.{column} FROM {table} t
                    JOIN races r ON r.id=t.race_id
                    JOIN source_fetches f ON f.id=t.fetch_id
                    WHERE r.race_date=:d AND f.source_kind='raceresult'
                    ORDER BY t.fetch_id"""),
                    dict(d=day),
                )
            )

    body = html("racelist", day)
    run("racelist")
    body = notice_page(day=day).encode()
    at = midnight - timedelta(seconds=1)
    run(resume=True)
    assert statuses("race_results", "result_status") == []
    assert statuses("race_conditions", "race_status") == [None]
    due, counts = state()
    assert due and counts["missing_results"] == 1
    assert unclassified(engine, day, 24, None) == [1]

    # daily-previous と同じ resume=True でも、当日の未確定取得は再利用しない。
    at = midnight
    fid = run(resume=True)
    at = midnight + timedelta(hours=1)
    assert run(resume=True) == fid
    run()
    assert statuses("race_results", "result_status") == ["cancelled"]
    assert statuses("race_conditions", "race_status") == [None, "cancelled"]
    due, counts = state()
    assert not due
    assert (counts["missing_results"], counts["cancelled_races"]) == (0, 1)
    assert unclassified(engine, day, 24, None) == []
    engine.dispose()


def test_stage_keys():
    head = """<div class="heading2_area"><img src="/text_place2_24.png"></div>
    <div class="heading2_title"><h2>選手権</h2></div><li class="is-active">得点率一覧</li>
    <a href="/race/raceindex?hd=20261217&amp;jcd=24">一覧</a>"""
    body = "".join(
        f"""<h3 class="title9_mainLabel">{stage}</h3>
    <table><thead><tr><th>登録番号</th><th>得点率</th><th>得点</th><th>減点</th></tr></thead>
    <tbody><tr><td>1</td><td>4320</td><td>選手</td><td>A1</td><td>8.5</td><td></td>
    <td>17</td><td>-5</td><td></td><td></td><td></td></tr></tbody></table>"""
        for stage in ("予選", "決勝")
    )
    obs = parse_official((head + body).encode(), DAY, 24, None, "pointrank")
    assert [
        (x["stage_index"], x["stage_label"], x["penalty_points"]) for x in obs.records
    ] == [(1, "予選", -5), (2, "決勝", -5)]


def _ippan(page: str) -> str:
    path = Path(__file__).parent / "fixtures" / f"stadium01-kiryu-{page}-ippan.html.gz"
    return gzip.decompress(path.read_bytes()).decode()


IPPAN_DAY = date(2026, 12, 27)


@pytest.mark.parametrize("page", ["information", "pointrank"])
def test_general_grade_empty_meeting_page(page):
    obs = parse_official(_ippan(page).encode(), IPPAN_DAY, 1, None, page)
    assert obs.no_event and obs.grade_number == 5
    assert obs.records == [] and obs.withdrawals == {}


@pytest.mark.parametrize("page", ["information", "pointrank"])
def test_general_grade_empty_meeting_page_identity(page):
    body = _ippan(page)
    other = "pointrank" if page == "information" else "information"
    for day, stadium, kind in [
        (IPPAN_DAY + timedelta(days=1), 1, page),
        (IPPAN_DAY, 2, page),
        (IPPAN_DAY, 1, other),
        (IPPAN_DAY, 1, "rankingmotor"),
    ]:
        with pytest.raises(ValueError):
            parse_official(body.encode(), day, stadium, None, kind)
    mixed = body.replace(
        "resultlist?jcd=01&amp;hd=20261227", "resultlist?jcd=02&amp;hd=20261227"
    )
    with pytest.raises(ValueError, match="節ページが一致しません"):
        parse_official(mixed.encode(), IPPAN_DAY, 1, None, page)


@pytest.mark.parametrize(
    ("page", "old", "new"),
    [
        ("information", "is-ippan", "is-G1a"),
        ("pointrank", "is-ippan", "is-G3b"),
        ("information", "<title>レース特記事項", "<title>レース一覧"),
        ("pointrank", "<li>", '<li class="is-active">'),
        ("pointrank", "resultlist?", "pointrank?"),
        ("pointrank", "※ データはありません。", "メンテナンス中"),
        ("pointrank", '<div class="title12">', '<table></table><div class="title12">'),
        ("information", "※ 現在、お知らせはありません。", "欠場"),
        ("information", "</tbody>", "<tr><td>追加</td></tr></tbody>"),
        ("information", 'class="title7"', 'class="other"'),
        ("information", 'class="tab3 is-type1__3rdadd"', 'class="other"'),
    ],
)
def test_general_grade_unexpected_meeting_layout(page, old, new):
    body = _ippan(page)
    assert old in body
    with pytest.raises(ValueError, match="節ページが一致しません"):
        parse_official(body.replace(old, new, 1).encode(), IPPAN_DAY, 1, None, page)


@pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase6_test",
    reason="Phase 6専用MySQL",
)
def test_mysql_shared_meeting_schedule(tmp_path: Path):
    engine = make_engine(DatabaseSettings())
    # 日程表の先頭が30日になるよう、前月が30日の月を使う。
    day = date(2200 + SystemRandom().randrange(500), 12, 2)
    urls: list[str] = []

    class Fetch:
        def get(self, url: str) -> FetchedBody:
            urls.append(url)
            rows = "".join(
                f"""<tr><th><a href="/data/stadium?jcd={s:02d}">場</a></th><td></td>
                <td colspan="2" class="is-gradeColor{g}"><a href="/race/raceindex?jcd={s:02d}&amp;hd={day:%Y%m%d}">節{s}</a></td><td></td></tr>"""
                for s, g in ((1, "Ippan"), (12, "G3"))
            )
            body = f"""<table><thead><tr><th>場</th><th>30</th><th>1</th><th>2</th><th>3</th></tr></thead>
            <tbody>{rows}</tbody></table>""".encode()
            return FetchedBody(url, body, datetime.now(UTC))

    result = collect_meeting_schedules(engine, tmp_path, Fetch(), day, [1, 12, 24])
    assert len(urls) == 1 and set(result.errors) == {24}
    assert result.fetches == {1: result.fetched, 12: result.fetched}
    again = collect_meeting_schedules(engine, tmp_path, Fetch(), day, [1, 12])
    assert len(urls) == 1 and again.fetches == result.fetches
    with Session(engine) as s:
        assert meeting_registered(s, day, 1) and not meeting_registered(s, day, 24)
        assert general_grade(s, day, 1) and not general_grade(s, day, 12)
        assert (
            s.scalar(
                text("SELECT count(*) FROM meetings WHERE fetch_id=:f"),
                dict(f=result.fetched),
            )
            == 2
        )
        assert (
            s.scalar(
                text("SELECT IS_FREE_LOCK(:k)"),
                dict(k=f"official:boatrace_phase6_test:{day}:1"),
            )
            == 1
        )
    engine.dispose()
