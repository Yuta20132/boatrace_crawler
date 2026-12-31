from datetime import date
from decimal import Decimal

import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.kojima import parse_kojima

DAY = date(2026, 12, 21)
PREV = date(2026, 12, 20)
BASE = "https://www.kojimaboat.jp/asp/"


def page(race: bool) -> str:
    if race:
        path = "st0201.htm"
        title = "オリジナル展示"
        cls = "table_yoso07"
        heads = "枠番 選手名登番/支部/年齢/体重 級別 体重 チルト 展示タイム オリジナル展示データ 調整 一周 まわり足 直線"
    else:
        path = "syusso0101.htm"
        title = "専属記者予想"
        cls = "table_yoso4"
        heads = "印 枠番 選手名登番/支部/年齢/体重 級別 モーター ボート モーター評価 選手コメント NO.2連率 出足 伸び足"
    html = (
        f"""<li class="active2"><a href="{BASE}kyogi/16/pc/{path}">{title}</a></li>
    <div id="advice">明日（12/21）の競技情報</div><table class="{cls}"><thead>"""
        + "".join(f"<th>{h}</th>" for h in heads.split())
        + "</thead><tbody>"
    )
    for i in range(6, 0, -1):
        entry = f'<td class="waku0{i}">{i}</td><td><ul><li><a href="?toban=401{i}">選手</a></li><li class="small">401{i}/山口/47/57kg</li></ul></td><td>A2</td>'
        if race:
            html += f"<tr>{entry}<td>57</td><td>0</td><td>6.74</td><td>36.75</td><td>未計測</td><td>0</td></tr><tr><td>1</td></tr>"
        else:
            html += f"""<tr><td class="yoso01"><div class="sirusi"></div></td>{entry}<td>4{i}<br><span>11.1</span></td><td>22</td>
            <td class="yoso02"><div class="sirusi"></div></td><td class="yoso03"><div class="sirusi"></div></td><td>足は普通</td></tr>"""
    html += "</tbody></table>"
    if race:
        html += '<iframe src="https://front.player.boatrace-cdn.jp/player/vod?stadium=16kojima&raceType=exhibition&raceDate=20261221&raceNumber=1"></iframe>'
    return html


def test_withdrawn_notice_row():
    # 2026-12-29 9R: 5号艇の調整行の直後に1セル「欠場」、6号艇の展示タイムは空。
    body = (
        page(True)
        .replace(
            '<tr><td class="waku06">6</td>',
            '<tr><td>欠場</td></tr><tr><td class="waku06">6</td>',
            1,
        )
        .replace(
            '<td class="waku06">6</td><td><ul><li><a href="?toban=4016">選手</a></li><li class="small">4016/山口/47/57kg</li></ul></td><td>A2</td><td>57</td><td>0</td><td>6.74</td><td>36.75</td><td>未計測</td><td>0</td>',
            '<td class="waku06">6</td><td><ul><li><a href="?toban=4016">選手</a></li><li class="small">4016/山口/47/57kg</li></ul></td><td>A2</td><td>57</td><td>0</td><td></td><td></td><td></td><td></td>',
            1,
        )
    )
    _, times, _ = parse_kojima(body.encode(), DAY, 1, "kojima_race", PREV)
    assert sorted(t.entry_number for t in times) == [1, 2, 3, 4, 5]
    broken = page(True).replace(
        '<tr><td class="waku06">6</td>',
        '<tr><td>不明</td></tr><tr><td class="waku06">6</td>',
        1,
    )
    with pytest.raises(ValueError, match="調整重量欄が不正です"):
        parse_kojima(broken.encode(), DAY, 1, "kojima_race", PREV)


def test_exhibition():
    assert stadium_url(DAY, 16, 1, "kojima_race") == BASE + "kyogi/16/pc/st0201.htm"
    body = page(True)
    _, times, _ = parse_kojima(body.encode(), DAY, 1, "kojima_race", PREV)
    first = times[0]
    assert (
        first.entry_number,
        first.racer_number,
        first.lap_time_sec,
        first.turn_time_sec,
        first.straight_time_sec,
    ) == (6, 4016, Decimal("36.75"), None, 0)
    blank = body.replace("36.75", "").replace(">0<", "><")
    assert parse_kojima(blank.encode(), DAY, 1, "kojima_race", PREV) == ([], [], [])


def test_comments_and_ratings():
    assert (
        stadium_url(DAY, 16, 1, "kojima_ratings") == BASE + "kyogi/16/pc/syusso0101.htm"
    )
    ratings, _, comments = parse_kojima(
        page(False).encode(), DAY, 1, "kojima_ratings", PREV
    )
    item = ratings[0]
    assert (
        item.entry_number,
        item.racer_number,
        item.motor_number,
        item.acceleration_rating,
        item.straight_rating,
    ) == (6, 4016, 46, "○", "△")
    assert (
        comments[0].racer_number,
        comments[0].body,
        comments[0].published_at_utc,
    ) == (4016, "足は普通", None)
    with pytest.raises(ValueError):
        parse_kojima(page(False).encode(), DAY, 1, "kojima_ratings", DAY)


@pytest.mark.parametrize(
    ("race", "old", "new"),
    [
        (True, "16kojima", "12suminoe"),
        (True, "raceNumber=1", "raceNumber=2"),
        (True, "20261221", "20261220"),
        (True, "一周", "半周"),
        (False, "12/21", "12/20"),
        (False, "yoso03", "yoso05"),
        (False, "syusso0101", "syusso0112"),
        (False, "4016/", "4015/"),
        (False, ">6<", ">5<"),
    ],
)
def test_bad_input(race, old, new):
    with pytest.raises(ValueError):
        parse_kojima(
            page(race).replace(old, new).encode(),
            DAY,
            1,
            "kojima_race" if race else "kojima_ratings",
            PREV,
        )


@pytest.mark.parametrize(
    ("kind", "start", "label"),
    [("motor", date(2026, 12, 10), "モーター"), ("boat", date(2026, 11, 16), "ボート")],
)
def test_roster(kind, start, label):
    assert equipment_urls(start, 16, kind) == {
        f"kojima_{kind}": BASE + f"htmlmade/kojima/{kind}/{kind}02.htm"
    }
    body = f"""<title>モーター＆ボート｜ボートレース児島オフィシャルウェブサイト</title>
    ◆{label}使用開始：{start:%Y/%m/%d}<table id="data02" class="data_list"><thead><th>{label}番号▼</th></thead>
    <tbody><tr><td class="col1">26</td></tr></tbody></table>""".encode()
    assert parse_site_roster(body, start, kind, 16) == [26]
    with pytest.raises(ValueError):
        parse_site_roster(body, DAY, kind, 16)


def test_static_url_not_backfilled():
    result = CliRunner().invoke(
        app,
        [
            "backfill-stadium",
            "--stadium",
            "16",
            "--start-date",
            "2026-12-19",
            "--end-date",
            "2026-12-19",
        ],
    )
    assert result.exit_code == 2 and "児島" in result.output
