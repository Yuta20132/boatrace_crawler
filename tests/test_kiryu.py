from datetime import date

import pytest

from boatrace_crawler.clients.official import equipment_report_url
from boatrace_crawler.parsers.equipment_report import parse_kiryu_report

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
