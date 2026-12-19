import json
import os
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from boatrace_crawler.clients.analysis import Analysis, infer
from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.tide import tide_url
from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.database import make_engine
from boatrace_crawler.parsers.tide import hourly_tides
from boatrace_crawler.repositories.external import (
    Surface,
    external_inputs,
    save_surface,
)
from boatrace_crawler.services.analysis import analyze
from boatrace_crawler.services.official import collect_official_page

DAY = date(2026, 11, 2)
LINE = b" -1  0   " + b" 11" * 21 + b"2611 2TK" + b"9999999" * 8 + b"\n"
SCORES = dict(
    acceleration_score=0, straight_score=-2, turn_score=None, adjustment_planned=False
)


def test_tide():
    values = hourly_tides(LINE, DAY, "TK")
    assert len(values) == 24
    assert min(values) == datetime(2026, 11, 1, 15)
    assert list(values.values())[:3] == [-1, 0, None]
    assert tide_url(DAY, "TK", "observed").endswith(
        "/genbo/2026/202611/hry202611TK.txt"
    )
    assert tide_url(DAY, "TK", "predicted").endswith("/suisan/txt/2026/TK.txt")


@pytest.mark.parametrize(
    "bad",
    [
        LINE * 2,
        LINE[1:],
        LINE.replace(b"TK", b"XX"),
        LINE.replace(b"11 2", b"11 3"),
        LINE.replace(b" -1", b"---"),
    ],
)
def test_tide_invalid(bad):
    with pytest.raises(ValueError):
        hourly_tides(bad, DAY, "TK")


@pytest.mark.parametrize(
    "bad",
    [
        dict(straight_score=3),
        dict(turn_score=True),
        dict(adjustment_planned=1),
        dict(result=1),
    ],
)
def test_invalid_scores(bad):
    with pytest.raises(ValueError):
        Analysis.model_validate(SCORES | bad)


def test_surface():
    for field in [
        dict(has_tide=1),
        dict(course_direction_deg=360),
        dict(water_type="unknown"),
    ]:
        with pytest.raises(ValueError):
            Surface(stadium_number=24, source="https://example.org", **field)


def completion(request):
    assert json.loads(request.content)["messages"][1]["content"] in (
        "直前 普通",
        "レース後 良い",
    )
    return httpx.Response(
        200,
        json={
            "model": "test-v1",
            "choices": [
                {"finish_reason": "stop", "message": {"content": json.dumps(SCORES)}}
            ],
        },
    )


def test_model_version():
    with httpx.Client(
        base_url="http://localhost", transport=httpx.MockTransport(completion)
    ) as client:
        with pytest.raises(ValueError):
            infer(client, "other", "直前 普通")


@pytest.mark.skipif(
    os.getenv("BOATRACE_TEST_MYSQL") != "1"
    or os.getenv("DB_NAME") != "boatrace_phase8_test",
    reason="Phase 8専用MySQL",
)
def test_external_mysql(tmp_path):
    engine = make_engine(DatabaseSettings())
    assert engine.url.database == "boatrace_phase8_test"
    with Session(engine) as s:
        save_surface(
            s,
            Surface(stadium_number=24, source="https://example.org/a", has_tide=False),
        )
        save_surface(
            s,
            Surface(
                stadium_number=24,
                source="https://example.org/b",
                course_direction_deg=0,
            ),
        )
        refs = s.scalar(
            text("SELECT reference_urls FROM stadiums WHERE stadium_number=24")
        )
        assert json.loads(refs)["has_tide"] == "https://example.org/a"
        s.rollback()
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=LINE))
    ) as client:
        for kind in ("observed", "predicted"):
            args = (
                engine,
                tmp_path,
                HttpFetcher(client),
                DAY,
                24,
                None,
                f"jma_{kind}_24",
            )
            fid = collect_official_page(*args, tide=("TK", kind))
            meta = next(tmp_path.rglob(f"jma_{kind}_24/*/*.meta.json"))
            assert collect_official_page(*args, tide=("TK", kind), metadata=meta) == fid
            with engine.begin() as c:
                assert (
                    c.scalar(
                        text(
                            "SELECT COUNT(*) FROM tide_observations WHERE fetch_id=:f"
                        ),
                        dict(f=fid),
                    )
                    == 24
                )
                c.execute(
                    text(
                        "UPDATE source_fetches SET fetched_at_utc='2026-11-01 12:00',available_at_utc='2026-11-01 15:00' WHERE id=:f"
                    ),
                    dict(f=fid),
                )
    with Session(engine) as s:
        tides = external_inputs(s, 24, DAY, 1, set(), datetime(2026, 11, 1, 15))[
            "tide_observations"
        ]
        assert len(tides) == 25
        assert {t["datum"] for t in tides} == {"潮位表基準面", "観測基準面"}
    html = """<title>ボートレース大村</title><table><tr><th>選手名</th><th>コメント</th><th>モーター</th><th>過去コメント</th></tr>
<tr><td><a href="?toban=4001">選手</a></td><td>直前 普通<br><font color="red">レース後 良い</font></td><td></td>
<td><a href="comment_past.php?day=20261102&num=4001"></a></td></tr></table>"""
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, content=html.encode())
        )
    ) as client:
        fid = collect_official_page(
            engine, tmp_path, HttpFetcher(client), DAY, 24, None, "omura_comments"
        )
    with httpx.Client(
        base_url="http://localhost", transport=httpx.MockTransport(completion)
    ) as client:
        assert analyze(engine, client, DAY, 24, "test-v1") == 2
        assert analyze(engine, client, DAY, 24, "test-v1") == 0
    with Session(engine) as s:
        finish = s.scalar(
            text(
                "SELECT analyzed_at_utc FROM racer_comment_analyses WHERE fetch_id=:f AND item_index=0"
            ),
            dict(f=fid),
        )

        def selected(at):
            return [
                r
                for r in external_inputs(s, 24, DAY, 1, {4001}, at)[
                    "racer_comment_analyses"
                ]
                if r["fetch_id"] == fid
            ]

        assert not selected(finish - timedelta(microseconds=1))
        assert len(selected(finish)) == 1
        assert len(selected(datetime.now(UTC).replace(tzinfo=None))) == 1
        s.execute(
            text("UPDATE source_fetches SET available_at_utc=NULL WHERE id=:f"),
            dict(f=fid),
        )
        assert not selected(finish)
    engine.dispose()
