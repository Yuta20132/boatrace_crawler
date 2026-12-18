import gzip
from datetime import date
from itertools import groupby
from pathlib import Path
from typing import Annotated

import httpx
import typer
from pydantic import TypeAdapter
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.open_api import today_jst
from boatrace_crawler.config import DatabaseSettings, RawSettings
from boatrace_crawler.database import make_engine, make_sessions
from boatrace_crawler.parsers.odds import parse_odds
from boatrace_crawler.parsers.open_api import Race, parse_daily
from boatrace_crawler.repositories.daily import seed_stadiums as seed
from boatrace_crawler.services.collect_raw import collect_odds, collect_raw
from boatrace_crawler.services.import_daily import import_day
from boatrace_crawler.services.publication import register_fetch
from boatrace_crawler.storage.raw_storage import read_raw, write_metadata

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
            write_metadata(root, snapshot)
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


DayOption = Annotated[
    str | None, typer.Option("--date", help="開催日 YYYY-MM-DD（既定は日本時間の当日）")
]
FileOption = Annotated[
    Path | None,
    typer.Option(
        "--file",
        exists=True,
        dir_okay=False,
        help="保存済み原文を使い、通信を省略（gzip対応）",
    ),
]


def _input(
    race_date: str | None, file: Path | None, target: tuple[int, int] | None = None
) -> tuple[date, bytes]:
    day = date.fromisoformat(race_date) if race_date else today_jst()
    if file:
        body = file.read_bytes()
        return day, gzip.decompress(body) if file.suffix == ".gz" else body
    root = RawSettings().raw_data_dir
    headers = {
        "User-Agent": "boatrace-crawler/0.1 (+https://github.com/Yuta20132/boatrace_crawler)",
        "Accept-Language": "ja",
    }
    with httpx.Client(follow_redirects=True, headers=headers) as client:
        fetcher = HttpFetcher(client)
        snapshot = (
            collect_odds(fetcher, root, day, *target)
            if target
            else collect_raw(fetcher, root, day, today=race_date is None)
        )
    typer.echo(
        f"原文 {root / snapshot.raw_path} 取得 {snapshot.fetched_at_utc.isoformat()}",
        err=True,
    )
    write_metadata(root, snapshot)
    return day, read_raw(root, snapshot)


@app.command()
def inspect_api(
    race_date: DayOption = None, file: FileOption = None, print_json: bool = False
) -> None:
    """DB接続なしで日別JSONを取得・検証し、場別件数を表示する。"""
    try:
        day, body = _input(race_date, file)
        races = parse_daily(body, day)
    except (ValueError, OSError, EOFError, httpx.HTTPError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if print_json:
        typer.echo(TypeAdapter(list[Race]).dump_json(races, indent=2).decode())
        return
    typer.echo(f"{day} races={len(races)}")
    for stadium, group in groupby(races, key=lambda r: r.stadium_number):
        rows = list(group)
        typer.echo(
            f"場{stadium:02d} races={len(rows)} entries={sum(len(r.entries) for r in rows)} "
            f"previews={sum(len(r.previews) for r in rows)} weather={sum(len(r.weather) for r in rows)} "
            f"results={sum(r.result is not None for r in rows)} payouts={sum(len(r.result.payouts) for r in rows if r.result)}"
        )


@app.command()
def inspect_odds(
    race: Annotated[int, typer.Option(min=1, max=12)],
    stadium: Annotated[int, typer.Option(min=1, max=24)] = 24,
    race_date: DayOption = None,
    file: FileOption = None,
    print_json: bool = False,
) -> None:
    """全国公式の3連単オッズを1レース取得・検証する（既定は大村）。"""
    try:
        day, body = _input(race_date, file, (stadium, race))
        snapshot = parse_odds(body, day, stadium, race)
    except (ValueError, OSError, EOFError, httpx.HTTPError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if print_json:
        typer.echo(snapshot.model_dump_json(indent=2))
        return
    typer.echo(
        f"{day} 場{stadium:02d} {race}R entries={len(snapshot.entries)} "
        f"numeric={sum(e.odds is not None for e in snapshot.entries)} is_closing={snapshot.is_closing} updated={snapshot.source_updated_at_utc}"
    )


@app.command()
def seed_stadiums() -> None:
    """未登録の場だけを追加する。"""
    try:
        engine = make_engine(DatabaseSettings())
        try:
            with make_sessions(engine).begin() as session:
                seed(session)
        finally:
            engine.dispose()
    except (SQLAlchemyError, ValueError) as exc:
        typer.echo(f"場の初期登録失敗 ({type(exc).__name__})", err=True)
        raise typer.Exit(1) from exc
    typer.echo("24場の初期登録を確認しました。")


def _import(race_date: str | None, fetch: bool) -> None:
    try:
        day = date.fromisoformat(race_date) if race_date is not None else today_jst()
        root = RawSettings().raw_data_dir
        if fetch:
            with httpx.Client(follow_redirects=True) as client:
                snapshot = collect_raw(
                    HttpFetcher(client), root, day, today=race_date is None
                )
            write_metadata(root, snapshot)
            typer.echo(f"保存済み原文 {root / snapshot.raw_path}")
        engine = make_engine(DatabaseSettings())
        try:
            ids = import_day(engine, root, day)
        finally:
            engine.dispose()
    except (SQLAlchemyError, ValueError, httpx.HTTPError, OSError) as exc:
        reason = type(exc).__name__ if isinstance(exc, SQLAlchemyError) else str(exc)
        typer.echo(f"取り込み失敗 {reason}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{day} 公開 {len(ids)} 件 fetch_id={ids}")


@app.command()
def import_raw(race_date: DayOption = None) -> None:
    """取得履歴またはメタデータのある原文を日別に公開する。"""
    _import(race_date, False)


@app.command()
def open_api(race_date: DayOption = None) -> None:
    """Open APIを取得し、同日の未公開分を順番に取り込む。"""
    _import(race_date, True)


if __name__ == "__main__":
    app()
