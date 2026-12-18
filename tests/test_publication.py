import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy import text

from boatrace_crawler.clients.base import FetchedBody
from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.database import make_engine, make_sessions
from boatrace_crawler.services.publication import publish_fetch, register_fetch
from boatrace_crawler.storage.raw_storage import read_raw, save_raw


@unittest.skipUnless(
    os.getenv("BOATRACE_TEST_MYSQL") == "1", "専用の MySQL テストスキーマが必要"
)
class PublicationTest(unittest.TestCase):
    def test_parallel_registration_and_publication_rollback(self):
        settings = DatabaseSettings()
        self.assertIn(
            settings.db_name, {"boatrace_phase2_test", "boatrace_phase34_test"}
        )
        engine = make_engine(settings)
        self.addCleanup(engine.dispose)
        sessions = make_sessions(engine)
        # DDL を伴わない独立した行を使い、例外後にもテストの観測行を片付ける。
        probe_day = date(2026, 12, 1)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            url = f"https://example.com/{uuid4().hex}"
            fetched = FetchedBody(url, b"fixture", datetime.now(UTC))
            snapshot = save_raw(root, "open_api", probe_day, fetched)
            other = save_raw(root, "open_api", probe_day, fetched)

            def cleanup():
                with engine.begin() as connection:
                    connection.execute(
                        text("DELETE FROM source_fetches WHERE source_url = :url"),
                        {"url": url},
                    )

            self.addCleanup(cleanup)

            with ThreadPoolExecutor(max_workers=3) as pool:
                ids = list(
                    pool.map(lambda _: register_fetch(sessions, snapshot), range(3))
                )
            self.assertEqual(len(set(ids)), 1)
            fetch_id = ids[0]
            other_id = register_fetch(sessions, other)
            self.assertNotEqual(other_id, fetch_id)
            with self.assertRaisesRegex(ValueError, "メタデータ"):
                register_fetch(sessions, replace(snapshot, body_sha256=b"0" * 32))

            def save(session):
                session.execute(
                    text("UPDATE source_fetches SET source_kind='probe' WHERE id=:id"),
                    {"id": other_id},
                )

            def fail_after_write(session):
                save(session)
                raise RuntimeError("rollback probe")

            def row():
                with engine.connect() as connection:
                    return connection.execute(
                        text(
                            "SELECT probe.source_kind, snapshot.fetched_at_utc, "
                            "snapshot.available_at_utc FROM source_fetches AS snapshot "
                            "JOIN source_fetches AS probe ON probe.id=:other_id "
                            "WHERE snapshot.id=:id"
                        ),
                        {"id": fetch_id, "other_id": other_id},
                    ).one()

            with self.assertRaisesRegex(RuntimeError, "rollback probe"):
                publish_fetch(sessions, fetch_id, fail_after_write)
            self.assertEqual(
                row(), ("open_api", fetched.fetched_at_utc.replace(tzinfo=None), None)
            )
            self.assertEqual(read_raw(root, snapshot), fetched.body)

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(
                    pool.map(
                        lambda _: publish_fetch(sessions, fetch_id, save), range(2)
                    )
                )
            self.assertEqual(sorted(results), [False, True])
            published = row()
            self.assertEqual(published.source_kind, "probe")
            self.assertIsNotNone(published.available_at_utc)
            self.assertFalse(publish_fetch(sessions, fetch_id, fail_after_write))
            self.assertEqual(register_fetch(sessions, snapshot), fetch_id)
            self.assertEqual(row(), published)
