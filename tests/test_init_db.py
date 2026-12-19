import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import init_db


class InitDbSqlTest(unittest.TestCase):
    def test_schema_preserves_percent_when_driver_formats_statements(self):
        schema = Path(__file__).resolve().parents[1] / "schema" / "boatrace.sql"
        executed = []
        connection = MagicMock()
        connection.exec_driver_sql.side_effect = lambda sql: executed.append(sql % ())
        engine = MagicMock()
        engine.connect.return_value.__enter__.return_value = connection
        inspector = MagicMock()
        inspector.get_table_names.return_value = []
        inspector.get_view_names.return_value = []

        with (
            patch.object(sys, "argv", ["init_db.py", str(schema)]),
            patch.dict(os.environ, {"DB_PASSWORD": "test"}),
            patch.object(init_db, "make_engine", return_value=engine),
            patch.object(init_db, "inspect", return_value=inspector),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(init_db.main(), 0)

        self.assertEqual(sum(sql.startswith("CREATE TABLE") for sql in executed), 28)
        self.assertTrue(any("0459は45.9%'" in sql for sql in executed))


if __name__ == "__main__":
    unittest.main()
