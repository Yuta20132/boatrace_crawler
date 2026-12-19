from datetime import date
from decimal import Decimal

import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.shimonoseki import parse_shimonoseki

DAY = date(2026, 12, 19)


def html(kind: int, title: str, css: str, headers: str, detail: str) -> str:
    ths = "".join(f"<th>{h}</th>" for h in headers.split())
    prefix = "<td></td>" if kind == 0 else ""
    rows = "".join(
        f"""<tr>{prefix}<td class="waku">{n}</td>
    <td><span class="com-toban">B1/400{n}</span></td>{detail}</tr>"""
        for n in [2, 1, 3, 4, 5, 6]
    )
    return f"""<title>BOAT RACE 下関</title><li class="selected" data-kind="{kind}"><a data-day="20261219" data-race="1">{title}</a></li>
    <table class="{css}"><thead><tr>{ths}</tr></thead><tbody>{rows}</tbody></table>"""


RACE = html(
    2,
    "オリジナル展示データ",
    "oriten",
    "枠 登録番号 体重 チルト 展示タイム 一周 まわり足 直線 調整",
    "<td>56.3</td><td>0</td><td>6.77</td><td>36.70</td><td>5.33</td><td>7.46</td></tr><tr><td></td>",
)


def test_urls():
    assert set(STADIUM_PAGES[19]) == {"race", "comments", "ratings"}
    for key, group, kind in [
        ("race", "cyokuzen", "&kind=2"),
        ("comments", "cyokuzen", "&kind=3"),
        ("ratings", "syussou", ""),
    ]:
        source = STADIUM_PAGES[19][key]
        assert (
            stadium_url(DAY, 19, 1, source)
            == f"https://www.boatrace-shimonoseki.jp/modules/yosou/group-{group}.php?day=20261219&race=1{kind}&if=1"
        )
        with pytest.raises(ValueError):
            stadium_url(DAY, 13, 1, source)
    for page in ("motor", "before"):
        assert (
            CliRunner()
            .invoke(
                app,
                [
                    "collect-stadium",
                    "--date",
                    str(DAY),
                    "--stadium",
                    "19",
                    "--page",
                    page,
                ],
            )
            .exit_code
            == 2
        )


def test_exhibition():
    _, rows, _ = parse_shimonoseki(RACE.encode(), DAY, 1, "shimonoseki_race")
    row = rows[0]
    assert (row.entry_number, row.racer_number) == (2, 4002)
    assert (row.lap_time_sec, row.turn_time_sec, row.straight_time_sec) == tuple(
        map(Decimal, ["36.70", "5.33", "7.46"])
    )
    waiting = RACE.split("<table")[0] + "更新までしばらくお待ちください"
    assert parse_shimonoseki(waiting.encode(), DAY, 1, "shimonoseki_race") == (
        [],
        [],
        [],
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("下関", "尼崎"),
        ("20261219", "20261218"),
        ('race="1"', 'race="2"'),
        ("一周", "半周"),
        ("4002", "4001"),
        ('waku">2', 'waku">1'),
        ("36.70", "非数値"),
        ("<td>7.46</td>", ""),
    ],
)
def test_invalid(old, new):
    with pytest.raises(ValueError):
        parse_shimonoseki(RACE.replace(old, new).encode(), DAY, 1, "shimonoseki_race")


def test_comments():
    doc = html(
        3,
        "選手コメント",
        "comment",
        "枠 登録番号 前日コメント 過去コメント",
        "<td>伸びは普通</td><td><table><tbody><tr><td>履歴</td></tr></tbody></table></td>",
    )
    _, _, rows = parse_shimonoseki(
        doc.replace("伸びは普通", "欠場", 1).encode(), DAY, 1, "shimonoseki_comments"
    )
    assert len(rows) == 5 and rows[0].entry_number == 1
    assert all(r.body == "伸びは普通" and r.comment_type == "before_race" for r in rows)


def test_ratings():
    doc = html(
        0,
        "選手成績",
        "syussou",
        "印 枠 登録番号 FL 平均ST 全国 当地 ボート モーター モーター評価 早見",
        "<td></td>" * 4
        + '<td>37</td><td>31</td><td><ul class="motor_hyouka_list"><li>出足：<img src="/cdn/pc/images/yosou/ico_2.png"></li><li>伸足：<img src="/cdn/pc/images/yosou/ico_1.png"></li><li>回足：</li></ul></td><td></td></tr><tr>'
        + "<td></td>" * 4,
    )
    for n, mark in enumerate("◎○×△", 1):
        rows, _, _ = parse_shimonoseki(
            doc.replace("ico_2", f"ico_{n}").encode(), DAY, 1, "shimonoseki_ratings"
        )
        r = rows[0]
        assert (
            r.motor_number,
            r.acceleration_rating,
            r.straight_rating,
            r.turn_rating,
        ) == (31, mark, "◎", None)
    with pytest.raises(ValueError):
        parse_shimonoseki(
            doc.replace("ico_2", "ico_9").encode(), DAY, 1, "shimonoseki_ratings"
        )


@pytest.mark.parametrize(("kind", "label"), [("boat", "ボート"), ("motor", "モーター")])
def test_roster(kind, label):
    start = date(2026, 4, 29)
    prefix = "<td></td>" * 2 if kind == "motor" else ""
    cell = (
        '<td class="boat_no">58</td>'
        if kind == "boat"
        else '<td><a href="?page=index_motor_hist&amp;motor_no=58">58</a></td>'
    )
    doc = f"""<title>ボートレース下関 Official Site - {label}データ</title>現{label}の使用開始：2026年04月29日
    <div class="motor-tbl left"><table class="par-table01"><thead><tr>{prefix.replace("td", "th")}<th>{label}番号</th></tr></thead><tbody><tr>{prefix}{cell}</tr></tbody></table></div>"""
    assert equipment_urls(start, 19, kind)[f"shimonoseki_{kind}"].startswith(
        "https://www.boatrace-shimonoseki.jp/modules/datafile/"
    )
    assert parse_site_roster(doc.encode(), start, kind, 19) == [58]
    for invalid in [
        doc.replace("04月", "05月"),
        doc.replace("boat_no", "other").replace("motor_no=58", "motor_no=59"),
    ]:
        with pytest.raises(ValueError):
            parse_site_roster(invalid.encode(), start, kind, 19)
