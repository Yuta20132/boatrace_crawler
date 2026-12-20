import json
from decimal import Decimal
from pathlib import Path

from boatrace_crawler.repositories.daily import STADIUMS
from boatrace_crawler.stadium_seed import (
    FILLABLE,
    STADIUM_FACTS,
    UNSEEDED,
    plan_stadium_fill,
)

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "stadium_seed.json").read_text()
)


def test_catalog_matches_fixture():
    assert [fact["name"] for fact in STADIUM_FACTS] == STADIUMS
    assert len(FIXTURE) == 24
    for fact, expected in zip(STADIUM_FACTS, FIXTURE, strict=True):
        assert fact["stadium_number"] == expected["stadium_number"]
        for field in (
            "name",
            "official_name",
            "prefecture",
            "water_type",
            "has_tide",
            "has_original_exhibition",
            "latitude",
            "longitude",
            "course_direction_deg",
            "sources",
        ):
            assert fact[field] == expected[field]
        width = fact["course_width_m"]
        assert (None if width is None else str(width)) == expected["course_width_m"]
        for field in FILLABLE:
            if fact[field] is None:
                assert field not in fact["sources"]
            else:
                assert fact["sources"][field].startswith(("https://", "http://"))
        for field in UNSEEDED:
            assert fact[field] is None


def test_unconfirmed_columns_stay_null():
    amagasaki = STADIUM_FACTS[12]
    edogawa = STADIUM_FACTS[2]
    assert amagasaki["name"] == "尼崎"
    assert amagasaki["course_width_m"] is None
    assert edogawa["name"] == "江戸川"
    assert edogawa["has_original_exhibition"] is None
    assert STADIUM_FACTS[0]["course_width_m"] == Decimal("57.5")
    assert STADIUM_FACTS[9]["course_width_m"] == Decimal("62")
    assert STADIUM_FACTS[21]["course_width_m"] == Decimal("63.75")


def test_fill_keeps_existing_values():
    fact = STADIUM_FACTS[23]
    empty = {field: None for field in FILLABLE} | {"reference_urls": None}
    updates, refs = plan_stadium_fill(empty, fact)
    assert updates["official_name"] == "大村ボートレース場"
    assert updates["water_type"] == "sea"
    assert updates["has_tide"] is True
    assert refs["course_width_m"] == fact["sources"]["course_width_m"]

    kept = {
        "official_name": "手入力の正式名",
        "prefecture": "長崎県",
        "water_type": "fresh",
        "has_tide": 0,
        "course_width_m": Decimal("58.00"),
        "has_original_exhibition": 1,
        "reference_urls": {"water_type": "https://example.org/manual"},
    }
    updates, refs = plan_stadium_fill(kept, fact)
    assert "official_name" not in updates
    assert "water_type" not in updates
    assert "has_tide" not in updates
    assert refs["water_type"] == "https://example.org/manual"
    assert refs["prefecture"] == fact["sources"]["prefecture"]
    again, again_refs = plan_stadium_fill(
        {**kept, **updates, "reference_urls": refs}, fact
    )
    assert again == {}
    assert again_refs == refs
