from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.karatsu import parse_karatsu

DAY = date(2026, 12, 12)
BASE = "https://www.boatrace-karatsu.jp/modules/"


@pytest.mark.parametrize(
    "page,kind,title,css,header",
    [
        (
            "race",
            2,
            "展示タイム",
            "cyokuzen",
            "枠 選手 体重 調整 チルト 展示 オリジナル展示データ 展示評価 一周 まわり足 直線",
        ),
        (
            "ratings",
            0,
            "出走表・前日予想",
            "syussou",
            "印 枠 選手 FL 平均ST 全国 当地 モーター ボート モーター評価 選手コメント 早見 勝率/2連対率 No/2連対率",
        ),
        (
            "comments",
            3,
            "選手コメント",
            "normal",
            "枠 選手 選手コメント（前日/直前） 履歴",
        ),
    ],
)
def test_karatsu(page, kind, title, css, header):
    source = STADIUM_PAGES[23][page]
    group = "syussou" if not kind else "cyokuzen"
    path = f"yosou/group-{group}.php?day=20261212&race=1&if=1&kind={kind}"
    assert stadium_url(DAY, 23, 1, source) == BASE + path
    headings = "".join(f"<th>{h}</th>" for h in header.split()).replace(
        ">選手<", ">登番選手名級別 / 支部 / 年齢<"
    )
    doc = f"""<title>BOAT RACE からつ</title><li class="current" data-kind="{kind}"><a href="/modules/{path}">{title}</a></li>
    展示評価は5段階評価<table class="com-table01 {css}"><thead><tr>{headings}</tr></thead><tbody>"""
    for n in (2, 1, 3, 4, 5, 6):
        row = f"""<td class="waku">{n}</td><td><span class="com-toban">400{n}</span><span class="com-rname"><a href="?toban=400{n}">選手</a></span></td>"""
        if kind == 2:
            row += (
                "<td></td>" * 3
                + "<td>6.63</td><td>36.43</td><td>5.20</td><td>7.66</td><td>5</td>"
            )
            invalid = ("5段階", "7段階")
        elif kind == 3:
            row += "<td class='zComment'>前</td><td><table><tr><td>過去</td></tr></table></td></tr><tr><td class='cComment'>直</td>"
            invalid = ("zComment", "cComment")
        else:
            row = (
                "<td></td>"
                + row
                + "<td></td>" * 4
                + f"""<td><a data-url='?page=index_motor_hist&motor_no=5{n}'>5{n}</a></td><td></td>
            <td>出足：<span class="deashi"><img src="/modules/yosou/images/ico-mark-02.svg"></span>
            伸び足：<span class="nobiashi"><img src="/modules/yosou/images/ico-mark-01.svg">素性：<span class="sujyo">Ａ</span></span></td>
            <td></td><td></td></tr><tr>"""
                + "<td></td>" * 4
            )
            invalid = ("02.svg", "05.svg")
        doc += f"<tr>{row}</tr>"
    doc += "</tbody></table>"
    ratings, times, comments = parse_karatsu(doc.encode(), DAY, 1, source)
    assert [
        (r.entry_number, r.racer_number) for r in (times or ratings or comments[::2])
    ] == [(n, 4000 + n) for n in (2, 1, 3, 4, 5, 6)]
    if times:
        t = times[0]
        assert (
            t.lap_time_sec,
            t.turn_time_sec,
            t.straight_time_sec,
            t.exhibition_rating,
            t.rating_max,
        ) == (Decimal("36.43"), Decimal("5.20"), Decimal("7.66"), 5, 5)
    if ratings:
        missing = doc.replace(
            "<a data-url='?page=index_motor_hist&motor_no=52'>52</a>", ""
        )
        with pytest.raises(ValueError):
            parse_karatsu(missing.encode(), DAY, 1, source)
        missed = missing.replace(
            "<tr><td></td>", "<tr><td class='state-missed'></td>", 1
        ).replace("選手</a>", "選手</a>欠場", 1)
        assert [
            r.entry_number for r in parse_karatsu(missed.encode(), DAY, 1, source)[0]
        ] == [1, 3, 4, 5, 6]
        r = ratings[0]
        assert (
            r.motor_number,
            r.acceleration_rating,
            r.straight_rating,
            r.motor_rating,
        ) == (52, "○", "◎", "Ａ")
    if comments:
        assert [(c.body, c.comment_type) for c in comments] == [
            ("前", "previous_day"),
            ("直", "update"),
        ] * 6
    for a, b in [
        invalid,
        ("からつ", "津"),
        ("20261212", "20261213"),
        ("race=1", "race=2"),
        ("4001", "4002"),
        ("枠", "順"),
    ]:
        with pytest.raises(ValueError):
            parse_karatsu(doc.replace(a, b).encode(), DAY, 1, source)
    assert parse_karatsu(
        (doc.split("<table")[0] + "更新までしばらくお待ちください").encode(),
        DAY,
        1,
        source,
    ) == ([], [], [])


@pytest.mark.parametrize(
    "kind,label,day",
    [("motor", "モーター", date(2026, 9, 16)), ("boat", "ボート", date(2026, 3, 17))],
)
def test_roster(kind, label, day):
    motor = kind == "motor"
    assert equipment_urls(day, 23, kind) == {
        f"karatsu_{kind}": BASE + "datafile/" + ("" if motor else "?page=index_boat")
    }
    cell = "<a href='?page=index_motor_hist&motor_no=46'>46</a>" if motor else "46"
    doc = f"""<title>ボートレースからつ Official Site - {label}データ</title>
    現{label}の使用開始{":" if motor else "："}2026年{day.month}月{day.day}日
    <table class='com-table01 normal'><thead><tr><th>{label}番号</th></tr></thead><tbody><tr><td>{cell}</td></tr></tbody></table>"""
    assert parse_site_roster(doc.encode(), day, kind, 23) == [46]
    with pytest.raises(ValueError):
        parse_site_roster(doc.encode(), DAY, kind, 23)
