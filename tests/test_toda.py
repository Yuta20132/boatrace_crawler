from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest

from boatrace_crawler.clients.official import equipment_report_url, stadium_url
from boatrace_crawler.parsers.toda import parse_toda, parse_toda_report
from boatrace_crawler.repositories.stadium import save_race

DAY = date(2026, 12, 19)
XML = (
    "<table>"
    + "".join(
        f"""<record><teiban>{n}</teiban><name>選手　 {n}</name><ttime>6.68</ttime>
    <str>6.94</str><cnr>5.11</cnr><rnd>35.87</rnd></record>"""
        for n in (2, 1, 3, 4, 5, 6)
    )
    + "</table>"
)


def test_times():
    assert (
        stadium_url(DAY, 2, 1, "toda_race")
        == "https://www.boatrace-toda.jp/xml/kaisai/20261219/race_table_original_01.xml"
    )
    for s, r, p in [(2, 13, "toda_race"), (3, 1, "toda_race"), (2, 1, "toda_comments")]:
        with pytest.raises(ValueError):
            stadium_url(DAY, s, r, p)
    times, names = parse_toda(XML.encode())
    assert names[2] == "選手2"
    t = times[0]
    assert (t.entry_number, t.lap_time_sec, t.turn_time_sec, t.straight_time_sec) == (
        2,
        Decimal("35.87"),
        Decimal("5.11"),
        Decimal("6.94"),
    )
    assert parse_toda(b"<table/>") == ([], {})
    assert not parse_toda(
        XML.replace("6.94", "-").replace("35.87", "-").replace("5.11", "").encode()
    )[0]
    assert parse_toda(XML.replace("6.94", "0").encode())[0][0].straight_time_sec == 0


@pytest.mark.parametrize(
    "a,b",
    [
        ("<teiban>1", "<teiban>2"),
        ("35.87", "?"),
        ("rnd", "ttime"),
        ("table", "html"),
        ("</table>", ""),
    ],
)
def test_bad_xml(a, b):
    with pytest.raises(ValueError):
        parse_toda(XML.replace(a, b).encode())


def test_match_program(monkeypatch):
    session = Mock()
    session.execute.return_value.all.return_value = [
        (4000 + n, f"選手 {n}") for n in range(1, 7)
    ]
    monkeypatch.setattr(
        "boatrace_crawler.repositories.stadium._programs",
        lambda *_: {n: (4000 + n, 1) for n in range(1, 7)},
    )
    save = Mock()
    monkeypatch.setattr("boatrace_crawler.repositories.stadium._save_changes", save)
    times, names = parse_toda(XML.encode())
    save_race(session, DAY, 2, "toda_race", 1, 1, [], times, racer_names=names)
    names[2], names[1] = names[1], names[2]
    with pytest.raises(ValueError):
        save_race(session, DAY, 2, "toda_race", 1, 2, [], times, racer_names=names)
    save.assert_called_once()


@pytest.mark.parametrize(
    "kind,key,path", [("motor", "mno", "moter"), ("boat", "bno", "boat")]
)
def test_rankings(kind, key, path):
    day = date(2026, 12, 14)
    assert (
        equipment_report_url(2, kind, day)[1]
        == f"https://www.boatrace-toda.jp/xml/ranking/{path}_ranking_20261214.xml"
    )
    doc = f"""<boatrace><record jcd="02"><rank><{key}>12</{key}><sdate>2026/08/12〜2026/12/14</sdate></rank>
    <rank><{key}>5</{key}><sdate>2026/08/06〜2026/12/06</sdate></rank></record></boatrace>"""
    r = parse_toda_report(doc.encode(), kind, day)
    assert r.usage_start is None and r.periods[12] == (date(2026, 8, 12), day)
    for a, b in [
        ('jcd="02"', 'jcd="01"'),
        ("12/14", "12/13"),
        (">5<", ">12<"),
        (key, "unknown"),
    ]:
        with pytest.raises(ValueError):
            parse_toda_report(doc.replace(a, b).encode(), kind, day)
