import gzip
import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import permutations

import pytest
from typer.testing import CliRunner

from boatrace_crawler.cli import app
from boatrace_crawler.clients.base import FetchedBody, HttpFetcher
from boatrace_crawler.clients.open_api import TODAY_URL
from boatrace_crawler.parsers.odds import parse_odds
from boatrace_crawler.parsers.open_api import parse_daily

DAY = date(2026, 9, 10)


def daily(row, stadium="24", race="3"):
    return json.dumps(
        {"programs": {"stadiums": {stadium: {"races": {race: row}}}}}
    ).encode()


def test_program_preview_and_result_replay():
    row = {
        "date": str(DAY),
        "stadium_number": 24,
        "race_number": 3,
        "closed_at": "2026-09-10 08:55:00",
        "day_number_source": "順延",
        "racers": {
            "1": {
                "entry_number": 1,
                "number": 5001,
                "motor_number": 23,
                "average_start_timing": 0.14,
                "flying_count": 0,
            }
        },
        "preview": {"racers": {"1": {"parts": []}}},
        "result": {
            "racers": {"1": {"number": 5001}},
            "payouts": {"win": []},
            "refunds": [],
        },
    }
    (before,) = parse_daily(daily(row), DAY)
    assert before.program.closed_at_utc == datetime(2026, 9, 9, 23, 55, tzinfo=UTC)
    assert before.program.day_label == "順延"
    (entry,) = before.entries
    assert entry.motor_id is None and entry.motor_number == 23
    assert entry.racer_number == 5001 and entry.average_st == Decimal("0.14")
    assert entry.flying_count == 0 and entry.late_count is None
    assert before.result is None and not before.previews and not before.weather
    row["preview"] = {
        "wind_speed": 0,
        "racers": {"1": {"course_number": 2, "start_timing": -0.02, "parts": []}},
    }
    (preview,) = parse_daily(daily(row), DAY)
    assert preview.result is None
    (p,) = preview.previews
    assert (p.entry_number, p.exhibition_course, p.exhibition_st, p.parts) == (
        1,
        2,
        Decimal("-0.02"),
        [],
    )
    row["result"] = {
        "wind_speed": 1,
        "refunds": [1],
        "racers": {
            "1": {
                "course_number": 3,
                "start_timing": -0.01,
                "place_number": 7,
                "place_number_source": "F",
            }
        },
        "payouts": {
            "win": [
                {"combination": "2", "amount": 100},
                {"combination": "3", "amount": 200},
            ],
            "trifecta": [{"amount": None, "label": "不成立"}],
        },
    }
    (final,) = parse_daily(daily(row), DAY)
    assert [(w.phase, w.wind_speed_mps) for w in final.weather] == [
        ("preview", 0),
        ("result", 1),
    ]
    result = final.result
    assert result.refund_entries == [1]
    (e,) = result.entries
    assert (
        e.entry_number,
        e.actual_course,
        e.actual_st,
        e.place_code,
        e.place_label,
    ) == (1, 3, Decimal("-0.01"), 7, "F")
    assert [(p.item_index, p.amount_yen, p.label) for p in result.payouts] == [
        (0, 100, None),
        (1, 200, None),
        (0, None, "不成立"),
    ]
    row["result"]["payouts"]["win"][1]["amount"] = 210
    assert parse_daily(daily(row), DAY)[0].result != result


@pytest.mark.parametrize(
    "block",
    [
        {"remarks": "中止"},
        {"payouts": {"win": [{"label": "不成立"}]}},
        {"refunds": [2]},
    ],
)
def test_explicit_result(block):
    assert (
        parse_daily(daily({"racers": {"2": {}}, "result": block}), DAY)[0].result
        is not None
    )


