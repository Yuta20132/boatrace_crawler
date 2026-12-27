from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.fukuoka import parse_fukuoka

DAY = date(2026, 12, 18)


def tabs() -> str:
    return """<link href="/themes/fukuoka/css/common22.css">
    <script>$(".tab_nthday").html("<li class=\\"tab_nthday_item done current\\" day=\\"20261218\\"></li>");
    $(".tab_race").html("<li class=\\"tab_race_item done current\\" race=\\"1\\"></li>");</script>"""


def race_page() -> str:
    rows = ""
    for n in range(1, 7):
        rows += f"""<tr><td class="col1">{n}</td><td><ul><li class="com-subinfo">A1/支部</li>
        <li class="com-rname">選手</li><li class="com-subinfo">401{n}/支部/30</li></ul></td>
        <td></td><td></td><td></td><td>6.70</td><td>36.4{n}</td><td>5.5{n}</td><td>7.0{n}</td><td>3</td></tr>"""
    return f"""{tabs()}一周・まわり足・直線タイムは、BOATRACE 福岡独自計測値です。
    <table class="com-yosou-table tenji">
    <tr><th>艇番</th><th>級別/支部レーサー名登録番号/出身地/年齢</th><th>体重</th><th>調整体重</th>
    <th>チルト</th><th>展示タイム</th><th>オリジナル展示データ</th><th>展示評価</th></tr>
    <tr><th>一周</th><th>まわり足</th><th>直線</th></tr>{rows}</table>"""


def rating_page() -> str:
    rows = "<tr></tr><tr></tr>"
    for n in range(1, 7):
        rows += f"""<tr><td class="col2">{n}</td>
        <td class="col3"><ul><li class="com-subinfo">A1/支部</li><li class="com-subinfo">401{n}/支部/30</li></ul></td>
        <td class="col8">{50 + n}</td>
        <td class="col9"><img src="/modules/yosou/images/icon_race1.png"></td>
        <td class="col11"><img src="/modules/yosou/images/icon_race2.png"></td>
        <td class="col10"><img src="/modules/yosou/images/icon_race3.png"></td></tr>
        <tr></tr><tr><td class="comment"><dl><dt class="box">選手コメント：</dt><dd class="box">順調{n}</dd></dl></td></tr>"""
    return f"""{tabs()}<table class="com-yosou-table syussou">{rows}</table>"""


def test_exhibition():
    assert "tenji_info.php?day=20261218&race=1" in stadium_url(
        DAY, 22, 1, "fukuoka_race"
    )
    _, times, _ = parse_fukuoka(race_page().encode(), DAY, 1, "fukuoka_race")
    first = times[0]
    assert (
        first.entry_number,
        first.racer_number,
        first.lap_time_sec,
        first.straight_time_sec,
        first.exhibition_rating,
    ) == (1, 4011, Decimal("36.41"), Decimal("7.01"), None)


def test_ratings():
    ratings, _, comments = parse_fukuoka(
        rating_page().encode(), DAY, 1, "fukuoka_ratings"
    )
    assert (
        ratings[0].acceleration_rating,
        ratings[0].turn_rating,
        ratings[0].straight_rating,
        comments[0].body,
    ) == ("◎", "○", "△", "順調1")


@pytest.mark.parametrize(
    ("page", "old", "new"),
    [
        ("fukuoka_race", "20261218", "20261217"),
        ("fukuoka_race", 'race=\\"1\\"', 'race=\\"2\\"'),
        ("fukuoka_race", "common22.css", "common18.css"),
        ("fukuoka_race", "直線", "半周"),
        ("fukuoka_ratings", "icon_race1.png", "icon_race9.png"),
        ("fukuoka_ratings", "選手コメント：", "記者："),
        ("fukuoka_ratings", ">51<", ">0<"),
    ],
)
def test_bad(page, old, new):
    body = race_page() if page == "fukuoka_race" else rating_page()
    with pytest.raises(ValueError):
        parse_fukuoka(body.replace(old, new).encode(), DAY, 1, page)


@pytest.mark.parametrize("page", ["fukuoka_race", "fukuoka_ratings"])
@pytest.mark.parametrize("state", ["done", "not-yet"])
def test_live_race_tab(page, state):
    body = race_page() if page == "fukuoka_race" else rating_page()
    body = body.replace("tab_race_item done", f"tab_race_item {state}")
    ratings, times, _ = parse_fukuoka(body.encode(), DAY, 1, page)
    assert len(ratings or times) == 6
    for old, new in [
        ("common22.css", "common18.css"),
        ("20261218", "20261217"),
        ('race=\\"1\\"', 'race=\\"2\\"'),
        (f"tab_race_item {state} current", f"tab_race_item {state}"),
        (f"tab_race_item {state} current", "tab_race_item other current"),
    ]:
        with pytest.raises(ValueError, match="不一致"):
            parse_fukuoka(body.replace(old, new).encode(), DAY, 1, page)


def test_live_day_tab():
    body = race_page().replace("tab_nthday_item done", "tab_nthday_item not-yet")
    assert len(parse_fukuoka(body.encode(), DAY, 1, "fukuoka_race")[1]) == 6
    with pytest.raises(ValueError, match="不一致"):
        parse_fukuoka(body.encode(), date(2026, 12, 19), 1, "fukuoka_race")


def test_unpublished():
    assert parse_fukuoka(
        "次節開催までしばらくお待ちください".encode(), DAY, 1, "fukuoka_race"
    ) == ([], [], [])


def test_roster():
    start = date(2026, 2, 18)
    assert equipment_urls(start, 22, "boat") == {
        "fukuoka_boat": "https://www.boatrace-fukuoka.com/modules/datafile/?page=index_boat"
    }
    with pytest.raises(ValueError):
        equipment_urls(start, 22, "motor")
    body = """<title>ボートレース福岡 Official Site - ボート成績</title>
    ※現ボートの使用開始：2026年2月18日
    <table class="table"><tr><th>ボート番号</th></tr>
    <tr><td class="col1"><a href="./?page=index_boat_hist&boat_no=173">173</a></td></tr></table>""".encode()
    assert parse_site_roster(body, start, "boat", 22) == [173]
    with pytest.raises(ValueError):
        parse_site_roster(body, DAY, "boat", 22)
