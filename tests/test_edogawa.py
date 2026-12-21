from datetime import date

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.edogawa import parse_edogawa
from boatrace_crawler.parsers.equipment import parse_site_roster

DAY = date(2026, 12, 18)
BASE = "https://www.boatrace-edogawa.com/"


def table(cls, head, body):
    headings = "".join(f"<th>{h}</th>" for h in head.split())
    return f"<div class='{cls}'><table class='com-table'><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>"


def mark(key):
    return f"<img src='/sp/page/yosou/images/icon_{key}.png'>"


def html():
    motors = times = ""
    for n in range(1, 7):
        motors += f"""<tr><td>{n}</td><td><a href='season?toban=400{n}'>選手</a><span class='item-pinfo'>400{n}/東京/40</span></td>
        <td><a href='./index.php?page=raceinfo-motor_detail&no=5{n}&day=20261218&race=1'>5{n}</a></td>
        <td>45</td><td>{mark("triangle")}</td><td>{mark("doublecircle")}</td><td>{mark("circle")}</td></tr>"""
        times += f"""<tr><td>{n}</td><td class='item-body-waku'>{7 - n}</td><td>.17</td><td>{mark("triangle")}</td></tr><tr><td>3.2</td></tr>"""
    return table(
        "syussou2",
        "枠 選手名登番/支部/年齢 モーター 波巧拙 モーター評価 番号 ２連対率 出足 伸足",
        motors,
    ) + table("cyokuzen2", "コ｜ス 枠 今節平均 展示評価 ST ST/ST順", times)


def test_race():
    assert (
        stadium_url(DAY, 3, 1, "edogawa_race")
        == BASE + "sp/ajax/ajax_syussou.php?day=20261218&race=1"
    )
    ratings, times = parse_edogawa(html().encode(), DAY, 1)
    assert len(ratings) == len(times) == 6
    assert (
        ratings[0].motor_number,
        ratings[0].acceleration_rating,
        ratings[0].straight_rating,
    ) == (51, "◎", "○")
    assert (
        times[0].entry_number,
        times[0].racer_number,
        times[0].exhibition_rating_mark,
    ) == (6, 4006, "△")
    assert times[0].exhibition_rating is None
    assert parse_edogawa(
        "<div class='js-unit'><div class='error'>更新までしばらくお待ちください</div></div>".encode(),
        DAY,
        1,
    ) == ([], [])


@pytest.mark.parametrize(
    "a,b",
    [
        ("20261218", "20261219"),
        ("race=1", "race=3"),
        ("no=51", "no=52"),
        ("toban=4001", "toban=4002"),
        ("出足", "波巧拙"),
        ("doublecircle", "unknown"),
        ("waku'>6", "waku'>5"),
    ],
)
def test_invalid(a, b):
    with pytest.raises(ValueError):
        parse_edogawa(html().replace(a, b).encode(), DAY, 1)


def test_withdrawn_missing_motor():
    missed = html().replace(
        """<tr><td>1</td><td><a href='season?toban=4001'>選手</a><span class='item-pinfo'>4001/東京/40</span></td>
        <td><a href='./index.php?page=raceinfo-motor_detail&no=51&day=20261218&race=1'>51</a></td>""",
        """<tr><td>1</td><td><a href='season?toban=4001'>選手</a>登番/欠場</td>
        <td></td>""",
        1,
    )
    ratings, times = parse_edogawa(missed.encode(), DAY, 1)
    assert [r.entry_number for r in ratings] == [2, 3, 4, 5, 6]
    assert all(r.motor_number == 50 + r.entry_number for r in ratings)
    assert sorted((t.entry_number, t.racer_number) for t in times) == [
        (n, 4000 + n) for n in range(1, 7)
    ]
    assert all(r.motor_number for r in ratings)


@pytest.mark.parametrize("kind,label", [("motor", "モーター"), ("boat", "ボート")])
def test_equipment(kind, label):
    day = date(2026, 5, 11)
    assert equipment_urls(day, 3, kind) == {
        f"edogawa_{kind}": BASE + f"modules/kouryaku/{kind}_seiseki.php"
    }
    number = (
        "<a href='motor_setsukan.php?pid=5&m=037'>037</a>" if kind == "motor" else "037"
    )
    doc = f"""<title>ボートレース江戸川 - 攻略データ</title>現{label}の使用開始：2026年5月11日
    <table class='linetbl {kind}_data'><tr><td class='bg_item'>{label}番号</td><td class='bg_item'>算出期間</td><td class='bg_item'>節数</td></tr>
    <tr><td>{number}</td>{"<td></td>" * 15}</tr></table>"""
    assert parse_site_roster(doc.encode(), day, kind, 3) == [37]
    for old, new in [("11日", "12日"), ("江戸川", "桐生"), (">037<", ">000<")]:
        with pytest.raises(ValueError):
            parse_site_roster(doc.replace(old, new).encode(), day, kind, 3)
