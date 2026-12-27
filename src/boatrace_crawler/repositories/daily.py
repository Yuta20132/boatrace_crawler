import json
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, MetaData, Table, case, func, select, text, tuple_
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.equipment import KINDS
from boatrace_crawler.parsers.open_api.models import JST, Race
from boatrace_crawler.repositories.equipment import generations
from boatrace_crawler.repositories.external import external_inputs
from boatrace_crawler.repositories.source_fetch import source_fetches
from boatrace_crawler.stadium_seed import STADIUM_FACTS, plan_stadium_fill

STADIUMS = "桐生 戸田 江戸川 平和島 多摩川 浜名湖 蒲郡 常滑 津 三国 びわこ 住之江 尼崎 鳴門 丸亀 児島 宮島 徳山 下関 若松 芦屋 福岡 唐津 大村".split()
UNITS = {
    "race_programs": ("race_id",),
    "entry_programs": ("race_id", "entry_number"),
    "entry_previews": ("race_id", "entry_number"),
    "race_weather": ("race_id", "phase"),
    "race_results": ("race_id",),
}
type Row = dict[str, Any]


def seed_stadiums(session: Session) -> None:
    session.execute(
        text(
            "INSERT INTO stadiums (stadium_number,name) VALUES (:n,:name) ON DUPLICATE KEY UPDATE stadium_number=stadium_number"
        ),
        [{"n": n, "name": name} for n, name in enumerate(STADIUMS, 1)],
    )
    # 既存の場名・水面登録は残し、確認済みの固定情報だけNULL列へ入れる。
    for fact in STADIUM_FACTS:
        row = (
            session.execute(
                text(
                    """SELECT official_name, prefecture, water_type, has_tide,
                    course_width_m, has_original_exhibition, reference_urls
                    FROM stadiums WHERE stadium_number=:n FOR UPDATE"""
                ),
                {"n": fact["stadium_number"]},
            )
            .mappings()
            .one()
        )
        updates, refs = plan_stadium_fill(dict(row), fact)
        current_refs = row["reference_urls"] or {}
        if isinstance(current_refs, str):
            current_refs = json.loads(current_refs)
        if not updates and refs == dict(current_refs):
            continue
        assignments = ", ".join(f"{key}=:{key}" for key in updates)
        prefix = f"{assignments}, " if assignments else ""
        session.execute(
            text(
                f"UPDATE stadiums SET {prefix}reference_urls=:refs WHERE stadium_number=:n"
            ),
            {
                **updates,
                "refs": json.dumps(refs, ensure_ascii=False),
                "n": fact["stadium_number"],
            },
        )


def _ensure(session: Session, table: Table, rows: list[Row]) -> None:
    if rows:
        key = next(iter(table.primary_key.columns))
        session.execute(insert(table).on_duplicate_key_update({key.name: key}), rows)


def _racers(
    session: Session,
    tables: dict[str, Table],
    day: date,
    races: list[Race],
    source: str,
) -> None:
    profiles = {}
    for race in races:
        for entry in race.entries:
            if entry.racer_number is not None:
                values = profiles.setdefault(entry.racer_number, {})
                if entry.racer_name:
                    values["name"] = entry.racer_name
                if entry.birthplace_number is not None:
                    values["birthplace_number"] = entry.birthplace_number
        if race.result:
            for result in race.result.entries:
                if result.racer_number is not None:
                    profiles.setdefault(result.racer_number, {})
    if not profiles:
        return
    master = tables["racers"]
    numbers = sorted(profiles)
    _ensure(session, master, [{"racer_number": n} for n in numbers])
    # 過去開催日の投入と期別プロフィールの上書きを避ける。
    ep = tables["entry_programs"].c
    r = tables["races"].c
    latest = dict(
        session.execute(
            select(ep.racer_number, func.max(r.race_date))
            .join_from(tables["entry_programs"], tables["races"], r.id == ep.race_id)
            .where(ep.racer_number.in_(numbers))
            .group_by(ep.racer_number)
        ).all()
    )
    updates = []
    for row in session.execute(
        select(master).where(
            master.c.racer_number.in_(numbers), master.c.profile_fetch_id.is_(None)
        )
    ).mappings():
        n = row["racer_number"]
        values = profiles[n]
        # 出走履歴がない既存マスタの非NULL値は由来を判断できない。
        current = latest.get(n)
        if current and (current > day or (current == day and source != "open_api")):
            continue
        changes = {
            k: v
            for k, v in values.items()
            if row[k] != v and (current or row[k] is None)
        }
        if changes:
            updates.append(
                {
                    "n": n,
                    "name": changes.get("name", row["name"]),
                    "birthplace": changes.get(
                        "birthplace_number", row["birthplace_number"]
                    ),
                }
            )
    if updates:
        session.execute(
            text(
                "UPDATE racers SET name=:name,birthplace_number=:birthplace WHERE racer_number=:n"
            ),
            updates,
        )


