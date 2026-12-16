import argparse
import sys
from getpass import getpass
from pathlib import Path
from runpy import run_path

from pydantic import SecretStr
from sqlalchemy import MetaData, inspect
from sqlalchemy.exc import SQLAlchemyError

from boatrace_crawler.config import DatabaseSettings
from boatrace_crawler.database import make_engine


def main() -> int:
    parser = argparse.ArgumentParser(
        description="定義ファイルから MySQL のテーブルを作成"
    )
    parser.add_argument(
        "schema",
        type=Path,
        help="SQLAlchemy の Python ファイル、または設計書の SQL ファイル",
    )
    args = parser.parse_args()
    metadata = None
    statements = None
    if args.schema.suffix == ".sql":
        try:
            sql = args.schema.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            print(f"SQL のテーブル定義を読み込めません ({exc})", file=sys.stderr)
            return 1
        # 空スキーマ用の定義だけを受け付け、既存DB向けの差分適用を防ぐ。
        sql = "\n".join(
            line for line in sql.splitlines() if not line.lstrip().startswith("--")
        )
        statements = [part.strip() for part in sql.split(";") if part.strip()]
        if not statements or any(
            not (
                statement == "SET NAMES utf8mb4"
                or statement.startswith("CREATE TABLE `")
            )
            for statement in statements
        ):
            print("対応していない SQL 定義です。", file=sys.stderr)
            return 1
    else:
        try:
            metadata = run_path(str(args.schema)).get("metadata")
        except (OSError, SyntaxError, SQLAlchemyError) as exc:
            print(f"Python のテーブル定義を読み込めません ({exc})", file=sys.stderr)
            return 1
        if not isinstance(metadata, MetaData) or not metadata.tables:
            print(
                f"{args.schema} の metadata にテーブルを定義してください。",
                file=sys.stderr,
            )
            return 1

    try:
        settings = DatabaseSettings()
        if settings.db_password is None:
            if not sys.stdin.isatty():
                raise ValueError("非対話実行では DB_PASSWORD を設定してください。")
            settings.db_password = SecretStr(getpass("MySQL パスワード: "))
        engine = make_engine(settings)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    database = settings.db_name
    try:
        if statements is not None:
            with engine.connect() as connection:
                inspector = inspect(connection)
                if inspector.get_table_names() or inspector.get_view_names():
                    print(
                        "SQL 定義は空のデータベースにのみ適用できます。",
                        file=sys.stderr,
                    )
                    return 1
                for statement in statements:
                    # PyMySQL はパラメータなしでも % を展開する。
                    connection.exec_driver_sql(statement.replace("%", "%%"))
        else:
            metadata.create_all(engine)
    except SQLAlchemyError as exc:
        print(
            f"{settings.db_host}:{settings.db_port}/{database} のテーブル作成に失敗しました ({type(exc).__name__})。"
            "MySQL の DDL は途中まで適用される場合があります。",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()

    if statements is not None:
        print(f"{database} に SQL 定義のテーブルを作成しました。")
    else:
        print(f"{database} のテーブルを確認しました ({', '.join(metadata.tables)})。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
