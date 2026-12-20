import gzip
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path
from typing import Annotated

import httpx
import typer
from pydantic import TypeAdapter
from sqlalchemy import Engine, inspect, select
from sqlalchemy.exc import SQLAlchemyError

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.official import (
    MEETING_PAGES,
    RACE_PAGES,
    STADIUM_PAGES,
    equipment_urls,
)
from boatrace_crawler.clients.open_api import today_jst
from boatrace_crawler.clients.tide import TideKind
from boatrace_crawler.config import DatabaseSettings, RawSettings
from boatrace_crawler.database import make_engine, make_sessions
from boatrace_crawler.odds_types import PAGES
from boatrace_crawler.parsers.odds import parse_odds
from boatrace_crawler.parsers.open_api import Race, parse_daily
from boatrace_crawler.repositories.daily import STADIUMS
from boatrace_crawler.repositories.daily import seed_stadiums as seed
from boatrace_crawler.repositories.external import Surface, save_surface
from boatrace_crawler.repositories.odds import targets
from boatrace_crawler.repositories.source_fetch import source_fetches
from boatrace_crawler.repositories.wind import backfill_wind_day
from boatrace_crawler.services.analysis import analyze
from boatrace_crawler.services.backfill import plan
from boatrace_crawler.services.collect_odds import collect_page
from boatrace_crawler.services.collect_raw import collect_odds as fetch_odds
from boatrace_crawler.services.collect_raw import collect_raw
from boatrace_crawler.services.equipment import (
    collect_equipment as collect_equipment_sources,
)
from boatrace_crawler.services.equipment import inspect_report
from boatrace_crawler.services.import_daily import check_day, collect_day, import_day
from boatrace_crawler.services.official import collect_official_page, unclassified
from boatrace_crawler.storage.raw_storage import read_raw, write_metadata

