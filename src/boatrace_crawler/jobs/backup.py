import gzip
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL

from boatrace_crawler.config import DatabaseSettings, JobSettings
from boatrace_crawler.jobs.runner import JobReport


def _client_env(settings: DatabaseSettings) -> dict[str, str]:
    env = os.environ.copy()
    if settings.db_password is None:
        raise ValueError("DB_PASSWORD を設定してください。")
    env["MYSQL_PWD"] = settings.db_password.get_secret_value()
    return env


def _mysql_args(settings: DatabaseSettings, database: str | None = None) -> list[str]:
    args = [
        "-h",
        settings.db_host,
        "-P",
        str(settings.db_port),
        "-u",
        settings.db_user,
    ]
    if database:
        args.extend(["-D", database])
    return args


def dump_database(settings: DatabaseSettings, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    command = [
        "mysqldump",
        *_mysql_args(settings, settings.db_name),
        "--single-transaction",
        "--routines",
        "--triggers",
        "--hex-blob",
        "--add-drop-table",
        "--default-character-set=utf8mb4",
    ]
    with tmp.open("wb") as raw:
        dumped = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_client_env(settings),
            check=False,
        )
        if dumped.returncode != 0:
            tmp.unlink(missing_ok=True)
            raise ValueError("mysqldump に失敗しました")
        raw.write(gzip.compress(dumped.stdout))
    tmp.replace(dest)


def restore_database(settings: DatabaseSettings, dump: Path, verify_db: str) -> None:
    if verify_db == settings.db_name:
        raise ValueError("復元先は取得元スキーマと別にしてください")
    payload = gzip.decompress(dump.read_bytes())
    restored = subprocess.run(
        ["mysql", *_mysql_args(settings, verify_db)],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_client_env(settings),
        check=False,
    )
    if restored.returncode != 0:
        raise ValueError("検証用DBへの復元に失敗しました")


def _table_counts(settings: DatabaseSettings, database: str) -> dict[str, int]:
    if settings.db_password is None:
        raise ValueError("DB_PASSWORD を設定してください。")
    url = URL.create(
        "mysql+pymysql",
        username=settings.db_user,
        password=settings.db_password.get_secret_value(),
        host=settings.db_host,
        port=settings.db_port,
        database=database,
        query={"charset": "utf8mb4"},
    )
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as connection:
            names = inspect(connection).get_table_names()
            return {
                name: int(
                    connection.scalar(text(f"SELECT COUNT(*) FROM `{name}`")) or 0
                )
                for name in names
            }
    finally:
        engine.dispose()


def backup(report: JobReport) -> None:
    db = DatabaseSettings()
    jobs = JobSettings()
    if not jobs.backup_verify_db:
        raise ValueError("BACKUP_VERIFY_DB に検証用スキーマ名を設定してください")
    if jobs.backup_verify_db == db.db_name:
        raise ValueError("BACKUP_VERIFY_DB は DB_NAME と別にしてください")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dump = jobs.backup_dir / f"{db.db_name}-{stamp}.sql.gz"
    dump_database(db, dump)
    report.add(fetched=1, registered=1, status="success", detail=f"dump={dump.name}")
    restore_database(db, dump, jobs.backup_verify_db)
    source = _table_counts(db, db.db_name)
    restored = _table_counts(db, jobs.backup_verify_db)
    if source != restored:
        raise ValueError("復元後のテーブル件数が一致しません")
    report.add(
        fetched=1,
        registered=len(source),
        status="success",
        detail=f"verify_db={jobs.backup_verify_db} tables={len(source)}",
    )
