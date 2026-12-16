from datetime import date
from typing import Annotated

import httpx
import typer
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.open_api import today_jst
from boatrace_crawler.config import DatabaseSettings, RawSettings
from boatrace_crawler.database import make_engine, make_sessions
from boatrace_crawler.services.collect_raw import collect_raw
from boatrace_crawler.services.publication import register_fetch

app = typer.Typer(help="競艇データの取得・接続確認", no_args_is_help=True)


@app.command()
def db_check() -> None:
    """共有 MySQL への接続とテーブル一覧を確認する。"""
    try:
        engine = make_engine(DatabaseSettings())
        try:
            with engine.connect() as connection:
                tables = sorted(inspect(connection).get_table_names())
        finally:
            engine.dispose()
    except (SQLAlchemyError, ValueError) as exc:
        typer.echo(f"MySQL 接続確認に失敗しました ({type(exc).__name__})。", err=True)
        if isinstance(exc, ValueError):
            typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc

    typer.echo(f"MySQL に接続しました。テーブル {len(tables)} 件")
    for name in tables:
        typer.echo(name)


@app.command()
def fetch_raw(
    race_date: Annotated[
        str | None,
        typer.Option("--date", help="開催日 YYYY-MM-DD（既定は日本時間の当日）"),
    ] = None,
) -> None:
    """日別 JSON の原文と、未公開の取得履歴を保存する。"""
    try:
        day = date.fromisoformat(race_date) if race_date is not None else today_jst()
    except ValueError as exc:
        raise typer.BadParameter("開催日は YYYY-MM-DD で指定してください。") from exc

    snapshot = None
    try:
        root = RawSettings().raw_data_dir
        engine = make_engine(DatabaseSettings())
        try:
            with httpx.Client(follow_redirects=True) as client:
                snapshot = collect_raw(HttpFetcher(client), root, day)
            fetch_id = register_fetch(make_sessions(engine), snapshot)
        finally:
            engine.dispose()
    except httpx.HTTPStatusError as exc:
        typer.echo(f"{day}: HTTP {exc.response.status_code}", err=True)
        raise typer.Exit(1) from exc
    except (httpx.RequestError, OSError, SQLAlchemyError, ValueError) as exc:
        typer.echo(
            f"{day}: 原文の取得または登録に失敗しました ({type(exc).__name__})。",
            err=True,
        )
        if isinstance(exc, ValueError):
            typer.echo(str(exc), err=True)
        if snapshot is not None:
            typer.echo(f"保存済み原文 {root / snapshot.raw_path}", err=True)
        raise typer.Exit(1) from exc

    typer.echo(f"fetch_id={fetch_id} {root / snapshot.raw_path}")


if __name__ == "__main__":
    app()
