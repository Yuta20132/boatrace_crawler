from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.gamagori import (
    parse_daily_comments,
    parse_motor_marks,
    parse_times,
)

DAY = date(2026, 12, 19)
START = date(2026, 8, 11)


def exhibition():
    headers = "予想 枠番 選手名登番（期）支部/年齢 級別 モーター素性(10段階) 出足 伸び 回り足 展示タイム 一周 まわり足 直線"
    head = "".join(f"<th>{v}</th>" for v in headers.replace("/", "／").split()).replace(
        "／", " / "
    )
    rows = "".join(
        f"""<tr><td></td><td class="waku">{n}</td>
    <td><div class="name"><a onclick="parent.funcFancyClick('a#sensyu2026121901{n:02d}');"></a></div>
    <div class="number">{4000 + n}（82期）</div></td>{"<td></td>" * 5}
    <td>6.70</td><td>36.39</td><td>─</td><td>6.21</td></tr>"""
        for n in range(6, 0, -1)
    )
    return f'<title>オリジナル展示｜BOAT RACE 蒲郡オフィシャルサイト</title><table class="ta_kyogi"><tr>{head}</tr>{rows}</table>'


def test_times():
    assert stadium_url(DAY, 7, 1, "gamagori_race").endswith(
        "/time/time202612190701.htm"
    )
    e = parse_times(exhibition().encode(), DAY, 1)[0]
    assert (
        e.entry_number,
        e.racer_number,
        e.lap_time_sec,
        e.turn_time_sec,
        e.straight_time_sec,
    ) == (6, 4006, Decimal("36.39"), None, Decimal("6.21"))
    empty = exhibition().replace("36.39", "―").replace("6.21", "―")
    assert parse_times(empty.encode(), DAY, 1) == []


@pytest.mark.parametrize(
    "old,new",
    [
        ("蒲郡", "大村"),
        ("20261219", "20261218"),
        ("190106", "190206"),
        ("一周", "半周"),
        ("4006", "4005"),
        ("36.39", "不正"),
        ('waku">6', 'waku">5'),
    ],
)
def test_wrong_table(old, new):
    with pytest.raises(ValueError):
        parse_times(exhibition().replace(old, new).encode(), DAY, 1)


def test_marks():
    assert stadium_url(DAY, 7, None, "gamagori_ratings").endswith(
        "/js/motor2026121907.js"
    )
    script = """function funcSujo(argMotor){
    if(strMotor === "65"){strSujo = "0"}
    else if(strMotor === "23"){strSujo = "10"}
    else if(strMotor === "08"){strSujo = "新"}
    return strSujo;}
    function funcHyoka(argMotor){
    if(strMotor === "65"){strHyoka = "123"}
    else if(strMotor === "13"){strHyoka = "450"}
    return strHyoka;}"""
    assert parse_motor_marks(script.encode()) == {
        65: ("10", "◎", "○", "△"),
        8: ("新", None, None, None),
        13: (None, "★", "×", None),
    }
    for bad in (
        script.replace("123", "612"),
        script.replace('23"', '65"'),
        script.replace("strSujo =", "other ="),
    ):
        with pytest.raises(ValueError):
            parse_motor_marks(bad.encode())


def test_comments():
    assert stadium_url(DAY, 7, None, "gamagori_comments").endswith(
        "/js/comment2026121907.js"
    )
    with pytest.raises(ValueError):
        stadium_url(DAY, 7, 1, "gamagori_comments")
    first = """function funcToDayComment(argTouban){
    if(strTouban === '3957'){strComment = '普通。';}
    else if(strTouban === '4000'){strComment = '';}
    return strComment;}"""
    assert len(parse_daily_comments(first.encode())) == 1
    both = first.replace("ToDay", "Before").replace("普通", "良い") + first
    comments = parse_daily_comments(both.encode())
    assert [
        (c.racer_number, c.comment_type, c.body, c.published_at_utc, c.entry_number)
        for c in comments
    ] == [
        (3957, "previous_day", "良い。", None, None),
        (3957, "same_day", "普通。", None, None),
    ]
    with pytest.raises(ValueError):
        parse_daily_comments(b"<html/>")


@pytest.mark.parametrize("kind", ["motor", "boat"])
def test_roster(kind):
    assert equipment_urls(START, 7, kind)["gamagori_" + kind].endswith(
        f"/01history_{kind}0703.htm"
    )
    doc = f"""<title>モーター・ボート履歴｜BOAT RACE蒲郡オフィシャルサイト</title>
    <p class="syukei">データ集計： 2026/8/11～12/16</p>
    <table class="ta_rank"><tr><th>順位</th><th>No.</th></tr><tr></tr>
    <tr><td class="NO"><a href="/{kind}_result/{kind}_result2026121707031.htm?type=1">31</a></td></tr></table>"""
    assert parse_site_roster(doc.encode(), START, kind, 7) == [31]
    for bad in (
        doc.replace("031", "032"),
        doc.replace("8/11", "8/12"),
        doc.replace(kind, "other"),
    ):
        with pytest.raises(ValueError):
            parse_site_roster(bad.encode(), START, kind, 7)
