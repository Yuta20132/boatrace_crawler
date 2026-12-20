from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import Engine, text

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.official import equipment_report_url, equipment_urls
from boatrace_crawler.parsers.equipment import (
    KINDS,
    Kind,
    parse_notice,
    parse_roster,
    parse_site_roster,
)
from boatrace_crawler.parsers.equipment_report import (
    EquipmentReport,
    parse_kiryu_report,
)
from boatrace_crawler.parsers.heiwajima import motor_roster
from boatrace_crawler.parsers.miyajima import parse_draw
from boatrace_crawler.parsers.open_api.models import JST
from boatrace_crawler.parsers.toda import parse_toda_report
from boatrace_crawler.repositories.attempts import finish
from boatrace_crawler.repositories.attempts import start as start_attempt
from boatrace_crawler.repositories.equipment import save_generation
from boatrace_crawler.repositories.source_fetch import is_published, mark_published
from boatrace_crawler.services.import_daily import check_day
from boatrace_crawler.services.locking import job_lock
from boatrace_crawler.services.publication import register_fetch
from boatrace_crawler.storage.raw_storage import (
    load_metadata,
    read_raw,
    save_raw,
    write_metadata,
)


def collect_equipment(
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    start: date,
    metadata: list[Path] | None = None,
    *,
    stadium: int = 24,
    kind: Kind | None = None,
) -> dict[str, int]:
    check_day(engine, start)
    urls = equipment_urls(start, stadium, kind)
    if metadata and len(metadata) != len(urls):
        raise ValueError(
            f"原文は {', '.join(urls)} の順に{len(urls)}件指定してください"
        )
    ids = {}
    attempts = {}
    bodies = {}
    received = {}
    with job_lock(engine, f"equipment:{engine.url.database}:{stadium}") as sessions:
        try:
            for i, (source, url) in enumerate(urls.items()):
                with sessions.begin() as session:
                    attempts[source] = start_attempt(
                        session, source, start, f"{source}:{stadium}", url
                    )
                    session.execute(
                        text(
                            "UPDATE collection_attempts SET stadium_number=:stadium WHERE id=:id"
                        ),
                        dict(id=attempts[source], stadium=stadium),
                    )
                if metadata:
                    raw = load_metadata(root, metadata[i], source)
                    if raw.source_url != url or Path(raw.raw_path).parts[:2] != (
                        source,
                        str(start),
                    ):
                        raise ValueError("原文のURLまたは対象日が一致しません")
                else:
                    raw = save_raw(root, source, start, fetcher.get(url), "html")
                    write_metadata(root, raw)
                ids[source] = register_fetch(sessions, raw)
                bodies[source] = read_raw(root, raw)
                received[source] = raw.fetched_at_utc.astimezone(JST).date()
            if stadium == 4:
                notice = "heiwajima_notice"
                source = "heiwajima_motor"
                rosters = {
                    "motor": (
                        source,
                        motor_roster(bodies[notice], bodies[source], start),
                    )
                }
            elif stadium == 17:
                notice = "miyajima_notice"
                source = "miyajima_draw"
                draw = parse_draw(
                    bodies[notice], bodies[source], start, received[source]
                )
                rosters = {k: (source, draw[k]) for k in KINDS}
            elif kind is not None:
                # 使用開始日と機材番号が同じ資料に掲載されている。
                notice = next(iter(urls))
                rosters = {
                    kind: (
                        notice,
                        parse_site_roster(bodies[notice], start, kind, stadium),
                    )
                }
            else:
                notice = "omura_notice"
                parse_notice(bodies[notice], start)
                rosters = {
                    k: (f"omura_{k}", parse_roster(bodies[f"omura_{k}"], start, k))
                    for k in KINDS
                }
            with sessions.begin() as session:
                published = [is_published(session, fid) for fid in ids.values()]
                if any(published) and not all(published):
                    raise ValueError("公開済みと未公開の原文が混在しています")
                if not any(published):
                    for k, (source, numbers) in rosters.items():
                        save_generation(
                            session,
                            start,
                            k,
                            numbers,
                            ids[source],
                            ids[notice],
                            stadium=stadium,
                        )
                    now = datetime.now(UTC).replace(tzinfo=None)
                    for fid in ids.values():
                        mark_published(session, fid, now)
                for source, attempt in attempts.items():
                    finish(
                        session,
                        attempt,
                        "skipped" if all(published) else "success",
                        fid=ids[source],
                        size=len(bodies[source]),
                        http=None if metadata else 200,
                    )
        except Exception as exc:
            with sessions.begin() as session:
                for source, attempt in attempts.items():
                    finish(
                        session,
                        attempt,
                        "failed",
                        fid=ids.get(source),
                        error=type(exc).__name__,
                    )
            raise
    return ids


def inspect_report(
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    day: date,
    stadium: int,
    kind: str,
    metadata: Path | None,
) -> tuple[int, EquipmentReport]:
    check_day(engine, day)
    source, url = equipment_report_url(stadium, kind, day)
    with job_lock(engine, f"equipment:{engine.url.database}:{stadium}") as sessions:
        if metadata:
            raw = load_metadata(root, metadata, source)
            if raw.source_url != url or Path(raw.raw_path).parts[:2] != (
                source,
                str(day),
            ):
                raise ValueError("原文のURLまたは対象日が一致しません")
        else:
            raw = save_raw(
                root, source, day, fetcher.get(url), "xml" if stadium == 2 else "html"
            )
            write_metadata(root, raw)
        fid = register_fetch(sessions, raw)
        parser = {1: parse_kiryu_report, 2: parse_toda_report}[stadium]
        report = parser(read_raw(root, raw), kind, day)
        # 世代確定に必要な情報が揃うまでは原文を未公開のまま残す。
        return fid, report
