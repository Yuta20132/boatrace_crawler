from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.tokuyama import parse_tokuyama

DAY = date(2026, 12, 17)


def race_page() -> str:
    rows = ""
    for n in range(6, 0, -1):
        rows += f"""<tr><th class="cel1 col{n}" rowspan="2"><img src="boat.png"></th>
        <td class="cel2" rowspan="2"><span class="kyu">401{n}</span></td>
        <td></td><td></td><td></td><td class="cel9">6.70</td>
        <td class="cel7">36.4{n}</td><td class="cel8">11.5{n}</td></tr><tr><td>20%</td></tr>"""
    return f"""<title>ボートレース徳山 展示情報</title>
    <a class="rbtn on" href="./?day=20261217&race=01"></a>
    <div class="currentRace"><p class="child">1</p></div>
    一周・まわり足タイムは BOATRACE徳山独自計測値です
    <table class="t_left"><thead><tr>
    <th>枠</th><th>選手情報級別／支部／出身地／年齢登録番号／選手名</th><th>体重</th><th>モーター</th>
    <th>チルト</th><th>展示</th><th>一周</th><th>まわり足</th></tr></thead><tbody>{rows}</tbody></table>"""


def rating_page() -> str:
    rows = ""
    for n in range(1, 7):
        rows += f"""<tr><td class="waku">{n}</td>
        <td class="col3"><span class="com-toban">A1/401{n}</span></td>
        <td class="col8"><a data-url="/modules/datafile/?page=index_motor_hist&motor_no=5{n}">5{n}</a></td>
        <td class="comment">足は普通{n}</td>
        <td class="col11">出足：<img src="/modules/yosou/images/ico-mark-01.png"></td></tr>
        <tr><td class="col11-2">伸足：<img src="/modules/yosou/images/ico-mark-02.png"></td></tr>
        <tr><td class="col11-3">回足：<img src="/modules/yosou/images/ico-mark-03.png"></td></tr>"""
    heads = "".join(
        f"<th>{h}</th>"
        for h in "印 枠 級別/登録番号選手名支部/出身地/年齢 FL 平均ST 全国 当地 モーター ボート 選手コメント モーター評価 早見 勝率2連対率 No2連対率".split()
    )
    return f"""<title>BOAT RACE 徳山</title>
    <script>$(".tab_race").html("<li class=\\"js-race-num com-tab-list done current\\" race=\\"1\\">1R</li>");</script>
    2026年12月17日の潮見 ※モーター評価は◎,○,△の順番となります。
    <table class="c_table syussou"><thead><tr>{heads}</tr></thead><tbody>{rows}</tbody></table>"""


def test_exhibition():
    assert stadium_url(DAY, 18, 1, "tokuyama_race").endswith("day=20261217&race=01")
    _, times, _ = parse_tokuyama(race_page().encode(), DAY, 1, "tokuyama_race")
    first = times[-1]
    assert (
        first.entry_number,
        first.racer_number,
        first.lap_time_sec,
        first.turn_time_sec,
        first.straight_time_sec,
    ) == (
        1,
        4011,
        Decimal("36.41"),
        Decimal("11.51"),
        None,
    )


def test_ratings():
    ratings, _, comments = parse_tokuyama(
        rating_page().encode(), DAY, 1, "tokuyama_ratings"
    )
    item = ratings[0]
    assert (
        item.entry_number,
        item.motor_number,
        item.acceleration_rating,
        item.straight_rating,
        item.turn_rating,
        comments[0].body,
        comments[0].published_at_utc,
    ) == (1, 51, "◎", "○", "△", "足は普通1", None)


@pytest.mark.parametrize(
    ("page", "old", "new"),
    [
        ("tokuyama_race", "20261217", "20261216"),
        ("tokuyama_race", "race=01", "race=02"),
        ("tokuyama_race", "まわり足", "直線"),
        ("tokuyama_race", "4011", "401"),
        ("tokuyama_ratings", "12月17日", "12月16日"),
        ("tokuyama_ratings", 'race=\\"1\\"', 'race=\\"2\\"'),
        ("tokuyama_ratings", "ico-mark-01", "ico-mark-04"),
        ("tokuyama_ratings", "motor_no=51", "motor_no=52"),
    ],
)
def test_bad(page, old, new):
    body = race_page() if page == "tokuyama_race" else rating_page()
    with pytest.raises(ValueError):
        parse_tokuyama(body.replace(old, new).encode(), DAY, 1, page)


def test_unpublished():
    empty = """<title>ボートレース徳山 展示情報</title>
    <a class="rbtn on" href="./?day=20261217&race=01"></a>
    <div class="currentRace"><p class="child">1</p></div>
    一周・まわり足タイムは BOATRACE徳山独自計測値です 表示するデータがありません"""
    assert parse_tokuyama(empty.encode(), DAY, 1, "tokuyama_race") == ([], [], [])
    assert parse_tokuyama(
        "<title>BOAT RACE 徳山</title>次節開催までしばらくお待ちください".encode(),
        DAY,
        1,
        "tokuyama_ratings",
    ) == ([], [], [])


@pytest.mark.parametrize(
    ("kind", "start", "title"),
    [
        ("motor", date(2026, 4, 20), "モーターデータ"),
        ("boat", date(2026, 11, 15), "ボートデータ"),
    ],
)
def test_roster(kind, start, title):
    label = "モーター" if kind == "motor" else "ボート"
    assert equipment_urls(start, 18, kind)[f"tokuyama_{kind}"].startswith(
        "https://www.boatrace-tokuyama.jp/modules/datafile/"
    )
    cell = (
        '<a href="./?page=index_motor_hist&motor_no=33">33</a>'
        if kind == "motor"
        else "33"
    )
    cls = "" if kind == "motor" else ' class="boat_no"'
    body = f"""<title>ボートレース徳山 Official Site - {title}</title>
    ※現{label}の使用開始：{start:%Y年%m月%d日}
    <table class="c_table u-mt_25"><thead><tr><th>{label}番号</th></tr></thead>
    <tbody><tr><td{cls}>{cell}</td></tr></tbody></table>""".encode()
    assert parse_site_roster(body, start, kind, 18) == [33]
    with pytest.raises(ValueError):
        parse_site_roster(body, DAY, kind, 18)


@pytest.mark.parametrize(
    ("day", "label"),
    [
        (date(2027, 1, 2), "2027年01月02日"),
        (date(2027, 9, 15), "2027年09月15日"),
        (date(2027, 10, 5), "2027年10月05日"),
    ],
)
def test_ratings_zero_padded_date(day, label):
    body = rating_page().replace("2026年12月17日", label).encode()
    ratings, _, comments = parse_tokuyama(body, day, 1, "tokuyama_ratings")
    assert (len(ratings), len(comments)) == (6, 6)


@pytest.mark.parametrize(
    "label", ["2027年01月01日", "2027年02月02日", "2026年01月02日"]
)
def test_ratings_zero_padded_date_mismatch(label):
    body = rating_page().replace("2026年12月17日", label).encode()
    with pytest.raises(ValueError, match="徳山の開催日"):
        parse_tokuyama(body, date(2027, 1, 2), 1, "tokuyama_ratings")
