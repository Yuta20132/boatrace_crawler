from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.wakamatsu import parse_wakamatsu

DAY = date(2026, 12, 12)


def html(race: bool) -> str:
    kind, title, headers = (
        (
            2,
            "オリジナル展示データ",
            "枠 登録番号 体重 チルト 展示タイム 一周 まわり足 直線 調整",
        )
        if race
        else (
            0,
            "選手成績",
            "記者印 JLC印 枠 登録番号 FL 平均ST 全国 当地 モーター ボート 選手コメント モーター評価 早見",
        )
    )
    doc = f"""<title>BOAT RACE 若松</title><li class="selected" data-kind="{kind}"><a data-day="20261212" data-race="1">{title}</a></li>
    <div class="category-oriten"><table class="syussou"><thead><tr>"""
    doc += "".join(f"<th>{h}</th>" for h in headers.split()) + "</tr></thead>"
    if race:
        doc += "<tbody>"
    for n in (2, 1, 3, 4, 5, 6):
        racer = f"""<td class="waku">{n}</td><td><li class="com-toban"><span>B1</span>400{n}</li><li class="com-rname"><a href="?toban=400{n}">選手</a></li></td>"""
        if race:
            doc += f"<tr>{racer}<td>52</td><td>0</td><td>6.86</td><td>37.00</td><td>未計測</td><td>6.02</td></tr><tr><td></td></tr>"
        else:
            doc += f"""<tbody><tr><td></td><td></td>{racer}<td></td><td></td><td></td><td></td>
            <td><a data-url="https://info.wmb.jp/pc/motor.php?no=0{n}">{n}</a><br>13.3</td><td>22</td>
            <td><table class="comment-table01"><tbody><tr><td class="tag">前日</td><td class="comment">普通</td></tr>
            <tr><td class="tag"></td><td class="comment"></td></tr></tbody><tbody><tr><td>履歴</td></tr></tbody></table></td>
            <td class="col11">出足：○</td><td></td></tr><td class="col11">伸足：◎</td><tr><td class="col11">回足：</td></tr></tbody>"""
    return doc + ("</tbody>" if race else "") + "</table></div>"


def test_urls():
    base = "https://www.wmb.jp/modules/yosou/group-"
    assert [stadium_url(DAY, 20, 1, p) for p in STADIUM_PAGES[20].values()] == [
        base + "cyokuzen.php?day=20261212&race=1&kind=2&if=1",
        base + "syussou.php?day=20261212&race=1&if=1",
    ]
    with pytest.raises(ValueError):
        stadium_url(DAY, 19, 1, "wakamatsu_race")


def test_exhibitions():
    doc = html(True)
    _, rows, _ = parse_wakamatsu(doc.encode(), DAY, 1, "wakamatsu_race")
    r = rows[0]
    assert (
        r.entry_number,
        r.racer_number,
        r.lap_time_sec,
        r.turn_time_sec,
        r.straight_time_sec,
    ) == (2, 4002, Decimal("37"), None, Decimal("6.02"))
    empty = doc.replace("37.00", "-").replace("6.02", "")
    assert parse_wakamatsu(empty.encode(), DAY, 1, "wakamatsu_race") == ([], [], [])
    unpublished = doc.replace(
        "<td>6.86</td><td>37.00</td><td>未計測</td><td>6.02</td>",
        "<td>-.--</td>",
    ).replace(
        "<td>-.--</td>",
        "<td>-.--</td><td colspan='3'>表示するデータがありません</td>",
        1,
    )
    assert parse_wakamatsu(unpublished.encode(), DAY, 1, "wakamatsu_race") == (
        [],
        [],
        [],
    )
    partial = unpublished.replace("<td>-.--</td>", "<td>6.86</td>", 1)
    with pytest.raises(ValueError, match="列数または枠欄が不正です"):
        parse_wakamatsu(partial.encode(), DAY, 1, "wakamatsu_race")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("若松", "下関"),
        ("20261212", "20261213"),
        ('race="1"', 'race="2"'),
        ('waku">2', 'waku">1'),
        ("一周", "半周"),
        ("toban=4002", "toban=4001"),
        ("37.00", "不明"),
    ],
)
def test_invalid(old, new):
    with pytest.raises(ValueError):
        parse_wakamatsu(html(True).replace(old, new).encode(), DAY, 1, "wakamatsu_race")


def test_ratings_and_comments():
    doc = html(False)
    ratings, _, comments = parse_wakamatsu(doc.encode(), DAY, 1, "wakamatsu_ratings")
    assert len(ratings) == len(comments) == 6
    r = ratings[0]
    assert (
        r.motor_number,
        r.acceleration_rating,
        r.straight_rating,
        r.turn_rating,
    ) == (2, "○", "◎", None)
    assert (comments[0].entry_number, comments[0].body, comments[0].comment_type) == (
        2,
        "普通",
        "before_race",
    )
    for bad in [
        doc.replace("no=02", "no=03"),
        doc.replace("伸足", "回足"),
        doc.replace("前日", "不明"),
    ]:
        with pytest.raises(ValueError):
            parse_wakamatsu(bad.encode(), DAY, 1, "wakamatsu_ratings")


@pytest.mark.parametrize(
    ("kind", "label", "url"),
    [
        ("motor", "モーター", "https://info.wmb.jp/pc/motor.php?no=09"),
        ("boat", "ボート", "?page=index_boat_hist&amp;boat_no=09"),
    ],
)
def test_roster(kind, label, url):
    prefix = "<td></td>" * 2 if kind == "motor" else ""
    doc = f"""<title>ボートレース若松 公式サイト - {label}ランキング</title>現{label}の使用開始：2026年12月12日
    <div class="motor-tbl left"><table class="par-table01"><thead><tr>{prefix.replace("td", "th")}<th>{label}番号</th></tr></thead>
    <tbody><tr>{prefix}<td><a href="{url}">9</a></td></tr></tbody></table></div>"""
    assert equipment_urls(DAY, 20, kind)[f"wakamatsu_{kind}"].startswith(
        "https://www.wmb.jp/modules/datafile/"
    )
    assert parse_site_roster(doc.encode(), DAY, kind, 20) == [9]
    for bad in [doc.replace("12日", "11日"), doc.replace("no=09", "no=08")]:
        with pytest.raises(ValueError):
            parse_site_roster(bad.encode(), DAY, kind, 20)
