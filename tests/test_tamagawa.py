from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.tamagawa import parse_tamagawa

DAY = date(2026, 12, 18)
BASE = "https://www.boatrace-tamagawa.com/modules/"
TITLE = "<title>BOAT RACE 多摩川</title>"


def page() -> str:
    heads = "枠 級別/登録番号選手名支部/出身地/年齢 体重 調整 チルト 展示 オリジナル展示データ 一周 まわり足 直線"
    rows = "".join(
        f"""<tr><td class="waku">{i}</td>
        <td><span class="com-toban">B1/433{i}</span><span class="com-rname"><a href="?toban=433{i}"></a></span></td>
        <td></td><td></td><td></td><td>6.72</td><td>36.57</td><td>-</td><td>0</td></tr>"""
        for i in range(6, 0, -1)
    )
    return (
        TITLE
        + r'<script>html("<li class=\"js-race-num com-tab-list done current\" race=\"1\"></li>")</script>'
        + '<table class="par-table01 normal"><thead>'
        + "".join(f"<th>{h}</th>" for h in heads.split())
        + f"</thead><tbody>{rows}</tbody></table>"
    )


def test_times():
    assert (
        stadium_url(DAY, 5, 1, "tamagawa_race")
        == BASE + "yosou/oriten.php?day=20261218&race=1&if=1"
    )
    first = parse_tamagawa(page().encode(), DAY, 1)[0]
    assert (first.entry_number, first.racer_number) == (6, 4336)
    assert (first.lap_time_sec, first.turn_time_sec, first.straight_time_sec) == (
        Decimal("36.57"),
        None,
        0,
    )
    assert (
        parse_tamagawa(
            (TITLE + "<p>次節開催までしばらくお待ちください</p>").encode(), DAY, 1
        )
        == []
    )
    with pytest.raises(ValueError):
        parse_tamagawa(page().encode(), DAY, 2)


def test_unpublished_lap():
    rows = parse_tamagawa(
        page()
        .replace(
            "<td>36.57</td><td>-</td><td>0</td>",
            "<td>--.--</td><td>5.47</td><td>6.92</td>",
        )
        .encode(),
        DAY,
        1,
    )
    assert len(rows) == 6
    assert all(
        (r.lap_time_sec, r.turn_time_sec, r.straight_time_sec)
        == (None, Decimal("5.47"), Decimal("6.92"))
        for r in rows
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("多摩川", "津"),
        ("一周", "半周"),
        (">6<", ">5<"),
        ("?toban=4336", "?toban=4335"),
        ("36.57", "?"),
    ],
)
def test_invalid(old, new):
    with pytest.raises(ValueError):
        parse_tamagawa(page().replace(old, new).encode(), DAY, 1)


@pytest.mark.parametrize("kind", ["motor", "boat"])
def test_roster(kind):
    start = date(2026, 4, 18)
    motor = kind == "motor"
    label = "モーター" if motor else "ボート"
    assert equipment_urls(start, 5, kind) == {
        f"tamagawa_{kind}": BASE + "datafile/" + ("" if motor else "?page=index_boat")
    }
    cell = (
        '<td><a href="?page=index_motor_hist&motor_no=61">61</a></td>'
        if motor
        else '<td class="boat_no">61</td>'
    )
    body = f"""<title>ボートレース多摩川 Official Site - {label}データ</title>
    現{label}の使用開始 : 2026年04月18日
    <table class="par-table01 normal"><thead><th>{label}番号</th></thead><tbody><tr>{cell}</tr></tbody></table>""".encode()
    assert parse_site_roster(body, start, kind, 5) == [61]
    with pytest.raises(ValueError):
        parse_site_roster(body, DAY, kind, 5)


def no_data_page() -> str:
    times = "<td>36.57</td><td>-</td><td>0</td>"
    notice = '<td colspan="3" rowspan="6">表示するデータがありません</td>'
    return page().replace(times, notice, 1).replace(times, "")


def test_missing_original_exhibition_has_no_observations():
    assert parse_tamagawa(no_data_page().encode(), DAY, 1) == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('rowspan="6"', 'rowspan="5"'),
        ('colspan="3"', 'colspan="2"'),
        ("表示するデータがありません", "取得エラー"),
        ("?toban=4331", "?toban=4332"),
        (">6<", ">5<"),
        ("6.72</td></tr>", "6.72</td><td>5.47</td></tr>"),
    ],
)
def test_bad_missing_data_table(old, new):
    with pytest.raises(ValueError):
        parse_tamagawa(no_data_page().replace(old, new, 1).encode(), DAY, 1)


def test_pending_time():
    assert (
        parse_tamagawa(page().replace("36.57", "-.--").encode(), DAY, 1)[0].lap_time_sec
        is None
    )


@pytest.mark.parametrize(
    "minutes,standard,n,pages",
    [
        (17, False, 0, []),
        (16, False, 0, ["beforeinfo", "tamagawa_race"]),
        (10, True, 5, ["tamagawa_race"]),
        (6, False, 6, ["beforeinfo"]),
        (6, True, 6, []),
        (5, False, 0, []),
    ],
)
def test_preview(monkeypatch, minutes, standard, n, pages):
    from datetime import datetime, timedelta
    from unittest.mock import Mock

    from boatrace_crawler.jobs import tamagawa_preview as job

    now = datetime(2027, 1, 1)
    monkeypatch.setattr(job, "deadline", lambda *_: now + timedelta(minutes=minutes))
    monkeypatch.setattr(job, "ready", lambda *_: standard)
    db = Mock()
    db.scalar.return_value = n
    assert job.missing(db, 1, now) == pages