def _latest(
    session: Session,
    table: Table,
    ids: list[int],
    keys: tuple[str, ...],
    *,
    source: str | None,
    cutoff: datetime | None = None,
) -> dict[tuple, Row]:
    f = source_fetches.c
    order = [f.fetched_at_utc.desc(), f.id.desc()]
    filters = [
        table.c.race_id.in_(ids),
        f.available_at_utc.is_not(None),
    ]
    if source is None and table.name == "entry_previews" and cutoff is not None:
        # Rank across sources only when reading. Deduplication stays source-specific.
        complete = (
            table.c.exhibition_course.between(1, 6)
            & (table.c.exhibition_time_sec > 0)
            & table.c.exhibition_st.is_not(None)
        )
        order = [
            case((complete, 1), else_=0).desc(),
            f.available_at_utc.desc(),
            f.id.desc(),
        ]
    else:
        filters.append(f.source_kind == source)
    rank = func.row_number().over(
        partition_by=[table.c[k] for k in keys], order_by=order
    )
    if cutoff is not None:
        filters.extend([f.available_at_utc <= cutoff, f.fetched_at_utc <= cutoff])
        if table.name == "race_weather":
            filters.append(table.c.phase == "preview")
    ranked = (
        select(table, rank.label("version_rank"))
        .join(source_fetches, table.c.fetch_id == f.id)
        .where(*filters)
        .subquery()
    )
    rows = session.execute(
        select(*(ranked.c[c.name] for c in table.columns)).where(
            ranked.c.version_rank == 1
        )
    ).mappings()
    return {tuple(row[k] for k in keys): dict(row) for row in rows}


def _details(
    session: Session, table: Table, parents: dict[tuple, Row]
) -> dict[int, list[Row]]:
    grouped = defaultdict(list)
    versions = [(row["race_id"], row["fetch_id"]) for row in parents.values()]
    if versions:
        query = select(table).where(
            tuple_(table.c.race_id, table.c.fetch_id).in_(versions)
        )
        for row in session.execute(query).mappings():
            grouped[row["race_id"]].append(
                {k: v for k, v in row.items() if k not in ("race_id", "fetch_id")}
            )
    return grouped


def _save_results(
    session: Session,
    tables: dict[str, Table],
    by_id: dict[int, Race],
    fetch_id: int,
    source: str,
) -> None:
    parent = tables["race_results"]
    old = _latest(session, parent, list(by_id), UNITS["race_results"], source=source)
    entries = _details(session, tables["entry_results"], old)
    payouts = _details(session, tables["payouts"], old)
    pending = defaultdict(list)
    for rid, race in by_id.items():
        result = race.result
        if result is None:
            continue
        previous = old.get((rid,), {})
        values = result.model_dump(exclude={"entries", "payouts"})
        children = [e.model_dump() for e in result.entries]
        prizes = [p.model_dump() for p in result.payouts]
        # JSONの辞書順には依存せず、賭式ごとの配列添字を維持する。
        if (
            previous
            and all(previous[k] == v for k, v in values.items())
            and {e["entry_number"]: e for e in children}
            == {e["entry_number"]: e for e in entries[rid]}
            and {(p["bet_type"], p["item_index"]): p for p in prizes}
            == {(p["bet_type"], p["item_index"]): p for p in payouts[rid]}
        ):
            continue
        key = {"race_id": rid, "fetch_id": fetch_id}
        pending["race_results"].append(key | values)
        pending["entry_results"].extend(key | e for e in children)
        pending["payouts"].extend(key | p for p in prizes)
    for name, rows in pending.items():
        if rows:
            session.execute(tables[name].insert(), rows)


def _schema(session: Session) -> dict[str, Table]:
    metadata = MetaData()
    metadata.reflect(
        session.connection(),
        only=["racers", "races", "race_entries", *UNITS, "entry_results", "payouts"],
        resolve_fks=False,
    )
    tables = metadata.tables
    for name, column in [
        ("entry_previews", "parts"),
        ("race_results", "refund_entries"),
    ]:
        tables[name].c[column].type = JSON(none_as_null=True)
    return tables


