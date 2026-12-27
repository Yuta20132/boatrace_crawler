import gzip
import os
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL

from boatrace_crawler.config import DatabaseSettings, JobSettings
from boatrace_crawler.jobs.runner import JobReport

CHUNK_SIZE = 1024 * 1024
STDERR_LIMIT = 2000


class BackupClientError(ValueError):
    """mysqldump または mysql が失敗した。秘密情報を除いた理由を持つ。"""


def _client_env(settings: DatabaseSettings) -> dict[str, str]:
    env = os.environ.copy()
    if settings.db_password is None:
        raise ValueError("DB_PASSWORD を設定してください。")
    env["MYSQL_PWD"] = settings.db_password.get_secret_value()
    return env


def _tls_args(program: str) -> list[str]:
    # MariaDB 11.4 以降のクライアントはサーバー証明書を既定で検証するため、
    # 自己署名証明書の共有 MySQL 8 に接続できない。TLS 暗号化は残し、
    # 検証だけを外して MySQL クライアントの既定（PREFERRED）とそろえる。
    # MySQL クライアントはこのオプションを受け付けないので付けない。
    version = subprocess.run(
        [program, "--version"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    if b"mariadb" in (version.stdout + version.stderr).lower():
        return ["--skip-ssl-verify-server-cert"]
    return []


def _connection_args(settings: DatabaseSettings, program: str) -> list[str]:
    return [
        "-h",
        settings.db_host,
        "-P",
        str(settings.db_port),
        "-u",
        settings.db_user,
        *_tls_args(program),
    ]


def _mysql_args(settings: DatabaseSettings, database: str) -> list[str]:
    # -D は mysql では接続先スキーマ。MariaDB の mysqldump では --dir になる。
    return [*_connection_args(settings, "mysql"), "-D", database]


def _dump_command(settings: DatabaseSettings) -> list[str]:
    return [
        "mysqldump",
        *_connection_args(settings, "mysqldump"),
        "--single-transaction",
        "--routines",
        "--triggers",
        "--hex-blob",
        "--add-drop-table",
        # テーブルスペースの出力には PROCESS 権限が要る。スキーマ単位の権限で足りるようにする。
        "--no-tablespaces",
        "--default-character-set=utf8mb4",
        # 位置引数なら MariaDB と MySQL の両方で使える。
        # --databases は USE 文を出力し、復元が取得元へ向くため使わない。
        settings.db_name,
    ]


def _client_error(
    message: str, code: int, errors: IO[bytes], settings: DatabaseSettings
) -> BackupClientError:
    errors.seek(0)
    # 切り詰めで秘密情報の一部が残らないよう、伏せ字にしてから長さを制限する。
    detail = errors.read().decode("utf-8", errors="replace")
    if settings.db_password is not None:
        secret = settings.db_password.get_secret_value()
        if secret:
            detail = detail.replace(secret, "***")
    # 「using password: YES」のような診断文は残し、代入形式だけを伏せる。
    detail = re.sub(r"(?i)((?:password|passwd|pwd)\s*=\s*)\S+", r"\1***", detail)
    detail = re.sub(r"(://[^:/@\s]+:)[^@\s]+@", r"\1***@", detail)
    detail = " ".join(detail.split())
    if len(detail) > STDERR_LIMIT:
        detail = detail[:STDERR_LIMIT] + "..."
    suffix = f" {detail}" if detail else ""
    return BackupClientError(f"{message} (exit={code}){suffix}")


def dump_database(settings: DatabaseSettings, dest: Path) -> None:
    env = _client_env(settings)
    command = _dump_command(settings)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    try:
        # ダンプ全体をメモリに載せず、受け取りながら gzip で書き出す。
        # 標準エラーは一時ファイルへ逃がし、パイプの詰まりを防ぐ。
        with tempfile.TemporaryFile() as errors, tmp.open("wb") as raw:
            with subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
                env=env,
            ) as dumped:
                assert dumped.stdout is not None
                try:
                    with gzip.GzipFile(fileobj=raw, mode="wb") as compressed:
                        shutil.copyfileobj(dumped.stdout, compressed, CHUNK_SIZE)
                    code = dumped.wait()
                except BaseException:
                    dumped.kill()
                    raise
            if code != 0:
                raise _client_error("mysqldump に失敗しました", code, errors, settings)
        tmp.replace(dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def restore_database(settings: DatabaseSettings, dump: Path, verify_db: str) -> None:
    if verify_db == settings.db_name:
        raise ValueError("復元先は取得元スキーマと別にしてください")
    env = _client_env(settings)
    command = ["mysql", *_mysql_args(settings, verify_db)]
    with (
        gzip.open(dump, "rb") as source,
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            env=env,
        ) as restored,
    ):
        assert restored.stdin is not None
        interrupted = False
        try:
            try:
                shutil.copyfileobj(source, restored.stdin, CHUNK_SIZE)
                restored.stdin.close()
            except BrokenPipeError:
                # mysql が途中で終了した場合は終了コードと標準エラーで理由を示す。
                interrupted = True
            code = restored.wait()
        except BaseException:
            restored.kill()
            raise
        if code != 0 or interrupted:
            raise _client_error(
                "検証用DBへの復元に失敗しました", code, errors, settings
            )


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
    # 失敗理由をジョブログに残す。runner は failed があれば非ゼロで終了する。
    try:
        dump_database(db, dump)
    except BackupClientError as exc:
        report.add(status="failed", detail=str(exc))
        return
    report.add(fetched=1, registered=1, status="success", detail=f"dump={dump.name}")
    try:
        restore_database(db, dump, jobs.backup_verify_db)
    except BackupClientError as exc:
        report.add(status="failed", detail=str(exc))
        return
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
