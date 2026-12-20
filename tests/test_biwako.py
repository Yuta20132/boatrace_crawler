from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.biwako import parse_biwako
from boatrace_crawler.parsers.equipment import parse_site_roster

DAY = date(2026, 12, 12)
HOST = "https://www.boatrace-biwako.jp"
PATH = "/modules/yosou/cyokuzen.php?day=20261212&race=1&if=1&kind=2"
TITLE = "<title>BOAT RACE びわこ</title>"
TAB = f'<li class="link current"><a href="{PATH}">オリジナル展示</a></li>'


def page() -> str:
    heads = (
        "枠 登番選手名級別/支部/出身地/年齢 体重 チルト 展示 一周 まわり足 直線 調整"
    )
    rows = "".join(
        f"""<tr><td class="waku">{i}</td>
        <td><span class="com-toban">438{i}</span></td>
        <td>52.6</td><td>0.0</td><td>6.63</td><td>36.87</td><td>未計測</td><td>7.83</td></tr>
        <tr><td>1.0</td></tr>"""
        for i in range(6, 0, -1)
    )
    return (
        TITLE
        + TAB
        + '<table class="com-table01 oriten"><thead>'
        + "".join(f"<th>{h}</th>" for h in heads.split())
        + f"</thead><tbody>{rows}</tbody></table>"
    )


def test_times():
    assert stadium_url(DAY, 11, 1, "biwako_race") == HOST + PATH
    first = parse_biwako(page().encode(), DAY, 1)[0]
    assert (first.entry_number, first.racer_number) == (6, 4386)
    assert (first.lap_time_sec, first.turn_time_sec, first.straight_time_sec) == (
        Decimal("36.87"),
        None,
        Decimal("7.83"),
    )
    blank = (
        TITLE
        + TAB.replace(" current", "")
        + '<li class="message">次節開催までしばらくお待ちください</li>'
    )
    assert parse_biwako(blank.encode(), DAY, 1) == []
    with pytest.raises(ValueError):
        parse_biwako(blank.encode(), DAY, 2)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("びわこ", "津"),
        ("20261212", "20261213"),
        ("current", ""),
        ("一周", "半周"),
        (">6<", ">5<"),
        ("4386", "-"),
        ("<td>1.0</td>", ""),
    ],
)
def test_invalid(old, new):
    with pytest.raises(ValueError):
        parse_biwako(page().replace(old, new).encode(), DAY, 1)


@pytest.mark.parametrize("kind", ["motor", "boat"])
def test_roster(kind):
    start = date(2026, 4, 8)
    motor = kind == "motor"
    label = "モーター" if motor else "ボート"
    title = "モーターランキング" if motor else "ボートデータ"
    assert equipment_urls(start, 11, kind) == {
        f"biwako_{kind}": HOST
        + "/modules/datafile/?page=index_"
        + ("motorrank" if motor else "boat")
    }
    group = "left couple" if motor else "boatrank"
    head = "<th>順位</th><th>率</th>" if motor else ""
    cell = (
        '<td>1</td><td>50</td><td><a href="?page=index_motor_hist&motor_no=61&start=24">61</a></td>'
        if motor
        else "<td>61</td>"
    )
    body = f"""<title>ボートレースびわこ Official Site - {title}</title>
    現{label}の使用開始：2026年4月8日
    <div class="{group}"><table class="com-table01 normal"><thead>{head}<th>{label}番号</th></thead><tbody><tr>{cell}</tr></tbody></table></div>""".encode()
    assert parse_site_roster(body, start, kind, 11) == [61]
    with pytest.raises(ValueError):
        parse_site_roster(body, DAY, kind, 11)
