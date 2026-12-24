import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.database import make_engine
from boatrace_crawler.parsers.omura import parse_comments, parse_race
from boatrace_crawler.services.official import collect_official_page

DAY = date(2026, 11, 2)
TITLE = "<title>ボートレース大村</title>"
COMMENTS = (
    TITLE
    + """<table><tr><th>選手名</th><th>コメント</th><th>モーター</th><th>過去コメント</th></tr>
<tr><td><a href="?toban=4001">選手</a></td><td>普通<br>
<font color="red">「調整した」 [08:01]</font>
<font color="red">レース後「伸びた」 [16:32]</font></td><td></td>
<td><a href="comment_past.php?day=20261102&num=4001"></a></td></tr></table>"""
)


def race_html(before: bool = False) -> bytes:
    html = (
        TITLE
        + """<a href="/yosou/syussou.php?day=20261102&race=03"></a>
<select name=race><option selected value=3>3R</option></select>
<table><tr>"""
        + "".join(
            f'<td class="sp_waku{n}"><a href="?toban=400{n}">選手</a></td>'
            for n in range(1, 7)
        )
        + """</tr></table>
<table><tr><th>枠</th><th>選手名</th><th colspan=2>M評価(記者)</th><th>出足</th><th>伸足</th><th>回足</th></tr>"""
    )
    for n in range(1, 7):
        html += f"""<tr><td>{n}</td><td>選手</td>
        <td>4点</td><td>{n}号機</td><td>◎</td><td>○</td><td>△</td></tr>
        <tr><td><a href="past.php?num=400{n}&day=20261102"></a></td></tr>"""
    if before:
        return (html + "</table>展示航走終了後から開始").encode()
    html += '</table><p class="tenji_text">展示評価は6点満点</p><table><tr>'
    html += (
        "".join(
            f"<th>{s}</th>"
            for s in "枠 ST 展示タイム 一周 まわり足 直線 チルト スタート 展示評価".split()
        )
        + "</tr>"
    )
    for n in [1, 2, 3, 4, 6, 5]:
        html += f"<tr><td>{n}</td><td>F.01</td><td>6.77</td><td>36.{n}</td><td>0</td><td>--</td><td></td><td>D</td><td>5</td></tr>"
    return (html + "</table>").encode()


def test_exhibition():
    ratings, rows = parse_race(race_html(), DAY, 3)
    assert ratings[0].motor_rating == "4点"
    assert ratings[0].turn_rating == "△"
    assert rows[4].entry_number == 6 and rows[4].lap_time_sec == Decimal("36.6")
    assert rows[4].turn_time_sec == 0 and rows[4].straight_time_sec is None
    assert rows[4].rating_max == 6 and rows[4].start_type == "D"
    assert parse_race(race_html(True), DAY, 3) == (ratings, [])
    for old, new in [
        (b"20261102", b"20261103"),
        (b"value=3", b"value=2"),
        (b"toban=4001", b"toban=4002"),
        (b"36.1", b"invalid"),
        (b"<tr><td>6</td><td>F.01</td>", b"<tr><td>5</td><td>F.01</td>"),
    ]:
        with pytest.raises(ValueError):
            parse_race(race_html().replace(old, new), DAY, 3)


def test_comments():
    base, update, after = parse_comments(COMMENTS.encode(), DAY)
    assert base.body == "普通" and base.published_at_utc is None
    assert update.published_at_utc == datetime(2026, 11, 1, 23, 1)
    assert after.comment_type == "post_race" and after.published_at_utc == datetime(
        2026, 11, 2, 7, 32
    )
    for bad in ["num=4002", "day=20261103&num=4001"]:
        with pytest.raises(ValueError):
            parse_comments(COMMENTS.replace("num=4001", bad).encode(), DAY)
    # 過去日URLが開催中の一覧を返しても、当日コメントは保存しない。
    with pytest.raises(ValueError, match="対象日が一致しません"):
        parse_comments(
            COMMENTS.replace("day=20261102", "day=20261225").encode(), date(2022, 1, 1)
        )


def test_unmeasured_and_negative_exhibition():
    missing = race_html().replace(b"<td>36.1</td>", "<td>測定不能</td>".encode(), 1)
    _, rows = parse_race(missing, DAY, 3)
    boat = next(row for row in rows if row.entry_number == 1)
    assert boat.lap_time_sec is None and boat.turn_time_sec == 0
    negative = race_html().replace(b"<td>0</td>", b"<td>-1.60</td>", 1)
    _, rows = parse_race(negative, DAY, 3)
    boat = next(row for row in rows if row.entry_number == 1)
    assert boat.turn_time_sec == Decimal("-1.60")
    with pytest.raises(ValueError, match="展示の数値が不正です"):
        parse_race(race_html().replace(b"36.1", b"-10800.00", 1), DAY, 3)


def test_rating_keyed_by_racer_when_table_drops_boat():
    html = race_html().decode()
    dropped = html.replace(
        """<tr><td>1</td><td>選手</td>
        <td>4点</td><td>1号機</td><td>◎</td><td>○</td><td>△</td></tr>
        <tr><td><a href="past.php?num=4001&day=20261102"></a></td></tr>""",
        "",
        1,
    )
    for old, new in [(2, 1), (3, 2), (4, 3), (5, 4), (6, 5)]:
        dropped = dropped.replace(
            f"<tr><td>{old}</td><td>選手</td>",
            f"<tr><td>{new}</td><td>選手</td>",
            1,
        )
    ratings, exhibitions = parse_race(dropped.encode(), DAY, 3)
    assert [(r.entry_number, r.racer_number) for r in ratings] == [
        (2, 4002),
        (3, 4003),
        (4, 4004),
        (5, 4005),
        (6, 4006),
    ]
    assert sorted(e.entry_number for e in exhibitions) == [1, 2, 3, 4, 5, 6]
    unknown = race_html().replace(b"past.php?num=4001", b"past.php?num=4999", 1)
    with pytest.raises(ValueError, match="枠と登録番号が一致しません"):
        parse_race(unknown, DAY, 3)


