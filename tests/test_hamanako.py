import sqlite3
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.official import stadium_url
from boatrace_crawler.parsers.equipment import parse_hamanako_roster
from boatrace_crawler.parsers.hamanako import parse_exhibitions, parse_ratings
from boatrace_crawler.repositories.stadium import save_race

DAY = date(2026, 12, 17)
TAB = """<title>BOAT RACE 浜名湖</title>
<li class="link selected" data-kind="2"><a data-day="20261217" data-race="3">オリジナル展示データ</a></li>"""
TABLE = (
    TAB
    + """<table><thead><tr><th>枠</th><th>級別/登録番号</th>
<th>体重</th><th>調整</th><th>チルト</th><th>展示<br>タイム</th><th colspan="3">オリジナル展示データ</th></tr>
<tr><th>一周</th><th>まわり足</th><th>直線</th></tr></thead><tbody>"""
    + "".join(
        f"""<tr><td>{lane}</td><td><span class="com-toban"><span>B1</span>/400{lane}</span></td>
    <td>53</td><td></td><td>0</td><td>6.66</td><td>37.58</td><td>5.35</td><td>8.04</td></tr>"""
        for lane in (2, 1, 3, 4, 5, 6)
    )
    + "</tbody></table>"
)


def test_hamanako():
    assert (
        stadium_url(DAY, 6, 3, "hamanako_race")
        == "https://www.boatrace-hamanako.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1"
    )
    with pytest.raises(ValueError):
        stadium_url(DAY, 24, 3, "hamanako_race")
    assert (
        parse_exhibitions(
            (TAB + "<p>更新までしばらくお待ちください\n</p>").encode(), DAY, 3
        )
        == []
    )
    first, second, *_ = parse_exhibitions(
        TABLE.replace("5.35", "0", 1).replace("8.04", "--", 1).encode(), DAY, 3
    )
    assert (
        first.entry_number,
        first.racer_number,
        first.turn_time_sec,
        first.straight_time_sec,
    ) == (2, 4002, 0, None)
    assert (
        second.entry_number,
        second.lap_time_sec,
        second.turn_time_sec,
        second.straight_time_sec,
    ) == (1, Decimal("37.58"), Decimal("5.35"), Decimal("8.04"))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("浜名湖", "大村"),
        ("20261217", "20261218"),
        ('data-race="3"', 'data-race="2"'),
        ("selected", ""),
        ("一周", "半周"),
        ("<td>1</td>", "<td>2</td>"),
        ("4001", "4002"),
        ("37.58", "不明"),
        ("<td>6.66</td>", ""),
    ],
)
def test_wrong_page_or_invalid_data(old: str, new: str):
    with pytest.raises(ValueError):
        parse_exhibitions(TABLE.replace(old, new).encode(), DAY, 3)


@pytest.mark.parametrize(
    "args",
    [
        ["collect-stadium", "--stadium", "24", "--page", "ratings"],
        [
            "collect-stadium",
            "--stadium",
            "06",
            "--page",
            "comments",
            "--metadata",
            "missing",
        ],
        ["collect-equipment", "--stadium", "06", "--start-date", "2026-04-09"],
        [
            "collect-equipment",
            "--stadium",
            "24",
            "--kind",
            "motor",
            "--start-date",
            "2026-05-24",
        ],
    ],
)
def test_invalid_cli(args: list[str]):
    assert CliRunner().invoke(app, args).exit_code == 2