def save_daily(
    session: Session,
    day: date,
    races: list[Race],
    fetch_id: int,
    *,
    night_basis: str | None = None,
) -> None:
    if set(session.scalars(text("SELECT stadium_number FROM stadiums"))) != set(
        range(1, 25)
    ):
        raise ValueError("24場の初期登録が必要です（seed-stadiums）")
    if not races:
        return
    source = session.scalar(
        select(source_fetches.c.source_kind).where(source_fetches.c.id == fetch_id)
    )
    # 現行スキーマの数値・JSON型をそのまま利用する。
    if "daily_schema" not in session.info:
        session.info["daily_schema"] = _schema(session)
    tables = session.info["daily_schema"]
    _racers(session, tables, day, races, source)
    table = tables["races"]
    _ensure(
        session,
        table,
        [
            {
                "race_date": day,
                "stadium_number": r.stadium_number,
                "race_number": r.race_number,
            }
            for r in races
        ],
    )
    ids = {
        (r.stadium_number, r.race_number): r.id
        for r in session.execute(select(table).where(table.c.race_date == day))
    }
    by_id = {ids[r.stadium_number, r.race_number]: r for r in races}
    _ensure(
        session,
        tables["race_entries"],
        [
            {"race_id": rid, "entry_number": e.entry_number}
            for rid, r in by_id.items()
            for e in (r.entries or r.previews or (r.result.entries if r.result else []))
        ],
    )
    units = defaultdict(list)
    equipment = {
        stadium: generations(session, day, stadium=stadium)
        for stadium in {r.stadium_number for r in races if r.entries}
        & {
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
        }
    }
    for rid, r in by_id.items():
        if source in ("results_v2", "raceresult"):
            units["race_weather"].extend(
                {"race_id": rid, **w.model_dump()} for w in r.weather
            )
            continue
        program = r.program.model_dump()
        if (
            r.program.closed_at_utc
            and r.program.closed_at_utc.astimezone(JST).hour >= 18
        ) or any(v in (r.program.title or "") for v in ("ナイター", "ミッドナイト")):
            program.update(is_night=True, night_basis="inferred")
        else:
            program.update(is_night=None, night_basis=None)
        if program["closed_at_utc"] is not None:
            program["closed_at_utc"] = program["closed_at_utc"].replace(tzinfo=None)
        if night_basis is not None:
            program.update(is_night=True, night_basis=night_basis)
        if source != "beforeinfo":
            units["race_programs"].append({"race_id": rid, **program})
        for name, items in [
            ("entry_programs", r.entries),
            ("entry_previews", r.previews),
            ("race_weather", r.weather),
        ]:
            for item in items:
                values = item.model_dump()
                if name == "entry_programs" and r.stadium_number in equipment:
                    for kind in KINDS:
                        match = equipment[r.stadium_number].get(
                            (kind, values[f"{kind}_number"])
                        )
                        if match:
                            values[f"{kind}_id"] = match[0]
                if name == "entry_previews":
                    values["propeller_changed"] = (
                        True
                        if values["propeller_label"] == "新"
                        else False
                        if source == "beforeinfo" and values["propeller_label"] is None
                        else None
                    )
                    parts = values["parts"]
                    values["parts_changed_count"] = (
                        sum(p["quantity"] for p in parts)
                        if parts is not None
                        and all(type(p.get("quantity")) is int for p in parts)
                        else None
                    )
                units[name].append({"race_id": rid, **values})
    for name, rows in units.items():
        if not rows:
            continue
        keys = UNITS[name]
        old = _latest(session, tables[name], list(by_id), keys, source=source)
        changed = []
        for row in rows:
            previous = old.get(tuple(row[k] for k in keys))
            # 機材世代の照合結果だけでは番組の改訂版を作らない。
            if previous is None or any(
                previous[k] != v
                for k, v in row.items()
                if k not in ("motor_id", "boat_id")
            ):
                changed.append({**row, "fetch_id": fetch_id})
        if changed:
            session.execute(tables[name].insert(), changed)
    _save_results(session, tables, by_id, fetch_id, source)
    if source in ("open_api", "archive", "archive_zip", "programs_v3"):
        _meeting_grades(session, day, fetch_id)


