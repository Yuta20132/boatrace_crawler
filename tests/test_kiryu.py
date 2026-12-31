from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_report_url, stadium_url
from boatrace_crawler.parsers.equipment_report import parse_kiryu_report
from boatrace_crawler.parsers.kiryu import parse_kiryu

TITLE = "<title>BOAT RACE 桐生 Official Site - データファイル</title>"
DAY = date(2026, 12, 2)


def test_notice():
    day = date(2026, 12, 21)
    doc = (
        TITLE
        + """<h1 class="ttl01__inner">モーターランキング</h1>
    <p>2026年12月21日より<br>新モーターを使用いたします。<br>モーターランキングの表示は<br>2026年12月25日からとなります。</p>"""
    )
    r = parse_kiryu_report(doc.encode(), "motor", day)
    assert (
        r.usage_start == day and r.ranking_from == date(2026, 12, 25) and not r.periods
    )
    with pytest.raises(ValueError):
        parse_kiryu_report(doc.encode(), "motor", DAY)
    with pytest.raises(ValueError):
        equipment_report_url(1, "ratings", day)


def test_boats():
    heads = "".join(
        f"<th>{x}</th>"
        for x in "ボート番号 算出期間 節数 2連対率 勝率 事故率 1着 2着 3着 出走回数 優出回数 優勝回数".split()
    )
    other = "<td>0</td>" * 9
    doc = (
        TITLE
        + f"""<h1 class="ttl01__inner">ボートランキング</h1>
    <span class="item-detail-endpoint">2026/12/02終了時点</span>
    <table class="table"><thead><tr>{heads}</tr></thead>
    <tr><td>16</td><td>2026/11/27～2026/12/02</td><td>1</td>{other}</tr>
    <tr><td>75</td><td>-</td><td>0</td>{other}</tr></table>"""
    )
    r = parse_kiryu_report(doc.encode(), "boat", DAY)
    assert (
        r.periods == {16: (date(2026, 11, 27), DAY), 75: None} and r.usage_start is None
    )
    for old, new in [
        ("桐生", "津"),
        ("75", "16"),
        ("02終了", "03終了"),
        ("11/27", "12/03"),
        ("算出期間", "使用期間"),
    ]:
        with pytest.raises(ValueError):
            parse_kiryu_report(doc.replace(old, new).encode(), "boat", DAY)


def table(cls, head, body):
    tags = "".join(f"<th>{x}</th>" for x in head.split())
    return f"<div class='{cls}'><table class='bdr_l_n'><thead><tr>{tags}</tr></thead><tbody>{body}</tbody></table></div>"


def lane(n):
    return f"<tr><td class='im_color{n}'>{n}</td>"


def name(n):
    return f"<td><span class='toban-fsize'>400{n}</span><a class='pname' href='season?toban=400{n}'>選手</a></td>"


@pytest.mark.parametrize("page,group", [("race", "cyokuzen"), ("ratings", "syussou")])
def test_race(page, group):
    source = "kiryu_" + page
    assert (
        stadium_url(DAY, 1, 1, source)
        == f"https://www.kiryu-kyotei.com/sp/ajax/ajax_{group}.php?day=20261202&race=1"
    )
    empty = "<div class='not_odds'><div class='error'>更新までしばらくお待ちください</div></div>"
    assert parse_kiryu(empty.encode(), DAY, 1, source) == ([], [], [])
    first = second = ""
    blank = "<td></td>"
    for n in range(1, 7):
        if page == "race":
            first += (
                lane(n)
                + blank * 2
                + "<td>6.62</td><td>18.10</td><td>4.55</td><td>7.33</td></tr><tr><td></td></tr>"
            )
            second = lane(n) + name(n) + blank * 5 + "</tr>" + second
        else:
            first += (
                lane(n)
                + name(n)
                + blank * 4
                + f"<td>5{n}</td><td></td></tr><tr>"
                + blank * 3
                + "</tr>"
            )
            second = (
                lane(n)
                + f"""<td><a data-motornum='5{n}'>5{n}</a></td><td><img src='/sp/page/yosou/images/icon_circle.png'></td>
            <td>記者コメント</td><td><p class='item-date'>2026/12/02</p></td></tr>"""
                + second
            )
    if page == "race":
        doc = (
            "半周・まわり足・直線タイムはBOATRACE桐生独自計測値です"
            + table(
                "cyoku1",
                "艇番 体重 チルト 展示タイム オリジナル展示データ 調整 半周 まわり足 直線",
                first,
            )
            + table("sttenji", "艇番 選手名 並び スタート展示 ST", second)
        )
        invalid = [("半周", "一周"), ("桐生", "津"), ("18.10", "?")]
    else:
        doc = table(
            "racer",
            "艇番 登録番号/選手名級別/支部/出身地/年齢 FL 平均ST 全国 当地 モーター 早見 勝率２連対率 番号２連対率",
            first,
        ) + table("motor_sujou", "艇番 No モーター素性 記者コメント 履歴", second)
        invalid = [
            ("2026/12/02", "2026/12/03"),
            ("motornum='51", "motornum='52"),
            ("icon_circle", "icon_x"),
        ]
        assert parse_kiryu(
            doc.replace(
                "<img src='/sp/page/yosou/images/icon_circle.png'>", ""
            ).encode(),
            DAY,
            1,
            source,
        ) == ([], [], [])
    ratings, times, comments = parse_kiryu(doc.encode(), DAY, 1, source)
    assert not comments
    assert sorted((e.entry_number, e.racer_number) for e in (ratings or times)) == [
        (n, 4000 + n) for n in range(1, 7)
    ]
    if page == "race":
        t = times[0]
        assert (
            t.lap_time_sec,
            t.half_lap_time_sec,
            t.turn_time_sec,
            t.straight_time_sec,
        ) == (None, Decimal("18.10"), Decimal("4.55"), Decimal("7.33"))
    else:
        assert all(
            r.motor_number == 50 + r.entry_number and r.motor_rating == "○"
            for r in ratings
        )
    for a, b in invalid + [("4001", "4002"), ("im_color1", "im_color2")]:
        with pytest.raises(ValueError):
            parse_kiryu(doc.replace(a, b).encode(), DAY, 1, source)


