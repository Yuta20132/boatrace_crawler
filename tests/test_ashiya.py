from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.ashiya import parse_ashiya
from boatrace_crawler.parsers.equipment import parse_site_roster

DAY = date(2026, 12, 19)
BASE = "https://www.boatrace-ashiya.com/modules/"


def html(page: str) -> str:
    kind, title, css, headers, sub = {
        "race": (
            2,
            "オリジナル展示データ",
            "oriten",
            "枠 級別 登番選手名支部/出身地/年齢 体重 チルト 展示 一周 まわり足 直線 調整",
            1,
        ),
        "ratings": (
            1,
            "モーター履歴",
            "motor_history",
            "枠 級別 登番選手名支部/出身地/年齢 No 1着 2着 3着 平均展示タイム 前節評価 使用選手 節間成績 出走 優出 優勝 短評",
            4,
        ),
        "comments": (
            0,
            "出走表",
            "syussou",
            "印 枠 級別 登番選手名支部/出身地/年齢 FL 平均ST 全国 当地 モーター 選手コメント 早見 勝率2連対率 No.2連対率",
            3,
        ),
    }[page]
    group = "cyokuzen" if kind == 2 else "syussou"
    url = f"/modules/yosou/group-{group}.php?day=20261219&race=1&if=1&kind={kind}"
    doc = f'<title>BOAT RACE 芦屋</title><li class="selected" data-kind="{kind}"><a href="{url}">{title}</a></li><table class="{css}"><thead><tr>'
    doc += "".join(f"<th>{h}</th>" for h in headers.split()) + "</tr></thead><tbody>"
    for lane in (2, 1, 3, 4, 5, 6):
        racer = 4000 + lane
        doc += "<tr>" + ("<td>印</td>" if kind == 0 else "")
        doc += f'<td class="waku">{lane}</td><td>A1</td><td><span class="com-toban">{racer}</span><span class="com-rname"><a href="?toban={racer}">選手</a></span></td>'
        values = {
            2: "52 -0.5 6.70 35.54 - 7.55",
            1: "40 17 23 29 6.81 Ｃ 前節選手 ５３",
            0: "- .16 5.01 4.90 40 普通 12",
        }[kind]
        doc += (
            "".join(f"<td>{v}</td>" for v in values.split())
            + "</tr><tr>"
            + "<td>短評</td>" * sub
            + "</tr>"
        )
    return doc + "</tbody></table>"


def test_pages():
    assert [stadium_url(DAY, 21, 1, p) for p in STADIUM_PAGES[21].values()] == [
        BASE + "yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1",
        BASE + "yosou/group-syussou.php?day=20261219&race=1&kind=1&if=1",
        BASE + "yosou/group-syussou.php?day=20261219&race=1&if=1",
    ]
    _, ex, _ = parse_ashiya(html("race").encode(), DAY, 1, "ashiya_race")
    assert len(ex) == 6
    e = ex[0]
    assert (
        e.entry_number,
        e.racer_number,
        e.lap_time_sec,
        e.turn_time_sec,
        e.straight_time_sec,
    ) == (2, 4002, Decimal("35.54"), None, Decimal("7.55"))
    ratings, _, comments = parse_ashiya(
        html("ratings").encode(), DAY, 1, "ashiya_ratings"
    )
    assert len(ratings) == 6 and not comments
    assert (
        ratings[0].motor_number,
        ratings[0].motor_rating,
        ratings[0].turn_rating,
    ) == (40, "Ｃ", None)
    _, _, comments = parse_ashiya(html("comments").encode(), DAY, 1, "ashiya_comments")
    assert len(comments) == 6
    c = comments[0]
    assert (
        c.entry_number,
        c.racer_number,
        c.body,
        c.comment_type,
        c.published_at_utc,
    ) == (2, 4002, "普通", "before_race", None)


@pytest.mark.parametrize(
    "old,new",
    [
        ("芦屋", "若松"),
        ("20261219", "20261218"),
        ("race=1", "race=2"),
        ("kind=2", "kind=0"),
        ("一周", "半周"),
        ("35.54", "不明"),
        ('waku">2', 'waku">1'),
        ("toban=4002", "toban=4001"),
    ],
)
def test_invalid(old, new):
    with pytest.raises(ValueError):
        parse_ashiya(html("race").replace(old, new).encode(), DAY, 1, "ashiya_race")


@pytest.mark.parametrize("page", ["race", "ratings", "comments"])
def test_empty(page):
    doc = (
        html(page)
        .replace("35.54", "")
        .replace("7.55", "-")
        .replace("Ｃ", "")
        .replace("普通", "")
    )
    assert parse_ashiya(doc.encode(), DAY, 1, "ashiya_" + page) == ([], [], [])


@pytest.mark.parametrize("kind", ["motor", "boat"])
def test_roster(kind):
    start = date(2026, 4, 16)
    motor = kind == "motor"
    label, title = ("モーター", "モーター台帳") if motor else ("ボート", "ボートデータ")
    prefix = "<td></td>" * 2 if motor else ""
    cell = (
        '<td><a href="?page=index_motor_histdtl&motor_no=8&select=25">8</a></td>'
        if motor
        else '<td class="boat_no">8</td>'
    )
    doc = f"""<title>ボートレース芦屋 Official Site - {title}</title>現{label}の使用開始：2026年04月16日
    <div class="left motor-tbl"><table class="par-table01"><thead><tr>{prefix.replace("td", "th")}<th>{label}番号</th></tr></thead>
    <tbody><tr>{prefix}{cell}</tr></tbody></table></div>"""
    assert equipment_urls(start, 21, kind) == {
        "ashiya_" + kind: BASE + "datafile/" + ("" if motor else "?page=index_boat")
    }
    assert parse_site_roster(doc.encode(), start, kind, 21) == [8]
    for bad in (
        doc.replace("16日", "17日"),
        doc.replace("motor_no=8", "motor_no=7").replace("boat_no", "wrong"),
    ):
        with pytest.raises(ValueError):
            parse_site_roster(bad.encode(), start, kind, 21)