def test_same_day_and_race_different_stadium(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(
        sqlite3.adapters, (date, sqlite3.PrepareProtocol), date.isoformat
    )
    with Session(create_engine("sqlite://")) as session:
        for sql in [
            "CREATE TABLE races(id, race_date, stadium_number, race_number)",
            "INSERT INTO races VALUES(1,'2026-12-17',24,3),(2,'2026-12-17',6,3)",
            "CREATE TABLE source_fetches(id INTEGER, source_kind TEXT, fetched_at_utc, available_at_utc)",
            "INSERT INTO source_fetches VALUES(1,'open_api',1,1),(2,'hamanako_race',2,2),(3,'hamanako_race',3,3),(4,'hamanako_race',4,NULL)",
            "CREATE TABLE entry_programs(race_id,entry_number,racer_number,motor_number,fetch_id)",
            """CREATE TABLE original_exhibitions(race_id INTEGER,entry_number INTEGER,fetch_id INTEGER,
            half_lap_time_sec NUMERIC,lap_time_sec NUMERIC,turn_time_sec NUMERIC,straight_time_sec NUMERIC,start_type TEXT,
            exhibition_rating NUMERIC,rating_max INTEGER)""",
        ]:
            session.execute(text(sql))
        session.execute(
            text("INSERT INTO entry_programs VALUES(2,:n,:r,NULL,1)"),
            [dict(n=n, r=4000 + n) for n in range(1, 7)],
        )

        def save(fid: int, html: str):
            save_race(
                session,
                DAY,
                6,
                "hamanako_race",
                3,
                fid,
                [],
                parse_exhibitions(html.encode(), DAY, 3),
            )

        with pytest.raises(ValueError, match="登録番号"):
            save(2, TABLE.replace("4001", "4999"))
        save(2, TABLE)
        save(3, TABLE)
        save(4, TABLE.replace("37.58", "37.60", 1))
        assert session.execute(
            text(
                "SELECT race_id,fetch_id,count(*) FROM original_exhibitions GROUP BY race_id,fetch_id ORDER BY fetch_id"
            )
        ).all() == [(2, 2, 6), (2, 4, 1)]
        assert (
            session.scalar(
                text("SELECT entry_number FROM original_exhibitions WHERE fetch_id=4")
            )
            == 2
        )


def rating_html(kind: int) -> str:
    title, selector, headers, details = {
        0: (
            "選手成績",
            "syussou",
            "印 枠 登録番号 FL ST 全国 当地 モーター ボート 選手・記者コメント モーター評価",
            """<td class="col10_comment"><table><tr><td class="tag">前日</td><td class="comment_text">回り足はいい</td></tr>
           <tr><td class="tag">当日</td><td class="comment_text">記者所見</td></tr></table></td>
           <td class="col11">伸足：○</td><td class="col11">回足：◎</td><td class="col11">出足：△</td>""",
        ),
        3: (
            "モーター評価・履歴",
            "motor_history",
            "枠 登録番号 評価 No.",
            '<td class="icon_mark">◎</td><td>前回</td><td>△</td>',
        ),
        1: (
            "直前予想",
            "tbl_cyokuzen",
            "枠 登録番号 体重 直前気配 コンピ指数 行き足 回り足 ピット離れ モーター評価",
            "<td>52</td><td>△</td><td>◎</td><td>○</td><td>△</td><td>43</td>",
        ),
    }[kind]
    tab = TAB.replace('kind="2"', f'kind="{kind}"').replace(
        "オリジナル展示データ", title
    )
    ths = "".join(f"<th>{h}</th>" for h in headers.split())
    motor = (
        '<td><a data-url="?page=index_motor_hist&amp;motor_no=06">6</a></td>'
        if kind != 1
        else ""
    )
    return (
        tab
        + f'<table class="{selector}"><thead><tr>{ths}</tr></thead>'
        + "".join(
            f'<tbody><tr><td class="waku">{i}</td><td class="com-toban">A1/400{i}</td>{motor}{details}</tr></tbody>'
            for i in [2, 1, 3, 4, 5, 6]
        )
        + "</table>"
    )


def test_ratings_and_comments():
    html = rating_html(0)
    ratings, comments = parse_ratings(html.encode(), DAY, 3, "hamanako_comments")
    r = ratings[0]
    assert (
        r.entry_number,
        r.motor_number,
        r.acceleration_rating,
        r.straight_rating,
        r.turn_rating,
    ) == (2, 6, "△", "○", "◎")
    assert len(comments) == 6 and comments[0].racer_number == 4002
    assert all(
        c.body == "回り足はいい"
        and c.published_at_utc is None
        and c.comment_type == "before_race"
        for c in comments
    )
    for old, new in [
        ("当日", "不明"),
        ("motor_no=06", "motor_no=07"),
        ("出足", "伸足"),
        ("4002", "4003"),
        ("20261217", "20261216"),
    ]:
        with pytest.raises(ValueError):
            parse_ratings(html.replace(old, new).encode(), DAY, 3, "hamanako_comments")
    overall, _ = parse_ratings(rating_html(3).encode(), DAY, 3, "hamanako_ratings")
    assert all(r.motor_rating == "◎" for r in overall)


def test_before_ratings():
    html = rating_html(1)
    rows, _ = parse_ratings(html.encode(), DAY, 3, "hamanako_before")
    r = rows[0]
    assert (r.approach_rating, r.turn_rating, r.pit_exit_rating, r.motor_rating) == (
        "△",
        "◎",
        "○",
        "△",
    )
    empty = html.translate(str.maketrans("", "", "△◎○"))
    assert parse_ratings(empty.encode(), DAY, 3, "hamanako_before") == ([], [])


@pytest.mark.parametrize(
    ("kind", "label", "title", "start"),
    [
        ("motor", "モーター", "モーターランキング", date(2026, 4, 9)),
        ("boat", "ボート", "ボートデータ", date(2026, 10, 10)),
    ],
)
def test_hamanako_roster(kind, label, title, start):
    row = f'<tr>{"<td></td>" * 2 if kind == "motor" else ""}<td><a href="?page=index_{kind}_hist&amp;{kind}_no=06">6</a></td></tr>'
    html = f"""<title>ボートレース浜名湖 Official Site - {title}</title>
    <p>現{label}の使用開始：{start:%Y年%m月%d日}</p>
    <div class="left motor-tbl"><table class="par-table01"><thead><tr>{"<th></th>" * 2 if kind == "motor" else ""}<th>{label}番号</th></tr></thead>
    <tbody>{row}</tbody></table></div>"""
    assert parse_hamanako_roster(html.encode(), start, kind) == [6]
    for bad in [
        html.replace(row, row * 2),
        html.replace(row, ""),
        html.replace('06">', '07">'),
        html.replace("浜名湖", "大村"),
        html.replace("2026年", "2025年"),
    ]:
        with pytest.raises(ValueError):
            parse_hamanako_roster(bad.encode(), start, kind)
