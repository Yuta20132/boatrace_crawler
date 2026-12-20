from datetime import date

import pytest

from boatrace_crawler.clients.official import STADIUM_PAGES, equipment_urls
from boatrace_crawler.parsers.equipment import parse_site_roster


@pytest.mark.parametrize(
    "kind,label,day",
    [("motor", "モーター", date(2026, 9, 17)), ("boat", "ボート", date(2026, 6, 25))],
)
def test_marugame(kind, label, day):
    assert 15 not in STADIUM_PAGES
    assert equipment_urls(day, 15, kind) == {
        f"marugame_{kind}": f"https://www.marugameboat.jp/asp/htmlmade/marugame/{kind}/{kind}02.htm"
    }
    cell = (
        "<a href='/motor_result/motor_result15038.htm'>38</a>"
        if kind == "motor"
        else "38"
    )
    row = f"<tr><td>{cell}</td></tr>"
    doc = f"""<title>モーター・ボートデータ｜ボートレースまるがめオフィシャルサイト</title>
    <span>{label}使用開始：</span>2026/{day.month}/{day.day}
    <table id='mot_list'><thead><tr><th><a>▼</a> {label}番号</th></tr></thead><tbody>{row}</tbody></table>"""
    assert parse_site_roster(doc.encode(), day, kind, 15) == [38]
    for bad in (
        doc.replace("2026", "2025"),
        doc.replace("まるがめ", "蒲郡"),
        doc.replace("番号", "成績"),
        doc.replace(row, row * 2),
        doc.replace(row, ""),
        doc.replace("15038", "15037")
        if kind == "motor"
        else doc.replace(">38<", ">0<"),
    ):
        with pytest.raises(ValueError):
            parse_site_roster(bad.encode(), day, kind, 15)
