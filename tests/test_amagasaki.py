from datetime import date
from decimal import Decimal

import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.amagasaki import parse_amagasaki
from boatrace_crawler.parsers.equipment import parse_site_roster

DAY = date(2026, 12, 17)


def html(kind: int, title: str, css: str, headers: str, detail: str) -> str:
    ths = "".join(f"<th>{name}</th>" for name in headers.split())
    rows = []
    for n in [2, 1, 3, 4, 5, 6]:
        sep = "/" if kind == 1 else " "
        rows.append(f"""<tbody><tr><td class="waku">{n}</td>
        <td><span class="com-toban"><span>B1</span>{sep}400{n}</span>
        <div class="com-rname"><a href="?toban=400{n}">選手</a></div></td>
        {detail}</tr></tbody>""")
    return f"""<title>BOAT RACE 尼崎</title><li class="selected" data-kind="{kind}"><a data-day="20261217" data-race="3">{title}</a></li>
    <div class="category-oriten"><table class="{css}"><thead><tr>{ths}</tr></thead>{"".join(rows)}</table></div>"""


RACE = html(
    2,
    "オリジナル展示データ",
    "par-table01",
    "枠 登番 体重 調整 チルト 展示タイム オリジナル展示データ 一周 まわり足",
    "<td>52</td><td></td><td>0</td><td>6.8</td><td>36.91</td><td>11.44</td>",
)


def test_urls():
    for key, group, kind in [
        ("race", "cyokuzen", "&kind=2"),
        ("comments", "syussou", ""),
        ("before", "yosou", "&kind=1"),
        ("ratings", "yosou", "&kind=3"),
    ]:
        source = STADIUM_PAGES[13][key]
        assert (
            stadium_url(DAY, 13, 3, source)
            == f"https://www.boatrace-amagasaki.jp/modules/yosou/group-{group}.php?day=20261217&race=3{kind}&if=1"
        )
        with pytest.raises(ValueError):
            stadium_url(DAY, 6, 3, source)
    assert (
        CliRunner()
        .invoke(app, ["collect-stadium", "--stadium", "13", "--page", "motor"])
        .exit_code
        == 2
    )


def test_exhibitions():
    _, rows, _ = parse_amagasaki(RACE.encode(), DAY, 3, "amagasaki_race")
    assert [e.entry_number for e in rows] == [2, 1, 3, 4, 5, 6]
    e = rows[0]
    assert (e.racer_number, e.lap_time_sec, e.turn_time_sec, e.straight_time_sec) == (
        4002,
        Decimal("36.91"),
        Decimal("11.44"),
        None,
    )
    pending = RACE.split("<div")[0] + "<p>更新までしばらくお待ちください</p>"
    assert parse_amagasaki(pending.encode(), DAY, 3, "amagasaki_race") == ([], [], [])
    _, rows, _ = parse_amagasaki(
        RACE.replace("36.91", "0").replace("11.44", "--").encode(),
        DAY,
        3,
        "amagasaki_race",
    )
    assert rows[0].lap_time_sec == 0 and rows[0].turn_time_sec is None


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("尼崎", "常滑"),
        ("20261217", "20261218"),
        ('race="3"', 'race="1"'),
        ("toban=4002", "toban=4001"),
        ("4002", "4001"),
        ("まわり足", "直線"),
        ("36.91", "?"),
        ("<td>11.44</td>", ""),
    ],
)
def test_invalid(old: str, new: str):
    with pytest.raises(ValueError):
        parse_amagasaki(RACE.replace(old, new).encode(), DAY, 3, "amagasaki_race")