@pytest.mark.parametrize(
    "body,field",
    [
        (daily({}, stadium="25"), "stadiums"),
        (daily({}, race="0"), "races"),
        (daily({"racers": {"7": {}}}), "racers"),
        (daily({"date": "2026-09-11"}), "date"),
        (daily({"racers": {"1": {"entry_number": 2}}}), "entry_number"),
        (daily({"racers": {}, "preview": {"stadium_number": 1}}), "stadium_number"),
        (daily({"racers": {}, "result": {"race_number": 4}}), "race_number"),
        (daily({"racers": {}, "result": {"payouts": {"win": {}}}}), "win"),
        (daily({"racers": {"1": {}, "01": {}}}), "racers"),
        (daily({"racers": {"1": {}}, "preview": {"racers": {"2": {}}}}), "出走表"),
    ],
)
def test_invalid_input(body, field):
    with pytest.raises(ValueError, match=f"{DAY}.*{field}"):
        parse_daily(body, DAY)


def odds_page(label="締切時オッズ"):
    lanes = range(1, 7)
    html = f'<p class="tab4_time">{label}</p><table><tr><th class="is-thColor2"><a href="odds3t?rno=2&jcd=24&hd=20260910">2R</a></th><th><a href="odds3t?rno=3&jcd=24&hd=20260910">3R</a></th></tr></table><h3>3連単オッズ</h3><table><tr>'
    rows = [""] * 20
    for first in lanes:
        html += f'<th>{first}</th><th colspan="2">選手</th>'
        for i, (second, third) in enumerate(
            permutations([n for n in lanes if n != first], 2)
        ):
            if i % 4 == 0:
                rows[i] += f'<td rowspan="4">{second}</td>'
            raw = "欠場" if 6 in (first, second, third) else f"{first}{second}.{third}"
            rows[i] += f'<td>{third}</td><td class="oddsPoint">{raw}</td>'
    return (
        html + "</tr>" + "".join(f"<tr>{row}</tr>" for row in rows) + "</table>"
    ).encode()


def test_odds_grid_and_time():
    snapshot = parse_odds(odds_page("１２：３０ 更新"), DAY, 24, 3)
    assert snapshot.is_closing is False
    assert snapshot.source_updated_at_utc == datetime(2026, 9, 10, 3, 30, tzinfo=UTC)
    assert len(snapshot.entries) == 120
    for e in snapshot.entries:
        a, b, c = e.first_entry, e.second_entry, e.third_entry
        if 6 in (a, b, c):
            assert e.odds is None and e.raw_odds == "欠場"
        else:
            assert e.odds == Decimal(f"{a}{b}.{c}")
    assert parse_odds(odds_page(""), DAY, 24, 3).is_closing is None
    with pytest.raises(ValueError):
        parse_odds(odds_page().replace(b'rowspan="4"', b'rowspan="3"', 1), DAY, 24, 3)


@pytest.mark.parametrize(
    "day,stadium,race", [(DAY, 24, 2), (DAY, 23, 3), (date(2026, 9, 11), 24, 3)]
)
def test_reject_other_page(day, stadium, race):
    with pytest.raises(ValueError, match="一致"):
        parse_odds(odds_page(), day, stadium, race)


def test_cli_capture_and_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("RAW_DATA_DIR", str(tmp_path))
    urls = []

    def get(self, url):
        urls.append(url)
        return FetchedBody(
            url,
            odds_page() if "odds3t" in url else b'{"programs":{"stadiums":{}}}',
            datetime.now(UTC),
        )

    monkeypatch.setattr(HttpFetcher, "get", get)
    runner = CliRunner()
    args = ["inspect-odds", "--date", str(DAY), "--race", "3", "--print-json"]
    call = runner.invoke(app, args)
    assert call.exit_code == 0, call.output
    assert json.loads(call.stdout)["is_closing"] is True
    (path,) = tmp_path.rglob("*.html.gz")
    assert gzip.decompress(path.read_bytes()) == odds_page()
    meta = json.loads(path.with_suffix(".meta.json").read_text())
    assert meta["body_sha256"] == hashlib.sha256(odds_page()).hexdigest()
    assert runner.invoke(app, [*args, "--file", str(path)]).stdout == call.stdout
    assert runner.invoke(app, ["inspect-api"]).exit_code == 0
    assert urls == [
        "https://boatrace.jp/owpc/pc/race/odds3t?hd=20260910&jcd=24&rno=3",
        TODAY_URL,
    ]
