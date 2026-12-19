from datetime import date
from decimal import Decimal

import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.tokoname import parse_tokoname

DAY = date(2026, 12, 17)
MOTOR = '<a data-url="?page=index_motor_hist&amp;motor_no=06">6</a>'
LANES = [2, 1, 3, 4, 6, 5]


def page(kind: int, title: str, css: str, headers: str, detail: str) -> str:
    ths = "".join(f"<th>{h}</th>" for h in headers.split())
    rows = "".join(
        f'<tbody><tr><td class="waku">{n}</td><td class="com-toban">B1/400{n}</td>{detail}</tr></tbody>'
        for n in LANES
    )
    return f"""<title>BOAT RACE 常滑</title><li class="selected" data-kind="{kind}"><a data-day="20261217" data-race="3">{title}</a></li>
    <div class="category-oriten"><table class="{css}"><thead><tr>{ths}</tr></thead>{rows}</table></div>"""


RACE = page(
    2,
    "オリジナル展示データ",
    "par-table01",
    "枠 登録番号 体重 チルト 展示タイム オリジナル展示データ 調整 一周 まわり足 直線",
    "<td>53</td><td>0</td><td>6.52</td><td>36.78</td><td>0</td><td>--</td></tr><tr><td>1.0</td>",
)
COMMENTS = page(
    1,
    "選手コメント",
    "syussou-comment",
    "枠 登録番号 選手コメント 過去",
    """<td class="tag">直前</td><td class="comment">伸びる</td><td><table><tbody><tr><td class="tag">直前</td><td class="comment">後続R</td></tr></tbody></table></td>
    </tr><tr><td class="tag">前日</td><td class="comment">普通</td>""",
)


def test_urls():
    sources = STADIUM_PAGES[8]
    assert set(sources) == {"comments", "race", "motor", "ratings"}
    assert set(sources.values()).isdisjoint(equipment_urls(DAY, 8, "motor"))
    for key, group, kind in [
        ("comments", "syussou", "&kind=1"),
        ("ratings", "syussou", ""),
        ("race", "cyokuzen", "&kind=2"),
        ("motor", "yosou", "&kind=2"),
    ]:
        assert (
            stadium_url(DAY, 8, 3, sources[key])
            == f"https://www.boatrace-tokoname.jp/modules/yosou/group-{group}.php?day=20261217&race=3{kind}&if=1"
        )
    with pytest.raises(ValueError):
        stadium_url(DAY, 6, 3, sources["race"])
    assert (
        CliRunner()
        .invoke(app, ["collect-stadium", "--stadium", "08", "--page", "before"])
        .exit_code
        == 2
    )


def test_exhibition():
    _, rows, _ = parse_tokoname(RACE.encode(), DAY, 3, "tokoname_race")
    assert [r.entry_number for r in rows] == LANES
    r = rows[0]
    assert (r.racer_number, r.lap_time_sec, r.turn_time_sec, r.straight_time_sec) == (
        4002,
        Decimal("36.78"),
        0,
        None,
    )
    pending = RACE.split("<div")[0] + "<p>更新までしばらくお待ちください</p>"
    assert parse_tokoname(pending.encode(), DAY, 3, "tokoname_race") == ([], [], [])


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("常滑", "浜名湖"),
        ("20261217", "20261218"),
        ('race="3"', 'race="2"'),
        ("4002", "4001"),
        ("一周", "半周"),
        ("<tr><td>1.0</td></tr>", ""),
        ("36.78", "不明"),
    ],
)
def test_invalid(old: str, new: str):
    with pytest.raises(ValueError):
        parse_tokoname(RACE.replace(old, new).encode(), DAY, 3, "tokoname_race")


def test_current_comments_only():
    html = COMMENTS.replace("直前", "記者", 1)
    _, _, comments = parse_tokoname(html.encode(), DAY, 3, "tokoname_comments")
    assert len(comments) == 11
    assert [
        (c.entry_number, c.racer_number, c.comment_type, c.body) for c in comments[:2]
    ] == [(2, 4002, "before_race", "普通"), (1, 4001, "update", "伸びる")]
    assert all(c.published_at_utc is None and c.body != "後続R" for c in comments)
    with pytest.raises(ValueError):
        parse_tokoname(
            COMMENTS.replace("直前", "不明").encode(), DAY, 3, "tokoname_comments"
        )


def test_motor_ratings():
    marks = "".join(
        f'<td class="col11">{x}</td>' for x in "伸足 ◎ 回足 △ 出足 ○".split()
    )
    html = page(
        0,
        "選手成績",
        "syussou",
        "記者印 枠 登録番号 FL 平均ST 全国 当地 モーター ボート モーター評価 早見",
        f"<td>{MOTOR}</td>{marks}",
    )
    rows, _, _ = parse_tokoname(html.encode(), DAY, 3, "tokoname_ratings")
    row = rows[0]
    assert (
        row.motor_number,
        row.acceleration_rating,
        row.straight_rating,
        row.turn_rating,
    ) == (6, "○", "◎", "△")
    html = page(
        2,
        "モーター履歴",
        "motor_history",
        "枠 登録番号 評価 No 優出回数 履歴",
        f'<td class="col3">◎</td><td class="col3">{MOTOR}</td>',
    )
    rows, _, _ = parse_tokoname(html.encode(), DAY, 3, "tokoname_motor_rating")
    assert rows[0].motor_rating == "◎"
    with pytest.raises(ValueError):
        parse_tokoname(
            html.replace("no=06", "no=01").encode(), DAY, 3, "tokoname_motor_rating"
        )


@pytest.mark.parametrize(
    ("kind", "label", "start"),
    [("motor", "モーター", date(2026, 10, 6)), ("boat", "ボート", date(2026, 6, 29))],
)
def test_roster(kind, label, start):
    html = f"""<title>ボートレースとこなめ 公式サイト - {label}データ</title><p>現{label}の使用開始：{start:%Y年%m月%d日}</p>
    <div class="motor-tbl left"><table class="par-table01"><thead><tr>{"<th></th>" * 2 if kind == "motor" else ""}<th>{label}番号</th></tr></thead>
    <tbody><tr>{"<td></td>" * 2 if kind == "motor" else ""}<td><a href="?page=index_{kind}_hist&amp;{kind}_no=06">6</a></td></tr></tbody></table></div>"""
    assert parse_site_roster(html.encode(), start, kind, 8) == [6]
    for stadium, day in [(6, start), (8, DAY)]:
        with pytest.raises(ValueError):
            parse_site_roster(html.encode(), day, kind, stadium)
