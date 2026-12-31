from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.jobs import collect
from boatrace_crawler.jobs.runner import JobReport
from boatrace_crawler.parsers.official import UnconfirmedMeetingEnd, parse_official
from boatrace_crawler.services import official

# 保存済みの2026年12月ページと同じ表示範囲。節の開始・表示終了もその原文の値。
DEC_HEADERS = [
    27,
    28,
    29,
    30,
    1,
    2,
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    14,
    15,
    16,
    17,
    18,
    19,
    20,
    21,
    22,
    23,
    24,
    25,
    26,
    27,
    28,
    29,
    30,
    31,
    1,
    2,
    3,
    4,
]
# 翌月ページは未保存。確認用の表示範囲だけをfixtureで置く。
JAN_HEADERS = [27, 28, 29, 30, 31, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
TITLE_19 = "下関市議会議長杯争奪クリスタルカップお正月特選"
TITLE_15 = "市長杯争奪　ＢＯＡＴＲＡＣＥまるがめ大賞"
DAY_29 = date(2026, 12, 29)
DAY_30 = date(2026, 12, 30)
DEC_URL = "https://www.boatrace.jp/owpc/pc/race/monthlyschedule?ym=202612"
JAN_URL = "https://www.boatrace.jp/owpc/pc/race/monthlyschedule?ym=202701"


def _page(headers: list[int], rows: str) -> bytes:
    heads = "".join(f"<th>{d}</th>" for d in headers)
    return (
        f"<table><thead><tr><th>場</th>{heads}</tr></thead><tbody>{rows}</tbody></table>"
    ).encode()


def _row(stadium: int, cells: str) -> str:
    return (
        f'<tr><th><a href="/owpc/pc/data/stadium?jcd={stadium:02d}">場</a></th>'
        f"{cells}</tr>"
    )


def _meeting(stadium: int, title: str, hd: str, colspan: int) -> str:
    return (
        f'<td colspan="{colspan}" class="is-gradeColorIppan">'
        f'<a href="/owpc/pc/race/raceindex?jcd={stadium:02d}&amp;hd={hd}">{title}</a></td>'
    )


def december_page(day: date) -> bytes:
    if day == DAY_29:
        cells = "<td></td>" * 32 + _meeting(19, TITLE_19, "20261229", 7)
        return _page(DEC_HEADERS, _row(19, cells))
    rows = _row(15, "<td></td>" * 33 + _meeting(15, TITLE_15, "20261230", 6))
    rows += _row(19, "<td></td>" * 32 + _meeting(19, TITLE_19, "20261230", 7))
    return _page(DEC_HEADERS, rows)


def january_page(day: date, *, end_day: int, title_19: str = TITLE_19) -> bytes:
    # 12/29開始なら12/27-28の2日、12/30開始の15は3日空ける。
    def span(start: date) -> int:
        return (date(2027, 1, end_day) - start).days + 1

    tail = 10 - end_day
    if day == DAY_29:
        cells = (
            "<td></td>" * 2
            + _meeting(19, title_19, "20261229", span(DAY_29))
            + "<td></td>" * tail
        )
        return _page(JAN_HEADERS, _row(19, cells))
    rows = _row(
        15,
        "<td></td>" * 3
        + _meeting(15, TITLE_15, "20261230", span(DAY_30))
        + "<td></td>" * tail,
    )
    rows += _row(
        19,
        "<td></td>" * 2
        + _meeting(19, title_19, "20261230", span(DAY_29))
        + "<td></td>" * tail,
    )
    return _page(JAN_HEADERS, rows)


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(
            text(
                "CREATE TABLE source_fetches (id INTEGER PRIMARY KEY, fetched_at_utc TEXT, available_at_utc TEXT)"
            )
        )
        c.execute(
            text(
                """CREATE TABLE collection_attempts (id INTEGER PRIMARY KEY, source_kind TEXT, target TEXT,
                target_date DATE, source_url TEXT, status TEXT, started_at_utc TEXT, finished_at_utc TEXT,
                fetch_id INT, stadium_number INT, race_number INT, http_status INT,
                response_size_bytes INT, error_message TEXT)"""
            )
        )
    yield engine
    engine.dispose()


@pytest.fixture
def saved(engine, monkeypatch):
    rows: list[tuple[int, date | None, date | None, int]] = []

    @contextmanager
    def lock(engine, key, also=()):
        yield sessionmaker(engine)

    def register(sessions, raw):
        with sessions.begin() as s:
            return s.execute(
                text("INSERT INTO source_fetches(fetched_at_utc) VALUES ('2026-12-29')")
            ).lastrowid

    def publish(sessions, fid, save):
        with sessions.begin() as s:
            save(s)
            s.execute(
                text(
                    "UPDATE source_fetches SET available_at_utc='2026-12-29' WHERE id=:f"
                ),
                dict(f=fid),
            )
        return True

    monkeypatch.setattr(official, "job_lock", lock)
    monkeypatch.setattr(official, "register_fetch", register)
    monkeypatch.setattr(official, "publish_fetch", publish)
    monkeypatch.setattr(
        official,
        "save_official",
        lambda s, day, stadium, page, obs, fid: rows.append(
            (stadium, obs.start, obs.end, fid)
        ),
    )
    return rows


class Fetch:
    def __init__(self, pages: dict[str, bytes]):
        self.pages = pages
        self.urls: list[str] = []

    def get(self, url: str) -> FetchedBody:
        self.urls.append(url)
        if url not in self.pages:
            raise OSError("next month schedule missing")
        return FetchedBody(url, self.pages[url], datetime.now(UTC))


def test_truncated_december_page_is_not_accepted():
    with pytest.raises(
        UnconfirmedMeetingEnd, match="開催節の両端を確認できません"
    ) as caught:
        parse_official(december_page(DAY_29), DAY_29, 19, None, "meeting_schedule")
    assert caught.value.obs.start == DAY_29
    assert caught.value.obs.end == date(2027, 1, 4)
    assert caught.value.obs.title == TITLE_19


@pytest.mark.parametrize(
    ("day", "stadiums", "end_day"),
    [
        (DAY_29, [19], 6),
        (DAY_30, [15, 19], 6),
    ],
)
def test_next_month_continues_meeting(
    engine, saved, tmp_path: Path, day, stadiums, end_day
):
    fetch = Fetch(
        {
            DEC_URL: december_page(day),
            JAN_URL: january_page(day, end_day=end_day),
        }
    )
    result = official.collect_meeting_schedules(engine, tmp_path, fetch, day, stadiums)
    assert fetch.urls == [DEC_URL, JAN_URL]
    assert result.errors == {}
    assert result.fetch_count == 2
    assert [(s, start, end) for s, start, end, _ in saved] == [
        (s, DAY_29 if s == 19 else DAY_30, date(2027, 1, end_day)) for s in stadiums
    ]
    assert all(fid == result.fetched for *_, fid in saved)


@pytest.mark.parametrize("day,stadiums", [(DAY_29, [19]), (DAY_30, [15, 19])])
def test_next_month_confirms_meeting_ends_on_displayed_day(
    engine, saved, tmp_path: Path, day, stadiums
):
    fetch = Fetch(
        {
            DEC_URL: december_page(day),
            JAN_URL: january_page(day, end_day=4),
        }
    )
    result = official.collect_meeting_schedules(engine, tmp_path, fetch, day, stadiums)
    assert fetch.urls == [DEC_URL, JAN_URL]
    assert result.errors == {}
    assert [(s, end) for s, _, end, _ in saved] == [
        (s, date(2027, 1, 4)) for s in stadiums
    ]


def test_missing_next_month_still_fails(engine, saved, tmp_path: Path):
    fetch = Fetch({DEC_URL: december_page(DAY_29)})
    result = official.collect_meeting_schedules(engine, tmp_path, fetch, DAY_29, [19])
    assert fetch.urls == [DEC_URL, JAN_URL]
    assert 19 in result.errors
    assert str(result.errors[19]) == "開催節の両端を確認できません"
    assert saved == []
    assert 19 not in result.fetches


def test_mismatched_next_month_still_fails(engine, saved, tmp_path: Path):
    fetch = Fetch(
        {
            DEC_URL: december_page(DAY_29),
            JAN_URL: january_page(DAY_29, end_day=6, title_19="別の開催"),
        }
    )
    result = official.collect_meeting_schedules(engine, tmp_path, fetch, DAY_29, [19])
    assert 19 in result.errors
    assert saved == []


def test_next_month_still_truncated_fails(engine, saved, tmp_path: Path):
    # 翌月の表示最終日まで続く場合は、実終了を確認できない。
    truncated = _page(
        JAN_HEADERS,
        _row(19, "<td></td>" * 2 + _meeting(19, TITLE_19, "20261229", 13)),
    )
    fetch = Fetch({DEC_URL: december_page(DAY_29), JAN_URL: truncated})
    result = official.collect_meeting_schedules(engine, tmp_path, fetch, DAY_29, [19])
    assert 19 in result.errors
    assert saved == []


def test_job_counts_next_month_fetch(engine, saved, tmp_path: Path):
    fetch = Fetch(
        {
            DEC_URL: december_page(DAY_29),
            JAN_URL: january_page(DAY_29, end_day=4),
        }
    )
    report = JobReport("morning-program", DAY_29, datetime.now(UTC))
    collect.fetch_meeting_schedules(report, engine, tmp_path, fetch, DAY_29, [19])
    assert (report.fetched, report.registered, report.failed) == (2, 1, 0)