def test_motor_zero_is_missing():
    ratings, _ = parse_race(
        race_html().replace("1号機".encode(), "0号機".encode(), 1), DAY, 3
    )
    assert ratings[0].motor_number is None
    assert ratings[0].racer_number == 4001
    assert [r.motor_number for r in ratings[1:]] == [2, 3, 4, 5, 6]


def test_cli_validation():
    for args in [
        ["collect-stadium", "--stadium", "15"],
        ["collect-stadium", "--page", "comments", "--race", "2"],
        ["backfill-stadium", "--start-date", "2026-11-02", "--end-date", "2026-11-01"],
    ]:
        assert CliRunner().invoke(app, args).exit_code == 2


@pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase7_test",
    reason="大村専用MySQL",
)
def test_mysql_omura(tmp_path: Path):
    engine = make_engine(DatabaseSettings())

    class Fetch:
        body = race_html(True)

        def get(self, url: str) -> FetchedBody:
            return FetchedBody(url, self.body, datetime.now(UTC))

    fetch = Fetch()

    def collect(meta: Path | None = None) -> int:
        return collect_official_page(
            engine, tmp_path, fetch, DAY, 24, 3, "omura_race", metadata=meta
        )

    with engine.begin() as c:
        assert c.scalar(text("SELECT DATABASE()")) == "boatrace_phase7_test"
        c.execute(
            text(
                "INSERT INTO races(race_date,stadium_number,race_number) VALUES(:d,24,3) ON DUPLICATE KEY UPDATE id=id"
            ),
            dict(d=DAY),
        )
        rid = c.scalar(
            text(
                "SELECT id FROM races WHERE race_date=:d AND stadium_number=24 AND race_number=3"
            ),
            dict(d=DAY),
        )
        c.execute(
            text(
                "INSERT INTO race_entries VALUES(:r,:n) ON DUPLICATE KEY UPDATE race_id=race_id"
            ),
            [dict(r=rid, n=n) for n in range(1, 7)],
        )
    before = collect()
    meta = next(tmp_path.rglob("*.meta.json"))
    assert collect(meta) == before
    fetch.body = race_html()
    after = collect()
    again = collect()
    fetch.body = COMMENTS.encode()
    fid = collect_official_page(
        engine, tmp_path, fetch, DAY, 24, None, "omura_comments"
    )
    fetch.body = b"invalid"
    with pytest.raises(ValueError):
        collect()
    with engine.connect() as c:
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM original_exhibitions WHERE fetch_id IN (:before,:again)"
                ),
                dict(before=before, again=again),
            )
            == 0
        )
        assert (
            c.scalar(
                text("SELECT count(*) FROM original_exhibitions WHERE race_id=:r"),
                dict(r=rid),
            )
            == 6
        )
        assert (
            c.scalar(
                text("SELECT count(*) FROM entry_motor_ratings WHERE race_id=:r"),
                dict(r=rid),
            )
            == 6
        )
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM racer_comments WHERE fetch_id=:fid AND page_date=:d AND race_id IS NULL"
                ),
                dict(fid=fid, d=DAY),
            )
            == 3
        )
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM source_fetches WHERE id=:id AND available_at_utc IS NOT NULL"
                ),
                dict(id=after),
            )
            == 1
        )
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM collection_attempts a JOIN source_fetches f ON a.fetch_id=f.id WHERE a.target_date=:day AND a.status='failed' AND f.available_at_utc IS NULL"
                ),
                dict(day=DAY),
            )
            >= 1
        )
    engine.dispose()


@pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or DatabaseSettings().db_name != "boatrace_phase7_test",
    reason="大村専用MySQL",
)
def test_retry_comments_after_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from boatrace_crawler.services import official

    engine = make_engine(DatabaseSettings())

    class Fetch:
        calls = 0

        def get(self, url: str) -> FetchedBody:
            self.calls += 1
            return FetchedBody(url, COMMENTS.encode(), datetime.now(UTC))

    fetch = Fetch()
    args = (engine, tmp_path, fetch, DAY, 24, None, "omura_comments")
    ids = []
    original = official.save_comments

    def fail(session, day, fid, comments):
        original(session, day, fid, comments)
        ids.append(fid)
        raise RuntimeError("保存後に失敗")

    with monkeypatch.context() as patch:
        patch.setattr(official, "save_comments", fail)
        with pytest.raises(RuntimeError, match="保存後に失敗"):
            collect_official_page(*args)
    params = dict(fid=ids[0])
    when = text("SELECT available_at_utc FROM source_fetches WHERE id=:fid")
    count = text("SELECT COUNT(*) FROM racer_comments WHERE fetch_id=:fid")
    with engine.connect() as c:
        assert c.execute(when, params).scalar_one() is None
        assert c.scalar(count, params) == 0
    meta = next(tmp_path.rglob("*.meta.json"))
    assert collect_official_page(*args, metadata=meta) == ids[0]
    with engine.connect() as c:
        published = c.scalar(when, params)
        assert published is not None
    assert collect_official_page(*args, metadata=meta) == ids[0]
    with engine.connect() as c:
        assert c.scalar(when, params) == published
        assert c.scalar(count, params) == 3
    assert fetch.calls == 1
    engine.dispose()