HEADERS = {
    "User-Agent": "boatrace-crawler/0.1 (+https://github.com/Yuta20132/boatrace_crawler)",
    "Accept-Language": "ja",
}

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

    try:
        root = RawSettings().raw_data_dir
        engine = make_engine(DatabaseSettings())
        try:
            with httpx.Client(follow_redirects=True) as client:
                fid, _ = collect_day(
                    engine, root, day, "open_api", HttpFetcher(client), raw_only=True
                )
            with engine.connect() as connection:
                path = connection.scalar(
                    select(source_fetches.c.raw_path).where(source_fetches.c.id == fid)
                )
        finally:
            engine.dispose()
    except (SQLAlchemyError, ValueError, httpx.HTTPError, OSError) as exc:
        typer.echo(f"{day} 原文取得失敗 {_reason(exc)}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"fetch_id={fid} {root / path}")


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
    race_date: str | None, file: Path | None, target: tuple[int, int, str] | None = None
) -> tuple[date, bytes]:
    day = date.fromisoformat(race_date) if race_date else today_jst()
    if file:
        body = file.read_bytes()
        return day, gzip.decompress(body) if file.suffix == ".gz" else body
    root = RawSettings().raw_data_dir
    with httpx.Client(follow_redirects=True, headers=HEADERS) as client:
        fetcher = HttpFetcher(client)
        snapshot = (
            fetch_odds(fetcher, root, day, *target)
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
    page: str = "odds3t",
    race_date: DayOption = None,
    file: FileOption = None,
    print_json: bool = False,
) -> None:
    """全国公式の指定画面のオッズを1レース取得・検証する（既定は大村）。"""
    try:
        day, body = _input(race_date, file, (stadium, race, page))
        snapshot = parse_odds(body, day, stadium, race, page)
    except (ValueError, OSError, EOFError, httpx.HTTPError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if print_json:
        typer.echo(snapshot.model_dump_json(indent=2))
        return
    typer.echo(
        f"{day} 場{stadium:02d} {race}R entries={len(snapshot.entries)} "
        f"numeric={sum(e.odds is not None or getattr(e, 'minimum_odds', None) is not None for e in snapshot.entries)} is_closing={snapshot.is_closing} updated={snapshot.source_updated_at_utc}"
    )


@app.command()
def seed_stadiums() -> None:
    """未登録の場を追加し、確認済みの固定情報はNULLの列だけ埋める。"""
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


def _reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return str(exc) if isinstance(exc, ValueError) else type(exc).__name__


def _import(race_date: str | None, fetch: bool, source: str = "open_api") -> None:
    try:
        day = date.fromisoformat(race_date) if race_date is not None else today_jst()
        root = RawSettings().raw_data_dir
        engine = make_engine(DatabaseSettings())
        try:
            if fetch:
                with httpx.Client(follow_redirects=True) as client:
                    fid, _ = collect_day(
                        engine,
                        root,
                        day,
                        source,
                        HttpFetcher(client),
                        today=race_date is None,
                        resume=False,
                    )
                ids = [fid]
            else:
                ids = import_day(engine, root, day, source)
        finally:
            engine.dispose()
    except (SQLAlchemyError, ValueError, httpx.HTTPError, OSError) as exc:
        typer.echo(f"取り込み失敗 {_reason(exc)}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{day} {source} 公開 {len(ids)} 件 fetch_id={ids}")


@app.command()
def import_raw(race_date: DayOption = None, source: str = "open_api") -> None:
    """取得履歴またはメタデータのある原文を取得元別に公開する。"""
    _import(race_date, False, source)


@app.command()
def open_api(race_date: DayOption = None) -> None:
    """Open APIを取得し、同日の未公開分を順番に取り込む。"""
    _import(race_date, True)


@app.command()
def backfill(
    start_date: Annotated[str, typer.Option()],
    end_date: Annotated[str, typer.Option()],
    source: Annotated[
        str,
        typer.Option(
            help="auto / open_api / archive / archive_zip / programs_v3 / results_v2"
        ),
    ] = "auto",
    force: Annotated[bool, typer.Option("--force", help="完了済みも再取得")] = False,
) -> None:
    """過去の確定版を日別または年別ZIPで取得し、失敗した対象を再開する。"""
    failed = skipped = 0
    try:
        first, last = date.fromisoformat(start_date), date.fromisoformat(end_date)
        jobs = list(plan(first, last, source))
        root = RawSettings().raw_data_dir
        engine = make_engine(DatabaseSettings())
        try:
            check_day(engine, first)
            check_day(engine, last)
            with httpx.Client(follow_redirects=True) as client:
                fetcher = HttpFetcher(client)
                for day, kind in jobs:
                    try:
                        fid, counts = collect_day(
                            engine, root, day, kind, fetcher, force=force
                        )
                    except (
                        OSError,
                        ValueError,
                        SQLAlchemyError,
                        httpx.HTTPError,
                    ) as exc:
                        failed += 1
                        typer.echo(f"{day} {kind} failed {_reason(exc)}", err=True)
                        continue
                    prefix = f"{day} {kind} fetch_id={fid}"
                    if counts is None:
                        skipped += 1
                        typer.echo(f"{prefix} skipped")
                    else:
                        rate = (
                            f"{counts.missing_previews / counts.entries:.2%}"
                            if counts.entries
                            and kind not in ("programs_v3", "results_v2")
                            else "N/A"
                        )
                        typer.echo(
                            f"{prefix} stadium_days={counts.stadium_days} races={counts.races} entries={counts.entries} preview_missing={rate} pending_results={counts.pending_results if kind != 'programs_v3' else 'N/A'} missing_payouts={counts.missing_payouts if kind != 'programs_v3' else 'N/A'}"
                        )
        finally:
            engine.dispose()
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(
        f"過去版 completed={len(jobs) - failed - skipped} skipped={skipped} failed={failed}"
    )
    if failed:
        raise typer.Exit(1)


StadiumOption = Annotated[int, typer.Option(min=1, max=24)]
RaceOption = Annotated[int | None, typer.Option(min=1, max=12)]
PageOption = Annotated[
    str, typer.Option(help="all / odds3t / odds3f / odds2tf / oddsk / oddstf")
]
ForceOption = Annotated[bool, typer.Option("--force", help="公開済みも別履歴で再取得")]


def _odds_jobs(
    first: date,
    last: date,
    stadium: int,
    race: int | None,
    page: str,
    mode: str,
    force: bool,
    metadata: Path | None = None,
) -> None:
    if (
        last < first
        or (page != "all" and page not in PAGES)
        or mode not in ("closing", "scheduled", "live")
    ):
        raise typer.BadParameter("期間・画面・取得モードを確認してください")
    if metadata and (not race or page == "all" or force or mode == "scheduled"):
        raise typer.BadParameter(
            "--metadata は単一R・単一画面の closing / live で指定してください"
        )
    if force and mode == "scheduled":
        raise typer.BadParameter("予定枠は再取得できません")
    failed = completed = skipped = 0
    try:
        root = RawSettings().raw_data_dir
        engine = make_engine(DatabaseSettings())
        try:
            check_day(engine, first)
            check_day(engine, last)
            sessions = make_sessions(engine)
            with httpx.Client(follow_redirects=True, headers=HEADERS) as client:
                fetcher = HttpFetcher(client)
                for i in range((last - first).days + 1):
                    day = first + timedelta(days=i)
                    with sessions() as session:
                        jobs = targets(session, day, stadium, race)
                    if not jobs:
                        typer.echo(f"{day} 場{stadium:02d} 対象レース未登録")
                        if race or (first == last and mode != "scheduled"):
                            failed += 1
                    for job in jobs:
                        for kind in PAGES if page == "all" else [page]:
                            prefix = f"{day} 場{stadium:02d} {job.race}R {kind}"
                            try:
                                fid, count = collect_page(
                                    engine,
                                    root,
                                    fetcher,
                                    job,
                                    kind,
                                    mode,
                                    force=force,
                                    metadata=metadata,
                                )
                            except (
                                OSError,
                                EOFError,
                                ValueError,
                                SQLAlchemyError,
                                httpx.HTTPError,
                            ) as exc:
                                failed += 1
                                typer.echo(f"{prefix} failed {_reason(exc)}", err=True)
                                continue
                            if fid is None:
                                continue
                            completed += int(count > 0)
                            skipped += int(count == 0)
                            typer.echo(
                                f"{prefix} fetch_id={fid} entries={count}"
                                if count
                                else f"{prefix} fetch_id={fid} skipped"
                            )
        finally:
            engine.dispose()
    except (ValueError, SQLAlchemyError) as exc:
        typer.echo(_reason(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"completed={completed} skipped={skipped} failed={failed}")
    if failed:
        raise typer.Exit(1)


def _day(value: str | None) -> date:
    try:
        return date.fromisoformat(value) if value else today_jst()
    except ValueError as exc:
        raise typer.BadParameter("開催日は YYYY-MM-DD で指定してください") from exc


@app.command()
def collect_odds(
    race_date: DayOption = None,
    stadium: StadiumOption = 24,
    race: RaceOption = None,
    mode: Annotated[
        str,
        typer.Option(
            help="closing（締切時）/ scheduled（毎分起動）/ live（手動発売中）"
        ),
    ] = "closing",
    page: Annotated[
        str | None,
        typer.Option(help="all / odds3t / odds3f / odds2tf / oddsk / oddstf"),
    ] = None,
    force: ForceOption = False,
    metadata: Annotated[
        Path | None,
        typer.Option(exists=True, dir_okay=False, help="再処理する .html.meta.json"),
    ] = None,
) -> None:
    """全国公式オッズを取得・公開する。R省略時は登録済み全R。"""
    day = _day(race_date)
    _odds_jobs(
        day,
        day,
        stadium,
        race,
        page or ("odds3t" if mode == "scheduled" else "all"),
        mode,
        force,
        metadata,
    )


@app.command()
def backfill_odds(
    start_date: Annotated[str, typer.Option()],
    end_date: Annotated[str, typer.Option()],
    stadium: StadiumOption = 24,
    page: PageOption = "all",
    force: ForceOption = False,
) -> None:
    """指定期間の登録済み全Rの締切時オッズを画面ごとに再開する。"""
    _odds_jobs(_day(start_date), _day(end_date), stadium, None, page, "closing", force)


@app.command()
def collect_official(
    stadium: StadiumOption = 24,
    race: RaceOption = None,
    race_date: Annotated[str | None, typer.Option("--date")] = None,
    page: str = "all",
    start_date: str | None = None,
    end_date: str | None = None,
    unclassified_only: bool = False,
    metadata: Path | None = None,
    force: ForceOption = False,
) -> None:
    """全国公式の出走表・直前・結果（all）、または節別画面を収集する。"""
    if bool(start_date) != bool(end_date) or (start_date and race_date):
        raise typer.BadParameter("日付または開始・終了日の組を指定してください")
    first, last = _day(start_date or race_date), _day(end_date or race_date)
    if first > last or page not in (*RACE_PAGES, *MEETING_PAGES, "all"):
        raise typer.BadParameter("期間または画面が不正です")
    if unclassified_only:
        if page not in ("all", "raceresult") or metadata:
            raise typer.BadParameter("未判定のみの取得は結果専用です")
        page = "raceresult"
    if page in MEETING_PAGES and race:
        raise typer.BadParameter("節別画面にR番号は不要です")
    if metadata and (
        first != last or page == "all" or (not race and page in RACE_PAGES)
    ):
        raise typer.BadParameter("原文は単一画面で指定してください")
    pages = RACE_PAGES if page == "all" else (page,)
    engine = make_engine(DatabaseSettings())
    failed = False
    try:
        check_day(engine, first)
        check_day(engine, last)
        with httpx.Client(headers=HEADERS) as client:
            fetcher = HttpFetcher(client)
            for offset in range((last - first).days + 1):
                day = first + timedelta(days=offset)
                races = (
                    unclassified(engine, day, stadium, race)
                    if unclassified_only
                    else [race]
                    if race or page in MEETING_PAGES
                    else range(1, 13)
                )
                for n in races:
                    for source in pages:
                        try:
                            fid = collect_official_page(
                                engine,
                                RawSettings().raw_data_dir,
                                fetcher,
                                day,
                                stadium,
                                n,
                                source,
                                metadata=metadata,
                                resume=not force
                                and not unclassified_only
                                and (bool(start_date) or source == "rankingmotor"),
                            )
                            typer.echo(
                                f"{day} 場{stadium} R={n} {source} fetch_id={fid}"
                            )
                        except Exception as exc:
                            failed = True
                            typer.echo(
                                f"{day} 場{stadium} R={n} {source} {type(exc).__name__} {str(exc) if type(exc) is ValueError else ''}",
                                err=True,
                            )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    finally:
        engine.dispose()
    if failed:
        raise typer.Exit(1)


@app.command()
def collect_period(
    year: Annotated[int, typer.Option(min=2000, max=2099)],
    half: Annotated[int, typer.Option(min=1, max=2)],
    metadata: Path | None = None,
) -> None:
    """全国公式のレーサー期別成績（前期1、後期2）を取得する。"""
    engine = make_engine(DatabaseSettings())
    try:
        with httpx.Client(headers=HEADERS) as client:
            fid = collect_official_page(
                engine,
                RawSettings().raw_data_dir,
                HttpFetcher(client),
                date(year, 1 if half == 1 else 7, 1),
                None,
                None,
                "racer_period",
                period=(year, half),
                metadata=metadata,
            )
            typer.echo(f"{year}年{half}期 fetch_id={fid}")
    except Exception as exc:
        typer.echo(f"期別成績取得失敗 {type(exc).__name__}", err=True)
        raise typer.Exit(1) from exc
    finally:
        engine.dispose()


StadiumPage = Annotated[
    str, typer.Option(help="all / race / comments / ratings / before / motor")
]


def _stadium_jobs(
    first: date,
    last: date,
    stadium: int,
    race: int | None,
    page: str,
    metadata: Path | None,
    backfill: bool,
    force: bool,
) -> None:
    if stadium == 17 and page in ("ratings", "comments"):
        page = "race"
    if stadium == 3 and page == "ratings":
        page = "race"
    if stadium in (14, 16, 18, 20, 22) and page == "comments":
        page = "ratings"
    pages = STADIUM_PAGES.get(stadium)
    daily_pages = {4: ("ratings",), 7: ("ratings", "comments"), 24: ("comments",)}.get(
        stadium, ()
    )
    daily_page = page in daily_pages
    if (
        not pages
        or first > last
        or (page != "all" and page not in pages)
        or (race and daily_page)
    ):
        raise typer.BadParameter(
            "場・期間・画面・R番号を確認してください（before は浜名湖・尼崎・鳴門、motor は常滑のみ）"
        )
    name = STADIUMS[stadium - 1]
    if (
        stadium == 16
        and not metadata
        and (backfill or first not in (today_jst(), today_jst() + timedelta(days=1)))
    ):
        raise typer.BadParameter(
            "児島は当日・翌日の掲載分のみ取得できます。過去分は collect-stadium --metadata で再処理してください"
        )
    if backfill and last >= today_jst():
        raise typer.BadParameter("過去取得はJST前日までです")
    if metadata and (page == "all" or (not daily_page and not race)):
        raise typer.BadParameter("原文は単一画面で指定してください")
    engine = make_engine(DatabaseSettings())
    failed = False
    root = RawSettings().raw_data_dir
    sessions = make_sessions(engine)
    try:
        check_day(engine, first)
        check_day(engine, last)
        with httpx.Client(headers=HEADERS) as client:
            fetcher = HttpFetcher(client)
            for offset in range((last - first).days + 1):
                day = first + timedelta(days=offset)
                numbers = [race]
                if backfill or (not race and not daily_page):
                    with sessions() as session:
                        numbers = [r.race for r in targets(session, day, stadium, race)]
                    if not numbers:
                        typer.echo(f"{day} {name} 対象番組なし")
                        if not backfill:
                            failed = True
                        continue
                jobs = [
                    (source, n)
                    for n in numbers
                    for key, source in pages.items()
                    if page in ("all", key) and key not in daily_pages
                ]
                jobs.extend(
                    (pages[key], None) for key in daily_pages if page in ("all", key)
                )
                for source, n in jobs:
                    label = (
                        f"{day} {name} {n}R {source}" if n else f"{day} {name} {source}"
                    )
                    try:
                        fid = collect_official_page(
                            engine,
                            root,
                            fetcher,
                            day,
                            stadium,
                            n,
                            source,
                            metadata=metadata,
                            resume=backfill and not force,
                        )
                        typer.echo(f"{label} fetch_id={fid}")
                    except Exception as exc:
                        failed = True
                        typer.echo(
                            f"{label} {type(exc).__name__} {str(exc) if type(exc) is ValueError else ''}",
                            err=True,
                        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    finally:
        engine.dispose()
    if failed:
        raise typer.Exit(1)


@app.command()
def collect_stadium(
    race_date: DayOption = None,
    stadium: StadiumOption = 24,
    race: RaceOption = None,
    page: StadiumPage = "all",
    metadata: Path | None = None,
) -> None:
    """桐生・戸田・江戸川・平和島・多摩川・浜名湖・蒲郡・常滑・津・三国・びわこ・住之江・尼崎・鳴門・児島・宮島・徳山・下関・若松・芦屋・福岡・唐津・大村の独自展示、機力評価、コメントを収集または再処理する。"""
    day = _day(race_date)
    _stadium_jobs(day, day, stadium, race, page, metadata, False, False)


@app.command()
def backfill_stadium(
    start_date: Annotated[str, typer.Option()],
    end_date: Annotated[str, typer.Option()],
    stadium: StadiumOption = 24,
    race: RaceOption = None,
    page: StadiumPage = "all",
    force: ForceOption = False,
) -> None:
    """登録済みの桐生・戸田・江戸川・平和島・多摩川・浜名湖・蒲郡・常滑・津・三国・びわこ・住之江・尼崎・鳴門・宮島・徳山・下関・若松・芦屋・福岡・唐津・大村開催日を対象に成功済みの画面を除いて過去分を収集する。"""
    _stadium_jobs(
        _day(start_date), _day(end_date), stadium, race, page, None, True, force
    )


@app.command()
def inspect_equipment(
    stadium: StadiumOption,
    kind: Annotated[str, typer.Option()],
    as_of: Annotated[str, typer.Option(help="告知の使用開始日またはランキング集計日")],
    metadata: Annotated[Path | None, typer.Option()] = None,
) -> None:
    """桐生・戸田の機材資料を確認し、原文と未公開の取得履歴を保存する。"""
    day = _day(as_of)
    with _external_engine() as engine, httpx.Client(headers=HEADERS) as client:
        fid, report = inspect_report(
            engine,
            RawSettings().raw_data_dir,
            HttpFetcher(client),
            day,
            stadium,
            kind,
            metadata,
        )
    typer.echo(
        f"{STADIUMS[stadium - 1]} {kind} fetch_id={fid} 番号数={len(report.periods)} 世代未登録"
    )
    if report.usage_start:
        typer.echo(
            f"使用開始={report.usage_start} ランキング掲載予定={report.ranking_from}"
        )
    for number, period in sorted(report.periods.items()):
        typer.echo(
            f"{number} 算出期間="
            + (f"{period[0]}～{period[1]}" if period else "未掲載")
        )


@app.command()
def collect_equipment(
    start_date: Annotated[str, typer.Option(help="機材の使用開始日 YYYY-MM-DD")],
    stadium: StadiumOption = 24,
    metadata: Annotated[
        list[Path] | None,
        typer.Option(
            help="平和島は告知・機番の順に2件、宮島は告知・抽選の順に2件、大村は展望・モーター・ボートの順に3件、他場は機材別に1件"
        ),
    ] = None,
    kind: Annotated[
        str | None,
        typer.Option(help="motor / boat（平和島はmotorのみ、宮島・大村は指定なし）"),
    ] = None,
) -> None:
    """場公式の資料から機材の使用世代を登録する。"""
    name = STADIUMS[stadium - 1]
    day = _day(start_date)
    try:
        equipment_urls(day, stadium, kind)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    engine = make_engine(DatabaseSettings())
    try:
        with httpx.Client(headers=HEADERS) as client:
            ids = collect_equipment_sources(
                engine,
                RawSettings().raw_data_dir,
                HttpFetcher(client),
                day,
                metadata,
                stadium=stadium,
                kind=kind,
            )
        typer.echo(f"{day} {name} 機材 fetch_id={ids}")
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    except Exception as exc:
        typer.echo(f"{day} {name} 機材取得失敗 {type(exc).__name__}", err=True)
        raise typer.Exit(1) from exc
    finally:
        engine.dispose()


@contextmanager
def _external_engine() -> Iterator[Engine]:
    try:
        engine = make_engine(DatabaseSettings())
        try:
            yield engine
        finally:
            engine.dispose()
    except Exception as exc:
        typer.echo(
            str(exc) if type(exc) is ValueError else type(exc).__name__, err=True
        )
        raise typer.Exit(1) from exc


@app.command()
def backfill_wind(
    start_date: Annotated[str, typer.Option()],
    end_date: Annotated[str, typer.Option()],
) -> None:
    """公開済みの気象から相対風向を補完し、旧版の風向区分も更新する（通信取得なし）。"""
    first, last = _day(start_date), _day(end_date)
    if last < first:
        raise typer.BadParameter("終了日は開始日以降を指定してください")
    with _external_engine() as engine:
        check_day(engine, first)
        check_day(engine, last)
        sessions = make_sessions(engine)
        total = 0
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            with sessions.begin() as session:
                count = backfill_wind_day(session, day)
            total += count
            typer.echo(f"{day} updated={count}")
        typer.echo(f"total_updated={total}")


@app.command()
def collect_tide(
    race_date: Annotated[str, typer.Option("--date")],
    stadium: StadiumOption,
    station: Annotated[str, typer.Option(help="水域を確認した気象庁の地点記号")],
    kind: Annotated[TideKind, typer.Option()],
    metadata: Path | None = None,
) -> None:
    """気象庁の天文潮位または実測確定値を指定日分登録する。"""
    day = _day(race_date)
    with _external_engine() as engine, httpx.Client(headers=HEADERS) as client:
        fid = collect_official_page(
            engine,
            RawSettings().raw_data_dir,
            HttpFetcher(client),
            day,
            stadium,
            None,
            f"jma_{kind}_{stadium:02d}",
            metadata=metadata,
            tide=(station, kind),
        )
    typer.echo(f"{day} 場{stadium} {station} {kind} fetch_id={fid}")


@app.command()
def register_surface(
    file: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
) -> None:
    """公式資料で確認した水面特性と出典をJSONから登録する。"""
    try:
        surface = Surface.model_validate_json(file.read_bytes())
    except ValueError as exc:
        raise typer.BadParameter("水面資料の場番号・URL・値を確認してください") from exc
    with _external_engine() as engine, make_sessions(engine).begin() as session:
        save_surface(session, surface)
    typer.echo(f"場{surface.stadium_number} 水面特性登録完了")


@app.command()
def analyze_comments(
    race_date: Annotated[str, typer.Option("--date")],
    stadium: StadiumOption,
    model: Annotated[str, typer.Option()],
    port: Annotated[int, typer.Option(min=1, max=65535)] = 11434,
) -> None:
    """ローカルの固定版モデルで公開済み発言を解析する。"""
    day = _day(race_date)
    with (
        _external_engine() as engine,
        httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client,
    ):
        count = analyze(engine, client, day, stadium, model)
    typer.echo(f"{day} 場{stadium} 解析={count}")


JOBS = {
    "daily-previous": "前日結果の再取得と補完",
    "check-previous": "前日の欠損・重複チェック",
    "backup": "DBバックアップと検証用DBへの復元確認",
    "morning-program": "当日出走表・開催情報",
    "morning-detail": "前検情報・公開済みコメント",
    "open-api": "日別Open APIの取得・差分保存",
    "realtime": "オッズ・展示・締切後の未公開分の選定と取得",
    "monthly-period": "選手マスタと期別ファイルの更新確認",
    "monitor": "失敗の連続・更新停止・空き容量の監視",
    "resume": "再起動後の日別データ再開。締切前オッズは補完しない",
}


@app.command()
def job(
    name: Annotated[str, typer.Argument(help=" / ".join(JOBS))],
) -> None:
    """定期実行用の単発ジョブ。既存の取得サービスを全場に対して呼ぶ。"""
    from boatrace_crawler.jobs.backfill import resume_daily
    from boatrace_crawler.jobs.backup import backup
    from boatrace_crawler.jobs.daily import (
        check_previous,
        daily_previous,
        monthly_period,
        morning_detail,
        morning_program,
    )
    from boatrace_crawler.jobs.monitor import monitor
    from boatrace_crawler.jobs.realtime import open_api_tick, realtime_tick
    from boatrace_crawler.jobs.runner import run_job

    handlers = {
        "daily-previous": daily_previous,
        "check-previous": check_previous,
        "backup": backup,
        "morning-program": morning_program,
        "morning-detail": morning_detail,
        "open-api": open_api_tick,
        "realtime": realtime_tick,
        "monthly-period": monthly_period,
        "monitor": monitor,
        "resume": resume_daily,
    }
    if name not in handlers:
        raise typer.BadParameter("ジョブ名を確認してください")
    try:
        code = run_job(name, today_jst(), handlers[name])
    except Exception as exc:
        typer.echo(
            str(exc) if type(exc) is ValueError else type(exc).__name__, err=True
        )
        raise typer.Exit(1) from exc
    if code:
        raise typer.Exit(code)


if __name__ == "__main__":
    app()
