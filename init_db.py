import argparse
import os
import sys
from getpass import getpass
from pathlib import Path
from runpy import run_path

from sqlalchemy import URL, MetaData, create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError


def main() -> int:
    parser = argparse.ArgumentParser(description="定義ファイルから MySQL のテーブルを作成")
    parser.add_argument("schema", type=Path, help="SQLAlchemy の Python ファイル、または設計書の SQL ファイル")
    args = parser.parse_args()
    metadata = None
    statements = None
    if args.schema.suffix == ".sql":
        try:
            sql = args.schema.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            print(f"SQL のテーブル定義を読み込めません ({exc})", file=sys.stderr)
            return 1
        # The provided schema uses one semicolon-terminated statement per block.
        # Ignore full-line comments and reject unsupported multi-line constructs.
        sql = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
        statements = [part.strip() for part in sql.split(";") if part.strip()]
        if not statements or any(
            not (statement == "SET NAMES utf8mb4" or statement.startswith("CREATE TABLE `"))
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
            print(f"{args.schema} の metadata にテーブルを定義してください。", file=sys.stderr)
            return 1

    host = os.getenv("DB_HOST", "127.0.0.1")
    user = os.getenv("DB_USER", "root")
    database = os.getenv("DB_NAME", "boatrace")
    try:
        port = int(os.getenv("DB_PORT", "3307"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        print("DB_PORT は 1〜65535 の整数を指定してください。", file=sys.stderr)
        return 1

    password = os.getenv("DB_PASSWORD")
    if password is None:
        if not sys.stdin.isatty():
            print("非対話実行では DB_PASSWORD を設定してください。", file=sys.stderr)
            return 1
        password = getpass("MySQL パスワード: ")

    url = URL.create(
        "mysql+pymysql",
        username=user,
        password=password,
        host=host,
        port=port,
        database=database,
        query={"charset": "utf8mb4"},
    )
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        if statements is not None:
            with engine.connect() as connection:
                inspector = inspect(connection)
                if inspector.get_table_names() or inspector.get_view_names():
                    print("SQL 定義は空のデータベースにのみ適用できます。", file=sys.stderr)
                    return 1
                for statement in statements:
                    # PyMySQL applies %-formatting even when there are no parameters.
                    connection.exec_driver_sql(statement.replace("%", "%%"))
        else:
            metadata.create_all(engine)
    except SQLAlchemyError as exc:
        print(f"{host}:{port}/{database} のテーブル作成に失敗しました ({exc})。"
              "MySQL の DDL は途中まで適用される場合があります。", file=sys.stderr)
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