def test_comments():
    doc = html(
        0,
        "選手成績",
        "syussou",
        "記者印 枠 登番 FL 平均ST 全国 当地 モーター ボート 選手コメント 早見",
        """<td><table class="comment_area"><tbody>
        <tr><td class="comment_tag_area">前<br>日</td><td class="comment_text">足は普通</td></tr>
        <tr><td class="comment_tag_area">当<br>日</td><td class="comment_text">（記者の目）上向き</td></tr>
        <tr class="comment_history_area"><td><table><tbody><tr><td class="comment_tag_area">前日</td><td class="comment_text">過去</td></tr></tbody></table></td></tr>
        </tbody></table></td>""",
    )
    _, _, comments = parse_amagasaki(doc.encode(), DAY, 3, "amagasaki_comments")
    assert len(comments) == 6 and all(
        c.body == "足は普通" and c.published_at_utc is None for c in comments
    )
    assert (comments[0].entry_number, comments[0].racer_number) == (2, 4002)

    for label, expected in [
        ("１走後", "post_race"),
        ("レース後", "post_race"),
        ("１走目特訓後", "update"),
    ]:
        _, _, rows = parse_amagasaki(
            doc.replace("記者の目", label).encode(), DAY, 3, "amagasaki_comments"
        )
        assert len(rows) == 12 and rows[1].comment_type == expected


def test_motor_rating():
    doc = html(
        3,
        "モーター評価・履歴",
        "motor_history",
        "枠 登番 評価 No. 優出 評価",
        """<td class="icon_mark"><img src="/cdn/pc/images/yosou/icon_2.png"></td>
        <td><a data-url="?page=index_motor_hist&amp;motor_no=06">6</a></td><td>前節</td><td>◎</td>""",
    )
    for n, expected in enumerate("◎○△×", 1):
        rows, _, _ = parse_amagasaki(
            doc.replace("icon_2.", f"icon_{n}.").encode(), DAY, 3, "amagasaki_ratings"
        )
        assert rows[0].motor_number == 6 and rows[0].motor_rating == expected
    with pytest.raises(ValueError):
        parse_amagasaki(
            doc.replace("icon_2.", "icon_99.").encode(), DAY, 3, "amagasaki_ratings"
        )


def test_before():
    doc = html(
        1,
        "直前予想",
        "tbl_cyokuzen",
        "枠 登録番号 体重 直前気配 コンピ指数 行き足 回り足 ピット離れ モーター評価",
        "<td>52</td><td>○</td><td>△</td><td>×</td><td>◎</td><td>45</td>",
    )
    rows, _, _ = parse_amagasaki(doc.encode(), DAY, 3, "amagasaki_before")
    r = rows[0]
    assert (r.approach_rating, r.turn_rating, r.pit_exit_rating, r.motor_rating) == (
        "○",
        "△",
        "×",
        "◎",
    )
    assert parse_amagasaki(
        doc.translate(str.maketrans("", "", "○△×◎")).encode(),
        DAY,
        3,
        "amagasaki_before",
    ) == ([], [], [])


@pytest.mark.parametrize(
    ("kind", "label", "title"),
    [("motor", "モーター", "モーターランキング"), ("boat", "ボート", "ボートデータ")],
)
def test_roster(kind, label, title):
    start = date(2026, 4, 17)
    doc = f"""<title>ボートレース尼崎 Official Site - {title}</title><p>現{label}の使用開始：2026年04月17日</p>
    <div class="motor-tbl left"><table class="par-table01"><thead><tr>{"<th></th>" * 2 if kind == "motor" else ""}<th>{label}番号</th></tr></thead>
    <tbody><tr>{"<td></td>" * 2 if kind == "motor" else ""}<td><a href="?page=index_{kind}_hist&amp;{kind}_no=24">24</a></td></tr></tbody></table></div>"""
    assert equipment_urls(start, 13, kind)[f"amagasaki_{kind}"].startswith(
        "https://www.boatrace-amagasaki.jp/modules/datafile/"
    )
    assert parse_site_roster(doc.encode(), start, kind, 13) == [24]
    for d, s in [(DAY, 13), (start, 6)]:
        with pytest.raises(ValueError):
            parse_site_roster(doc.encode(), d, kind, s)
