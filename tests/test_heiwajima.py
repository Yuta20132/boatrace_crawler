from datetime import date
from unittest.mock import Mock

import pytest

from boatrace_crawler.clients.official import equipment_urls, stadium_url
from boatrace_crawler.parsers.heiwajima import motor_roster, parse_heiwajima
from boatrace_crawler.repositories.stadium import save_heiwajima_marks

START = date(2026, 6, 18)
DAY = date(2026, 11, 22)
NOTICE = "<dl><dt><span>2026/5/16</span>燃料変更</dt><dd>ボートレース平和島では、6月18日より新モーターでのレースを開催</dd></dl>".encode()
HEAD = "順位 機番▼ 今節使用者▼ 前検タイム▼ ２連率(モーター)▼ 優出▼ 優勝▼ 評価▼ 出足▼ 伸び▼ おかぺん短評"
DOC = f"""<title>モーター情報｜ボートレース平和島オフィシャルサイト</title>
<div class="read big">{"".join(f'<span class="hyoka">{g}</span>' for g in "SS S A+ A A- B+ B B- C D E".split())}出足・伸び順… ◉◎○▲△×</div>
集計…2026年6月18日～2026年11月14日 ◆更新日時：2026年11月16日 15:04
<table id="ta_motor" class="ta_motor_h"><thead><tr>{"".join(f"<th>{s}</th>" for s in HEAD.split())}</tr></thead>
<tbody><tr><td>1</td><td>12</td><td><span class="no">5255</span>選手</td>{"<td></td>" * 4}
<td>A+</td><td>◉</td><td>▲</td><td>短評</td></tr></tbody></table>"""


def test_report():
    assert (
        stadium_url(DAY, 4, None, "heiwajima_ratings")
        == "https://www.heiwajima.gr.jp/01motor/motor_assessment.htm"
    )
    assert list(equipment_urls(START, 4, "motor")) == [
        "heiwajima_notice",
        "heiwajima_motor",
    ]
    assert motor_roster(NOTICE, DOC.encode(), START) == [12]
    with pytest.raises(ValueError):
        equipment_urls(START, 4, "boat")
    with pytest.raises(ValueError):
        stadium_url(DAY, 4, 1, "heiwajima_ratings")
    with pytest.raises(ValueError):
        motor_roster(NOTICE.replace(b"2026", b"2025"), DOC.encode(), START)
    for a, b in [
        ("平和島", "戸田"),
        ("11月16", "11月12"),
        ("伸び▼", "回足▼"),
        ("▲△", "△▲"),
        (">A+</td>", ">Z</td>"),
    ]:
        with pytest.raises(ValueError):
            parse_heiwajima(DOC.replace(a, b).encode())


def test_match_day_and_pair(monkeypatch):
    report = parse_heiwajima(DOC.encode())
    assert report.marks == {(5255, 12): ("A+", "◉", "▲", None)}
    session = Mock()
    session.execute.return_value = [(88, 6)]
    save = Mock()
    monkeypatch.setattr("boatrace_crawler.repositories.stadium._save_changes", save)
    monkeypatch.setattr(
        "boatrace_crawler.repositories.stadium._programs", lambda *_: {3: (5255, 12)}
    )
    assert save_heiwajima_marks(session, DAY, 1, report)
    assert save.call_args.args[4][0].entry_number == 3
    with pytest.raises(ValueError, match="対象節"):
        save_heiwajima_marks(session, date(2026, 11, 21), 1, report)
    monkeypatch.setattr(
        "boatrace_crawler.repositories.stadium._programs", lambda *_: {3: (5255, 13)}
    )
    with pytest.raises(ValueError, match="機番"):
        save_heiwajima_marks(session, DAY, 1, report)
