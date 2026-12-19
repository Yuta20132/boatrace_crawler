from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import Engine, text

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.official import equipment_urls
from boatrace_crawler.parsers.equipment import KINDS, parse_notice, parse_roster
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
) -> dict[str, int]:
    check_day(engine, start)
    urls = equipment_urls(start)
    if metadata and len(metadata) != len(urls):
        raise ValueError("原文は展望・モーター・ボートの順に3件指定してください")
    ids = {}
    attempts = {}
    bodies = {}
    with job_lock(engine, f"equipment:{engine.url.database}:24") as sessions:
        try:
            for i, (source, url) in enumerate(urls.items()):
                with sessions.begin() as session:
                    attempts[source] = start_attempt(
                        session, source, start, f"{source}:24", url
                    )
                    session.execute(
                        text(
                            "UPDATE collection_attempts SET stadium_number=24 WHERE id=:id"
                        ),
                        dict(id=attempts[source]),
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
            parse_notice(bodies["omura_notice"], start)
            rosters = {
                kind: parse_roster(bodies[f"omura_{kind}"], start, kind)
                for kind in KINDS
            }
            # 告知と両成績表の3原文を同時に公開する。
            with sessions.begin() as session:
                published = [is_published(session, fid) for fid in ids.values()]
                if any(published) and not all(published):
                    raise ValueError("公開済みと未公開の原文が混在しています")
                if not any(published):
                    for kind in KINDS:
                        save_generation(
                            session,
                            start,
                            kind,
                            rosters[kind],
                            ids[f"omura_{kind}"],
                            ids["omura_notice"],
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