def _meeting_grades(session: Session, day: date, fetch_id: int) -> None:
    # 節が既にある日だけ、同一節で一意な Open API のグレードコードを meetings に書く。
    rows = session.execute(
        text("""SELECT r.meeting_id, p.grade_number FROM races r
        JOIN race_programs p ON p.race_id=r.id AND p.fetch_id=:fid
        WHERE r.race_date=:day AND r.meeting_id IS NOT NULL AND p.grade_number IS NOT NULL"""),
        dict(day=day, fid=fetch_id),
    ).all()
    grades: dict[int, set[int]] = {}
    for meeting_id, grade in rows:
        grades.setdefault(meeting_id, set()).add(grade)
    for meeting_id, values in grades.items():
        if len(values) == 1:
            session.execute(
                text(
                    "UPDATE meetings SET grade_number=:grade WHERE id=:mid AND (grade_number IS NULL OR grade_number=:grade)"
                ),
                dict(grade=next(iter(values)), mid=meeting_id),
            )


def pre_race_observations(
    session: Session, race_id: int, at: datetime, *, include_external: bool = False
) -> dict[str, list[Row]]:
    """予測時点で公開済みの番組・展示・展示気象を観測単位で返す。"""
    if at.utcoffset() is None:
        raise ValueError("予測時刻にはタイムゾーンが必要です")
    cutoff = at.astimezone(UTC).replace(tzinfo=None)
    names = ["race_programs", "entry_programs", "entry_previews", "race_weather"]
    metadata = MetaData()
    metadata.reflect(session.connection(), only=names, resolve_fks=False)
    result = {}
    for name in names:
        priority = (
            ("open_api", "archive", "archive_zip", "racelist", "programs_v3")
            if name in ("race_programs", "entry_programs")
            else ("open_api", "archive", "archive_zip", "beforeinfo")
        )
        selected = {}
        if name == "entry_previews":
            priority = (None,)
        for source in priority:
            rows = _latest(
                session,
                metadata.tables[name],
                [race_id],
                UNITS[name],
                source=source,
                cutoff=cutoff,
            )
            for key, row in rows.items():
                if key not in selected:
                    selected[key] = {
                        **row,
                        "field_fetch_ids": {
                            k: row["fetch_id"] for k, v in row.items() if v is not None
                        },
                    }
                    continue
                current = selected[key]
                # 展示と気象は観測時点を混在させない。選手交代時も補完しない。
                if name == "entry_programs":
                    if (
                        current["racer_number"] is None
                        or current["racer_number"] != row["racer_number"]
                    ):
                        continue
                elif name == "race_programs":
                    if (
                        current["closed_at_utc"] is not None
                        and row["closed_at_utc"] is not None
                        and current["closed_at_utc"] != row["closed_at_utc"]
                    ):
                        continue
                else:
                    continue
                for field, value in row.items():
                    if current[field] is None and value is not None:
                        current[field] = value
                        current["field_fetch_ids"][field] = row["fetch_id"]
        if name == "entry_programs" and selected:
            # 番組取得後に判明した世代は、予測時点で公開済みの資料から再照合する。
            race = session.execute(
                text(
                    "SELECT race_date, stadium_number FROM races WHERE id=:rid AND stadium_number IN (3,4,5,6,8,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24)"
                ),
                dict(rid=race_id),
            ).first()
            if race:
                equipment = generations(
                    session, race.race_date, cutoff, stadium=race.stadium_number
                )
                for row in selected.values():
                    for kind in KINDS:
                        field = f"{kind}_id"
                        match = equipment.get((kind, row[f"{kind}_number"]))
                        row[field] = match[0] if match else None
                        row["field_fetch_ids"].pop(field, None)
                        if match:
                            row["field_fetch_ids"][field] = match[1]
        result[name] = list(selected.values())
    if include_external:
        race = session.execute(
            text("SELECT stadium_number,race_date FROM races WHERE id=:rid"),
            dict(rid=race_id),
        ).one()
        racers = {entry["racer_number"] for entry in result["entry_programs"]}
        result.update(
            external_inputs(
                session, race.stadium_number, race.race_date, race_id, racers, cutoff
            )
        )
    return result


def result_observation(session: Session, race_id: int, at: datetime) -> Row | None:
    """検証用に同じ版の結果一式を返す。事前入力からは呼び出さない。"""
    if at.utcoffset() is None:
        raise ValueError("タイムゾーンが必要です")
    tables = _schema(session)
    cutoff = at.astimezone(UTC).replace(tzinfo=None)
    for source in ("open_api", "archive", "archive_zip", "raceresult", "results_v2"):
        parents = _latest(
            session,
            tables["race_results"],
            [race_id],
            ("race_id",),
            source=source,
            cutoff=cutoff,
        )
        if parents:
            return {
                **parents[(race_id,)],
                "source_kind": source,
                "entries": _details(session, tables["entry_results"], parents)[race_id],
                "payouts": _details(session, tables["payouts"], parents)[race_id],
            }
    return None
