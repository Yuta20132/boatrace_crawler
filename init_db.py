import argparse
import os
import sys
from getpass import getpass
from pathlib import Path
from runpy import run_path

from sqlalchemy import URL, MetaData, create_engine
from sqlalchemy.exc import SQLAlchemyError


def main() -> int:
    parser = argparse.ArgumentParser(description="Python の定義から MySQL のテーブルを作成")
    parser.add_argument("schema", type=Path, help="SQLAlchemy の metadata を定義した Python ファイル")
    args = parser.parse_args()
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
        metadata.create_all(engine)
    except SQLAlchemyError as exc:
        print(f"{host}:{port}/{database} のテーブル作成に失敗しました ({exc})", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    print(f"{database} のテーブルを確認しました ({', '.join(metadata.tables)})。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
