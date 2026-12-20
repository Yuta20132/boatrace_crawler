from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.naruto import parse_naruto

DAY = date(2026, 12, 19)
BASE = "https://www.n14.jp/modules/"


def page(key: str) -> str:
    kind, title, cls, heads = {
        "ratings": (
            0,
            "出走表",
            "syussou",
            "印 枠 級別/登録番号選手名支部/出身地/年齢 FL 平均ST 全国 当地 モーター ボート 選手コメント モーター評価 早見 勝率2連対率 No2連対率",
        ),
        "race": (
            2,
            "オリジナル展示データ",
            "oriten",
            "枠 級別/登録番号選手名支部/出身地/年齢 体重 チルト 各タイム 調整 展示 一周 まわり足 直線",
        ),
        "before": (
            0,
            "直前情報・予想",
            "group cyokuzen",
            "枠 級別/登録番号選手名支部/出身地/年齢 体重 調整 モーター チルト 前走成績 展示評価 No 2連対率 レース コース ST 着順 部品交換",
        ),
    }[key]
    html = (
        f"""<title>BOAT RACE 鳴門</title><li class="link selected" data-kind="{kind}"><a data-kind="{kind}" data-day="20261219" data-race="1">{title}</a></li>
    <table class="par-table01 {cls}"><thead>"""
        + "".join(f"<th>{h}</th>" for h in heads.split())
        + "</thead><tbody>"
    )
    for i in range(6, 0, -1):
        ident = f'<td class="waku">{i}</td><td><span class="com-toban">B1/416{i}</span></td>'
        sub = "<td></td>"
        if key == "ratings":
            cells = (
                "<td>△</td>"
                + ident
                + "<td></td>" * 4
                + f"""<td><a data-url="?page=index_motor_hist&motor_no=3{i}">3{i}</a></td>
            <td></td><td>出足がいい</td><td class="col11">出足：<img src="/cdn/pc/images/yosou/ico_3.png"></td><td></td>"""
            )
            sub = '<td class="col11">伸足：<img src="/cdn/pc/images/yosou/ico_4.png"></td>'
        elif key == "race":
            cells = (
                ident
                + "<td></td><td>0</td><td>6.74</td><td>36.53</td><td>-</td><td>0</td>"
            )
        else:
            cells = ident + "<td></td>" * 9 + "<td>B</td>"
        html += f"<tr>{cells}</tr><tr>{sub}</tr>"
    return html + "</tbody></table>"


def test_shared_source():
    ratings, _, comments = parse_naruto(
        page("ratings").encode(), DAY, 1, "naruto_ratings"
    )
    item = ratings[0]
    assert (
        item.entry_number,
        item.racer_number,
        item.motor_number,
        item.acceleration_rating,
        item.straight_rating,
    ) == (6, 4166, 36, "×", "△")
    assert (comments[0].body, comments[0].entry_number) == ("出足がいい", 6)
    assert (
        stadium_url(DAY, 14, 1, "naruto_ratings")
        == BASE + "yosou/group-syussou.php?day=20261219&race=1&if=1"
    )


def test_times():
    _, times, _ = parse_naruto(page("race").encode(), DAY, 1, "naruto_race")
    assert (
        times[0].lap_time_sec,
        times[0].turn_time_sec,
        times[0].straight_time_sec,
    ) == (Decimal("36.53"), None, 0)
    _, marks, _ = parse_naruto(page("before").encode(), DAY, 1, "naruto_before")
    assert marks[0].exhibition_rating_mark == "B"
    assert marks[0].lap_time_sec is None
    blank = (
        page("race").split("<table")[0].replace(" selected", "")
        + "次節開催までしばらくお待ちください"
    )
    assert parse_naruto(blank.encode(), DAY, 1, "naruto_race") == ([], [], [])


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("鳴門", "津"),
        ("20261219", "20261218"),
        ('data-race="1"', 'data-race="2"'),
        (">6<", ">5<"),
        ("ico_3", "ico_9"),
        ("出足：", "伸足："),
        ("motor_no=36", "motor_no=35"),
    ],
)
def test_bad_program(old, new):
    with pytest.raises(ValueError):
        parse_naruto(
            page("ratings").replace(old, new).encode(), DAY, 1, "naruto_ratings"
        )


@pytest.mark.parametrize("kind", ["motor", "boat"])
def test_roster(kind):
    start = date(2026, 4, 11)
    motor = kind == "motor"
    label = "モーター" if motor else "ボート"
    assert equipment_urls(start, 14, kind) == {
        f"naruto_{kind}": BASE + "datafile/" + ("" if motor else "?page=index_boat")
    }
    cell = (
        '<td><a href="?page=index_motor_hist&motor_no=82">82</a></td>'
        if motor
        else '<td class="boat_no">82</td>'
    )
    body = f"""<title>ボートレース鳴門 Official Site - {label}データ</title>
    現{label}の使用開始 : 2026/4/11
    <table class="par-table01 normal"><thead><th>{label}番号</th></thead><tbody><tr>{cell}</tr></tbody></table>""".encode()
    assert parse_site_roster(body, start, kind, 14) == [82]
    with pytest.raises(ValueError):
        parse_site_roster(body, DAY, kind, 14)
