from datetime import UTC, date, datetime

import httpx
from sqlalchemy import Engine, text

from boatrace_crawler.clients.analysis import PROMPT_HASH, infer
from boatrace_crawler.services.import_daily import check_day
from boatrace_crawler.services.locking import job_lock


def analyze(
    engine: Engine, client: httpx.Client, day: date, stadium: int, model: str
) -> int:
    check_day(engine, day)
    if not model.strip() or len(model) > 128 or model.endswith(":latest"):
        raise ValueError("固定モデル版を指定してください")
    params = dict(day=day, s=stadium, model=model, digest=PROMPT_HASH)
    with job_lock(engine, f"analysis:{stadium}:{day}") as sessions:
        with sessions.begin() as session:
            pending = session.execute(
                text("""
            SELECT c.fetch_id,c.item_index,c.body FROM racer_comments c
            JOIN source_fetches f ON f.id=c.fetch_id
            WHERE c.page_date=:day AND c.stadium_number=:s AND f.available_at_utc IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM racer_comment_analyses a
                WHERE a.fetch_id=c.fetch_id AND a.item_index=c.item_index
                AND a.model_version=:model AND a.prompt_hash=:digest)
            ORDER BY c.fetch_id,c.item_index"""),
                params,
            ).all()
        for fid, idx, body in pending:
            scores = infer(client, model, body)
            # 発言ごとに確定し、停止後は未解析分から再開する。
            with sessions.begin() as session:
                session.execute(
                    text("""INSERT INTO racer_comment_analyses
                (fetch_id,item_index,model_version,prompt_hash,acceleration_score,
                 straight_score,turn_score,adjustment_planned,analyzed_at_utc)
                VALUES (:fid,:idx,:model,:digest,:acceleration_score,
                :straight_score,:turn_score,:adjustment_planned,:now)"""),
                    dict(
                        **params,
                        fid=fid,
                        idx=idx,
                        now=datetime.now(UTC).replace(tzinfo=None),
                        **scores.model_dump(),
                    ),
                )
    return len(pending)
