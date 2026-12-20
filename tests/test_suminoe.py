import json
from datetime import date

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.equipment import parse_site_roster
from boatrace_crawler.parsers.suminoe import parse_suminoe

DAY = date(2026, 12, 2)
PAGE = "suminoe_comments"


def data() -> dict:
    return {
        "date": "2026年12月02日",
        "setsu": {"jo_id": "12"},
        "race": [{"race_id": "122026120201", "race_no": "1"}],
        "program": [
            [
                {
                    "waku": str(i),
                    "racer_id": str(4200 + i),
                    "mark": "◎",
                    "comment": "回り足がいい" if i == 5 else "",
                }
                for i in range(6, 0, -1)
            ]
        ],
    }


def test_comments():
    assert (
        stadium_url(DAY, 12, 1, PAGE)
        == "https://boatrace-sp.jp/suminoe_yosou_comment/get_data.php?target=&race_no=1&date=20261202"
    )
    ratings, times, comments = parse_suminoe(json.dumps(data()).encode(), DAY, 1, PAGE)
    assert not ratings and not times
    (item,) = comments
    assert (item.entry_number, item.racer_number, item.body, item.published_at_utc) == (
        5,
        4205,
        "回り足がいい",
        None,
    )
    empty = data() | {
        "race": [],
        "program": [],
        "setsu": {"jo_id": "12", "setsu_name": "非開催日"},
    }
    assert parse_suminoe(json.dumps(empty).encode(), DAY, 1, PAGE) == ([], [], [])


@pytest.mark.parametrize(
    "key", ["jo_id", "date", "race_id", "waku", "racer_id", "comment"]
)
def test_wrong_page_or_missing(key):
    obj = data()
    for section in (obj, obj["setsu"], obj["race"][0], obj["program"][0][0]):
        if key in section:
            section[key] = "1" if key != "comment" else None
    with pytest.raises(ValueError):
        parse_suminoe(json.dumps(obj).encode(), DAY, 1, PAGE)


@pytest.mark.parametrize("kind", ["motor", "boat"])
def test_equipment(kind):
    start = date(2026, 3, 23)
    motor = kind == "motor"
    assert equipment_urls(start, 12, kind) == {
        "suminoe_" + kind: "https://www.boatrace-suminoe.jp/asp/"
        + (
            "suminoe/contents/01history/ranking_motor.php"
            if motor
            else "htmlmade/suminoe/01boat/boat02.htm"
        )
    }
    label = "モーター" if motor else "ボート"
    title = "モーターランキング" if motor else "ボートデータ"
    group = "mrank" if motor else "boat_wrap"
    headings = "<th>順位</th><th>前節比</th>" if motor else ""
    cells = (
        '<td>1</td><td></td><td class="col1"><a data-href="/motor_result/motor_result12080.htm">80</a></td>'
        if motor
        else '<td class="col1">80</td>'
    )
    body = f"""<title>{title}｜ボートレース住之江オフィシャルウェブサイト</title>※現{label}の使用開始 : 2026年3月23日
    <div class="{group}"><table id="list"><thead>{headings}<th>{label}番号</th></thead>
    <tbody><tr>{cells}</tr></tbody></table></div>""".encode()
    assert parse_site_roster(body, start, kind, 12) == [80]
    with pytest.raises(ValueError):
        parse_site_roster(body, DAY, kind, 12)
    if motor:
        with pytest.raises(ValueError):
            parse_site_roster(body.replace(b"12080", b"12081"), start, kind, 12)
