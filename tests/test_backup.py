import gzip
import json
import os
import sys
from datetime import date
from pathlib import Path

import pytest

from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.jobs.backup import (
    BackupClientError,
    backup,
    dump_database,
    restore_database,
)
from boatrace_crawler.jobs.runner import run_job

PASSWORD = "s3cret-pass"
PAYLOAD = b"-- dump\n" + b"INSERT INTO t VALUES (1);\n" * 100_000

FAKE_CLIENT = """
import json, os, sys
from pathlib import Path

name = Path(sys.argv[0]).name
root = Path(os.environ["FAKE_ROOT"])
flavor = os.environ.get("FAKE_FLAVOR", "mariadb")
args = sys.argv[1:]
if args == ["--version"]:
    if flavor == "mariadb":
        print(f"{name} from 11.8.9-MariaDB, client 10.20")
    else:
        print(f"{name}  Ver 8.0.46 for Linux on x86_64 (MySQL Community Server - GPL)")
    sys.exit(0)
(root / f"{name}.args").write_text(json.dumps(args))
if flavor == "mysql" and "--skip-ssl-verify-server-cert" in args:
    sys.stderr.write("unknown option")
    sys.exit(7)
if flavor == "mariadb" and "--skip-ssl-verify-server-cert" not in args:
    sys.stderr.write("TLS/SSL error: self-signed certificate in certificate chain")
    sys.exit(2)
failure = os.environ.get("FAKE_FAIL")
if name == "mysqldump":
    if "-D" in args or args[-1] != "boatrace":
        sys.stderr.write("bad database argument")
        sys.exit(3)
    sys.stdout.buffer.write((root / "payload").read_bytes())
    sys.stdout.flush()
else:
    if failure is None:
        (root / "restored").write_bytes(sys.stdin.buffer.read())
if failure is not None:
    sys.stderr.write(failure)
    sys.exit(2)
"""


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "fake"
    root.mkdir()
    (root / "payload").write_bytes(PAYLOAD)
    for name in ("mysqldump", "mysql"):
        client = root / name
        client.write_text(f"#!{sys.executable}\n{FAKE_CLIENT}")
        client.chmod(0o755)
    monkeypatch.setenv("PATH", f"{root}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_ROOT", str(root))
    monkeypatch.delenv("FAKE_FAIL", raising=False)
    monkeypatch.delenv("FAKE_FLAVOR", raising=False)
    return root


def _settings() -> DatabaseSettings:
    return DatabaseSettings(
        _env_file=None,
        db_host="shared-mysql",
        db_port=3306,
        db_name="boatrace",
        db_user="boatrace_user",
        db_password=PASSWORD,
    )


def _args(root: Path, name: str) -> list[str]:
    return json.loads((root / f"{name}.args").read_text())


@pytest.mark.parametrize("flavor", ["mariadb", "mysql"])
def test_dump_and_restore_stream_for_both_clients(
    fake: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flavor: str
):
    monkeypatch.setenv("FAKE_FLAVOR", flavor)
    dump = tmp_path / "backup" / "boatrace.sql.gz"

    dump_database(_settings(), dump)

    assert gzip.decompress(dump.read_bytes()) == PAYLOAD
    assert list(dump.parent.iterdir()) == [dump]
    dumped = _args(fake, "mysqldump")
    assert dumped[-1] == "boatrace"
    assert "-D" not in dumped
    assert "--databases" not in dumped
    assert "--no-tablespaces" in dumped
    assert ("--skip-ssl-verify-server-cert" in dumped) == (flavor == "mariadb")
    assert PASSWORD not in " ".join(dumped)

    restore_database(_settings(), dump, "boatrace_backup_verify")

    assert (fake / "restored").read_bytes() == PAYLOAD
    restored = _args(fake, "mysql")
    assert restored[restored.index("-D") + 1] == "boatrace_backup_verify"
    assert ("--skip-ssl-verify-server-cert" in restored) == (flavor == "mariadb")
    assert PASSWORD not in " ".join(restored)


def test_dump_failure_reports_redacted_stderr(
    fake: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv(
        "FAKE_FAIL",
        f"mysqldump: Got error: 1045: Access denied {PASSWORD}\n"
        "MYSQL_PWD=other-secret mysql://user:url-secret@host/db\n",
    )
    dump = tmp_path / "boatrace.sql.gz"
    dump.write_bytes(b"previous")

    with pytest.raises(BackupClientError) as caught:
        dump_database(_settings(), dump)

    message = str(caught.value)
    assert "mysqldump に失敗しました (exit=2)" in message
    assert "Access denied" in message
    for secret in (PASSWORD, "other-secret", "url-secret"):
        assert secret not in message
    assert "\n" not in message
    assert dump.read_bytes() == b"previous"
    assert not (tmp_path / "boatrace.sql.gz.tmp").exists()


def test_dump_failure_truncates_long_stderr(
    fake: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("FAKE_FAIL", "x" * 100_000)

    with pytest.raises(BackupClientError) as caught:
        dump_database(_settings(), tmp_path / "boatrace.sql.gz")

    assert len(str(caught.value)) < 2100


def test_restore_failure_reports_stderr(
    fake: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    dump = tmp_path / "boatrace.sql.gz"
    dump.write_bytes(gzip.compress(PAYLOAD))
    monkeypatch.setenv("FAKE_FAIL", f"ERROR 2026 (HY000): TLS/SSL error {PASSWORD}")

    with pytest.raises(BackupClientError) as caught:
        restore_database(_settings(), dump, "boatrace_backup_verify")

    message = str(caught.value)
    assert "検証用DBへの復元に失敗しました (exit=2)" in message
    assert "TLS/SSL error" in message
    assert PASSWORD not in message


def test_backup_job_logs_dump_failure(
    fake: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    for key, value in {
        "DB_HOST": "shared-mysql",
        "DB_PORT": "3306",
        "DB_NAME": "boatrace",
        "DB_USER": "boatrace_user",
        "DB_PASSWORD": PASSWORD,
        "BACKUP_DIR": str(tmp_path / "backup"),
        "BACKUP_VERIFY_DB": "boatrace_backup_verify",
        "JOB_LOG_DIR": str(tmp_path / "logs"),
        "JOB_LOCK_DIR": str(tmp_path / "locks"),
        "FAKE_FAIL": f"mysqldump: Got error: 2002 {PASSWORD}",
    }.items():
        monkeypatch.setenv(key, value)

    assert run_job("backup", date(2026, 12, 28), backup) == 1

    log = (tmp_path / "logs" / "jobs.jsonl").read_text(encoding="utf-8")
    row = json.loads(log)
    assert row["status"] == "failed"
    assert "Got error: 2002" in row["events"][0]["detail"]
    output = capsys.readouterr().out
    assert "Got error: 2002" in output
    assert PASSWORD not in log + output
    assert list((tmp_path / "backup").iterdir()) == []
