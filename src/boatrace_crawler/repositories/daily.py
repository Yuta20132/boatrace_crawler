from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, MetaData, Table, func, select, text, tuple_
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from boatrace_crawler.parsers.open_api.models import Race
from boatrace_crawler.repositories.source_fetch import source_fetches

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


def _ensure(session: Session, table: Table, rows: list[Row]) -> None:
    if rows:
        key = next(iter(table.primary_key.columns))
        session.execute(insert(table).on_duplicate_key_update({key.name: key}), rows)


def _racers(
    session: Session, tables: dict[str, Table], day: date, races: list[Race]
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
        if current and current > day:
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
    cutoff: datetime | None = None,
) -> dict[tuple, Row]:
    f = source_fetches.c
    rank = func.row_number().over(
        partition_by=[table.c[k] for k in keys],
        order_by=(f.fetched_at_utc.desc(), f.id.desc()),
    )
    filters = [table.c.race_id.in_(ids), f.available_at_utc.is_not(None)]
    if cutoff is not None:
        filters.append(f.available_at_utc <= cutoff)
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
    session: Session, tables: dict[str, Table], by_id: dict[int, Race], fetch_id: int
) -> None:
    parent = tables["race_results"]
    old = _latest(session, parent, list(by_id), UNITS["race_results"])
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


def save_daily(session: Session, day: date, races: list[Race], fetch_id: int) -> None:
    if set(session.scalars(text("SELECT stadium_number FROM stadiums"))) != set(
        range(1, 25)
    ):
        raise ValueError("24場の初期登録が必要です（seed-stadiums）")
    if not races:
        return
    # 現行スキーマの数値・JSON型をそのまま利用する。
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
    _racers(session, tables, day, races)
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
            for e in r.entries
        ],
    )
    units = defaultdict(list)
    for rid, r in by_id.items():
        program = r.program.model_dump()
        if program["closed_at_utc"] is not None:
            program["closed_at_utc"] = program["closed_at_utc"].replace(tzinfo=None)
        units["race_programs"].append({"race_id": rid, **program})
        for name, items in [
            ("entry_programs", r.entries),
            ("entry_previews", r.previews),
            ("race_weather", r.weather),
        ]:
            units[name].extend({"race_id": rid, **item.model_dump()} for item in items)
    for name, rows in units.items():
        if not rows:
            continue
        keys = UNITS[name]
        old = _latest(session, tables[name], list(by_id), keys)
        changed = []
        for row in rows:
            previous = old.get(tuple(row[k] for k in keys))
            if previous is None or any(previous[k] != v for k, v in row.items()):
                changed.append({**row, "fetch_id": fetch_id})
        if changed:
            session.execute(tables[name].insert(), changed)
    _save_results(session, tables, by_id, fetch_id)


def pre_race_observations(
    session: Session, race_id: int, at: datetime
) -> dict[str, list[Row]]:
    """予測時点で公開済みの番組・展示・展示気象を観測単位で返す。"""
    if at.utcoffset() is None:
        raise ValueError("予測時刻にはタイムゾーンが必要です")
    cutoff = at.astimezone(UTC).replace(tzinfo=None)
    names = ["race_programs", "entry_programs", "entry_previews", "race_weather"]
    metadata = MetaData()
    metadata.reflect(session.connection(), only=names, resolve_fks=False)
    return {
        name: list(
            _latest(
                session, metadata.tables[name], [race_id], UNITS[name], cutoff=cutoff
            ).values()
        )
        for name in names
    }
