from datetime import date
from decimal import Decimal

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.miyajima import parse_draw, parse_miyajima

DAY = date(2026, 12, 19)
START = date(2026, 10, 20)
PAGE = "miyajima_race"


def row(*cells: str) -> str:
    return "<tr>" + "".join(f"<td>{x}</td>" for x in cells) + "</tr>"


def page() -> str:
    data = [""] * 49
    data[46] = '<option selected value="20261219">4日目</option>'
    data[48] = "1"
    name = "選手名級別/登番/支部/出身地/年齢"
    for i in (1, 4, 7):
        t = '<li class="tablist3 active">1R</li><table class="top_playertable">'
        if i == 1:
            t += row(
                "枠番",
                name,
                "モーター",
                "ボート",
                "モーター評価",
                "番号",
                "モーター前節使用者",
                "番号",
                "ボート前節使用者",
            ) + row(
                *"番号 2連対率 番号 2連対率 行足 出足回足 伸び 着順成績 着順成績".split()
            )
        elif i == 4:
            t += row("枠番", name, "印", "選手コメント")
        else:
            t += row(
                "枠", name, "体重", "チルト", "展示", "一周", "まわり足", "直線"
            ) + row("調整")
        for n in range(1, 7) if i == 1 else range(6, 0, -1):
            info = f'<p class="player_name"><a href="?toban=398{n}">氏名</a></p><p class="player_number">A1/398{n}/支部</p>'
            if i == 1:
                t += row(
                    str(n),
                    info,
                    f"6{n}",
                    "",
                    "",
                    "",
                    "◎",
                    "○",
                    "△",
                    f"6{n}",
                    "",
                    "",
                    "",
                ) + row("", "")
            elif i == 4:
                t += row(str(n), info, "×", f"好調{n}<span>13:41更新</span>")
            else:
                t += row(str(n), info, "", "", "6.68", f"36.{n}", "-", "0") + row("1")
        data[i] = t + "</table>"
    return "####".join(data)


def test_combined():
    assert stadium_url(DAY, 17, 1, PAGE).endswith(
        "/kaisai_reload.php?race=1&date=20261219"
    )
    ratings, times, comments = parse_miyajima(page().encode(), DAY, 1, PAGE)
    a = ratings[0]
    assert (
        a.racer_number,
        a.motor_number,
        a.approach_rating,
        a.acceleration_turn_rating,
        a.straight_rating,
    ) == (3981, 61, "◎", "○", "△")
    assert a.turn_rating is a.acceleration_rating is None
    assert (comments[0].body, comments[0].published_at_utc) == ("好調1", None)
    assert (
        times[0].lap_time_sec,
        times[0].turn_time_sec,
        times[0].straight_time_sec,
    ) == (Decimal("36.1"), None, 0)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("20261219", "20261220"),
        ("1R", "2R"),
        ("3981", "3971"),
        ("出足回足", "回足"),
        (">1<", ">2<"),
        ("####", ""),
    ],
)
def test_mismatch(old, new):
    with pytest.raises(ValueError):
        parse_miyajima(page().replace(old, new, 1).encode(), DAY, 1, PAGE)


def test_draw():
    assert list(equipment_urls(START, 17)) == ["miyajima_notice", "miyajima_draw"]
    notice = "ボートレース宮島では2026年10月20日より、新モーター・新ボート・新プロペラを使用".encode()
    doc = (
        """<title>抽選結果 | ボートレース宮島</title><div class="titblock_raceinfo"><ul class="right"><li class="month">12/</li><li class="day on">19<i>土</i></li></ul></div>
    <section id="under_base_raceinfo"><table class="raceinfotable">"""
        + row(*"順位 登録番号 選手名 級別 モーター ボート 前検タイム".split())
        + row("番号", "2連対率", "番号", "2連対率")
        + row("1", "3981", "氏名", "A1", "69", "26%", "39", "26%", "6.70")
        + "</table></section>"
    )
    assert parse_draw(notice, doc.encode(), START, DAY) == {"motor": [69], "boat": [39]}
    with pytest.raises(ValueError):
        parse_draw(notice, doc.encode(), START, date(2026, 12, 18))
    with pytest.raises(ValueError):
        parse_draw(b"", doc.encode(), START, DAY)


@pytest.mark.parametrize("label", ["欠　場", "欠 場", "欠場"])
def test_withdrawn_boat_keeps_other_times(label):
    body = page().replace(
        "<td>36.3</td><td>-</td><td>0</td>", f"<td>{label}</td><td></td><td></td>"
    )
    ratings, times, comments = parse_miyajima(body.encode(), DAY, 1, PAGE)
    assert [t.entry_number for t in times] == [1, 2, 4, 5, 6]
    assert times[2].lap_time_sec == Decimal("36.4")
    assert (len(ratings), len(comments)) == (6, 6)


@pytest.mark.parametrize("label", ["欠　場予定", "欠", "36. 3"])
def test_unknown_time_label(label):
    body = page().replace("<td>36.3</td>", f"<td>{label}</td>")
    with pytest.raises(ValueError, match="展示の数値が不正です"):
        parse_miyajima(body.encode(), DAY, 1, PAGE)