def ratings_page(day, withdrawn=(), unpublished=False):
    programs = motors = ""
    blank = "<td></td>"
    shown = day.strftime("%Y/%m/%d")
    for n in range(1, 7):
        missed = n in withdrawn
        programs += (
            lane(n)
            + (name(n).replace("</td>", "欠場</td>") if missed else name(n))
            + blank * 4
            + (blank if missed else f"<td>5{n}</td>")
            + blank
            + "</tr><tr>"
            + blank * 3
            + "</tr>"
        )
        mark = (
            "－"
            if unpublished or missed
            else ("<img src='/sp/page/yosou/images/icon_circle.png'>")
        )
        motor = "<td></td>" if missed else f"<td><a data-motornum='5{n}'>5{n}</a></td>"
        motors += (
            lane(n)
            + motor
            + f"<td>{mark}</td><td>記者コメント</td>"
            + f"<td><p class='item-date'>{shown}</p></td></tr>"
        )
    return table(
        "racer",
        "艇番 登録番号/選手名級別/支部/出身地/年齢 FL 平均ST 全国 当地 モーター 早見 勝率２連対率 番号２連対率",
        programs,
    ) + table("motor_sujou", "艇番 No モーター素性 記者コメント 履歴", motors)


def test_unpublished_mark():
    ratings, times, comments = parse_kiryu(
        ratings_page(DAY, unpublished=True).encode(), DAY, 1, "kiryu_ratings"
    )
    assert (ratings, times, comments) == ([], [], [])
    with pytest.raises(ValueError, match="評価画像が不正です"):
        parse_kiryu(
            ratings_page(DAY).replace("icon_circle", "icon_unknown").encode(),
            DAY,
            1,
            "kiryu_ratings",
        )


def test_withdrawn_empty_motor():
    ratings, times, comments = parse_kiryu(
        ratings_page(DAY, withdrawn=(1, 5)).encode(), DAY, 1, "kiryu_ratings"
    )
    assert not times and not comments
    assert [(r.entry_number, r.racer_number, r.motor_number) for r in ratings] == [
        (2, 4002, 52),
        (3, 4003, 53),
        (4, 4004, 54),
        (6, 4006, 56),
    ]
    empty = ratings_page(DAY).replace("<a data-motornum='51'>51</a>", "", 1)
    with pytest.raises(ValueError, match="invalid literal for int"):
        parse_kiryu(empty.encode(), DAY, 1, "kiryu_ratings")


@pytest.mark.parametrize("day", [date(2025, 12, 27), date(2025, 12, 29)])
def test_withdrawn_opening_unpublished(day):
    ratings, times, comments = parse_kiryu(
        ratings_page(day, withdrawn=(1,), unpublished=True).encode(),
        day,
        12,
        "kiryu_ratings",
    )
    assert (ratings, times, comments) == ([], [], [])


def _with_hayami(doc: str, day: date) -> str:
    stamp = day.strftime("%Y%m%d")
    return doc.replace(
        "<td></td></tr><tr>",
        f"<td><a href='/sp/index.php?page=yosou-syussou&run=0&day={stamp}&race=7'>7</a></td></tr><tr>",
    )


def test_earlier_history_date_with_hayami():
    day = date(2026, 12, 28)
    doc = _with_hayami(ratings_page(day), day).replace(
        "<p class='item-date'>2026/12/28</p>",
        "<p class='item-date'>2026/12/27</p>",
    )
    ratings, times, comments = parse_kiryu(doc.encode(), day, 1, "kiryu_ratings")
    assert not times and not comments
    assert [(r.entry_number, r.motor_number, r.motor_rating) for r in ratings] == [
        (n, 50 + n, "○") for n in range(1, 7)
    ]
    with pytest.raises(ValueError, match="表示日が一致しません"):
        parse_kiryu(
            ratings_page(day)
            .replace(
                "<p class='item-date'>2026/12/28</p>",
                "<p class='item-date'>2026/12/27</p>",
            )
            .encode(),
            day,
            1,
            "kiryu_ratings",
        )
    with pytest.raises(ValueError, match="表示日が一致しません"):
        parse_kiryu(
            _with_hayami(ratings_page(day), date(2026, 12, 27))
            .replace(
                "<p class='item-date'>2026/12/28</p>",
                "<p class='item-date'>2026/12/27</p>",
            )
            .encode(),
            day,
            1,
            "kiryu_ratings",
        )
    with pytest.raises(ValueError, match="表示日が一致しません"):
        parse_kiryu(
            _with_hayami(ratings_page(day), day)
            .replace(
                "<p class='item-date'>2026/12/28</p>",
                "<p class='item-date'>2026/12/29</p>",
            )
            .encode(),
            day,
            1,
            "kiryu_ratings",
        )
