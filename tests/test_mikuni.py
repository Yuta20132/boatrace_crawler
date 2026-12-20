from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.mikuni import parse_mikuni

DAY = date(2026, 12, 18)
BASE = "https://www.boatrace-mikuni.jp/modules/"


@pytest.mark.parametrize("page", ["race", "comments"])
def test_mikuni(page):
    source = STADIUM_PAGES[10][page]
    race = page == "race"
    group = "cyokuzen" if race else "syussou"
    suffix = "&kind=2" if race else ""
    assert (
        stadium_url(DAY, 10, 1, source)
        == BASE + f"yosou/group-{group}.php?day=20261218&race=1{suffix}&if=1"
    )
    kind, title, css, head, detail = (
        (
            2,
            "オリジナル展示データ",
            "oriten",
            "枠 選手 体重 チルト 展示タイム 一周 まわり足 直線 調整",
            1,
        )
        if race
        else (
            0,
            "選手成績",
            "syussou",
            "評価 枠 選手 FL 平均ST 全国 当地 モーター ボート 選手コメント 早見 勝率2連対率 No.2連対率",
            4,
        )
    )
    head = "".join(f"<th>{s}</th>" for s in head.split()).replace(
        ">選手<", ">級別/登録番号選手名支部/出身地/年齢<"
    )
    doc = f"<title>BOAT RACE 三国</title><li class='selected' data-kind='{kind}'><a data-day='20261218' data-race='1'>{title}</a></li><table class='{css}'><thead><tr>{head}</tr></thead><tbody>"
    for n in (2, 1, 3, 4, 5, 6):
        row = f"<td class='waku'>{n}</td><td class='name'><span class='com-toban'>A2/400{n}</span></td>"
        if race:
            row += "<td></td><td></td><td>6.63</td><td>36.42</td><td>5.37</td><td>6.60</td>"
        else:
            row = (
                "<td>◎</td>"
                + row
                + "<td></td>" * 6
                + "<td>良い<div class='comment_history'><table><tr><td>過去</td></tr></table></div></td><td></td>"
            )
        doc += f"<tr>{row}</tr><tr>" + detail * "<td></td>" + "</tr>"
    doc += "</tbody></table>"
    ratings, times, comments = parse_mikuni(doc.encode(), DAY, 1, source)
    assert not ratings
    assert [(r.entry_number, r.racer_number) for r in times or comments] == [
        (n, 4000 + n) for n in (2, 1, 3, 4, 5, 6)
    ]
    if race:
        assert (
            times[0].lap_time_sec,
            times[0].turn_time_sec,
            times[0].straight_time_sec,
        ) == tuple(map(Decimal, ["36.42", "5.37", "6.60"]))
    else:
        assert all(c.body == "良い" and c.published_at_utc is None for c in comments)
    empty = (
        doc.replace("良い", "")
        .replace("36.42", "")
        .replace("5.37", "")
        .replace("6.60", "")
    )
    assert parse_mikuni(empty.encode(), DAY, 1, source) == ([], [], [])
    for a, b in [
        ("三国", "津"),
        ("20261218", "20261217"),
        ("race='1'", "race='2'"),
        ("4002", "4001"),
        ("waku'>2", "waku'>1"),
        ("一周" if race else "選手コメント", "半周"),
    ]:
        with pytest.raises(ValueError):
            parse_mikuni(doc.replace(a, b).encode(), DAY, 1, source)


@pytest.mark.parametrize("kind", ["motor", "boat"])
def test_roster(kind):
    start = date(2026, 3, 7)
    motor = kind == "motor"
    assert equipment_urls(start, 10, kind) == {
        "mikuni_" + kind: BASE + "datafile/" + ("" if motor else "?page=index_boat")
    }
    name = "モーター" if motor else "ボート"
    prefix = "<td></td>" * 2 if motor else ""
    cell = (
        "<td><a href='?page=index_motor_hist&motor_no=31'>31</a></td>"
        if motor
        else "<td class='boat_no'>31</td>"
    )
    doc = f"""<title>ボートレース三国 Official Site - {name}データ</title>現{name}の使用開始：2026年03月07日
    <div class='motor-tbl left'><table class='par-table01'><thead><tr>{prefix.replace("td", "th")}<th>{name}番号</th></tr></thead><tbody><tr>{prefix}{cell}</tr></tbody></table></div>"""
    assert parse_site_roster(doc.encode(), start, kind, 10) == [31]
    with pytest.raises(ValueError):
        parse_site_roster(doc.encode(), DAY, kind, 10)
