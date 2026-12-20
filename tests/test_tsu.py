from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.tsu import parse_tsu

DAY = date(2026, 12, 19)
BASE = "https://www.boatrace-tsu.com/modules/"
HISTORY = "<table class='tbl_history'><tbody><tr><td>過去</td></tr></tbody></table>"


def html(page, empty=False):
    kind, title, cls, header = {
        "race": (
            1,
            "オリジナル展示",
            "oriten",
            "枠 選手名登番/支部/年齢/級 体重 チルト 展示タイム 一周 まわり足 直線 調整",
        ),
        "comments": (
            1,
            "選手コメント",
            "comment",
            "枠 選手名登番/支部/年齢/級 選手コメント 過去コメント",
        ),
        "ratings": (
            0,
            "出走表",
            "syussou",
            "印 枠 選手名登番/支部/年齢/級 FL 平均ST 全国 当地 モーター ボート 早見 勝率2連率 NO.2連率 出足 伸足 NO.2連率",
        ),
    }[page]
    head = "".join(f"<th>{s}</th>" for s in header.split())
    rows = ""
    for i in (2, 1, 3, 4, 5, 6):
        row = f"<td class='waku'>{i}</td><td><li class='com-subinfo'>{4000 + i}/三重/35/A1</li></td>"
        if page == "race":
            row += "<td>52</td><td>0</td><td>6.68</td>"
            if not empty:
                row += "<td>36.94</td><td>4.23</td><td>8.43</td>"
            elif i == 2:
                row += "<td class='notice' colspan='3' rowspan='12'>表示するデータが<br>ありません</td>"
            row += "</tr><tr><td></td>"
        elif page == "comments":
            row += f"<td><span class='z_comment'>{'' if empty else '普通'}</span></td><td>{HISTORY}</td>"
        else:
            number = (
                "<span>35</span>"
                if i == 2
                else f"<a class='mb_link'>{10 + i}</a><div>{HISTORY}</div>"
            )
            row = (
                "<td></td>"
                + row
                + "<td></td>" * 4
                + f"<td><div class='motor_history'>{number}</div>0.0</td>"
            )
            for n in (i % 4 + 1, 2):
                img = (
                    ""
                    if empty
                    else f"<img src='/cdn/pc/images/yosou/ico_mark0{n}.png'>"
                )
                row += f"<td>{img}</td>"
            row += "<td></td>" * 2
        rows += f"<tr>{row}</tr>"
    return f"""<title>BOAT RACE 津</title>
    <li class='selected' data-kind='{kind}'><a data-kind='{kind}' data-day='20261219' data-race='12'>{title}</a></li>
    <table class='{cls}'><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"""


@pytest.mark.parametrize(
    "page,group,kind",
    [
        ("race", "tenji", "&kind=1"),
        ("ratings", "syussou", ""),
        ("comments", "syussou", "&kind=1"),
    ],
)
def test_pages(page, group, kind):
    source = STADIUM_PAGES[9][page]
    assert (
        stadium_url(DAY, 9, 12, source)
        == BASE + f"yosou/group-{group}.php?day=20261219&race=12{kind}&if=1"
    )
    assert parse_tsu(html(page, True).encode(), DAY, 12, source) == ([], [], [])
    ratings, times, comments = parse_tsu(html(page).encode(), DAY, 12, source)
    rows = ratings or times or comments
    assert [(r.entry_number, r.racer_number) for r in rows] == [
        (n, 4000 + n) for n in (2, 1, 3, 4, 5, 6)
    ]
    if page == "race":
        assert (
            times[0].lap_time_sec,
            times[0].turn_time_sec,
            times[0].straight_time_sec,
        ) == tuple(map(Decimal, ["36.94", "4.23", "8.43"]))
    elif page == "ratings":
        assert [r.motor_number for r in ratings[:2]] == [35, 11]
        assert [r.acceleration_rating for r in ratings[:4]] == list("△○×◎")
        assert all(r.straight_rating == "○" and r.motor_rating is None for r in ratings)
    else:
        assert all(c.body == "普通" and c.published_at_utc is None for c in comments)


@pytest.mark.parametrize(
    "old,new",
    [
        ("津", "蒲郡"),
        ("20261219", "20261220"),
        ("race='12'", "race='1'"),
        ("伸足", "回足"),
        ("mark02", "mark05"),
        ("4002", "4001"),
        ("waku'>2", "waku'>1"),
        ("出走表", "選手コメント"),
    ],
)
def test_wrong_page_or_value(old, new):
    with pytest.raises(ValueError):
        parse_tsu(html("ratings").replace(old, new).encode(), DAY, 12, "tsu_ratings")


@pytest.mark.parametrize(
    "kind,label,suffix",
    [("motor", "モーター", "motorrank"), ("boat", "ボート", "boat")],
)
def test_roster(kind, label, suffix):
    start = date(2026, 12, 10)
    assert equipment_urls(start, 9, kind) == {
        "tsu_" + kind: BASE + "datafile/?page=index_" + suffix
    }
    prefix = "<td></td>" * 2 if kind == "motor" else ""
    doc = f"""<title>ボートレース津オフィシャルサイト｜{label}データ</title>
    現{label}の使用開始：2026年12月10日
    <div class="right motor-tbl"><table class="par-table01">
    <thead><tr>{prefix.replace("td", "th")}<th>{label}番号</th></tr></thead>
    <tbody><tr>{prefix}<td><div class="history_modal"><a href="#">35</a>
    <h5 class="ttl_history">35番{label}の節間成績</h5>{HISTORY}</div></td></tr>
    <tr>{prefix}<td><div class="history_modal">11</div></td></tr></tbody></table></div>"""
    assert parse_site_roster(doc.encode(), start, kind, 9) == [11, 35]
    for bad in (
        doc.replace("10日", "11日"),
        doc.replace("35番", "36番"),
        doc.replace(">11<", ">35<"),
    ):
        with pytest.raises(ValueError):
            parse_site_roster(bad.encode(), start, kind, 9)
