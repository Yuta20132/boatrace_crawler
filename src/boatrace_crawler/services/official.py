import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import httpx
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.official import (
    BASE,
    STADIUM_SOURCES,
    official_url,
    stadium_url,
)
from boatrace_crawler.clients.tide import DATUM, TideKind, tide_url
from boatrace_crawler.parsers.amagasaki import parse_amagasaki
from boatrace_crawler.parsers.ashiya import parse_ashiya
from boatrace_crawler.parsers.biwako import parse_biwako
from boatrace_crawler.parsers.edogawa import parse_edogawa
from boatrace_crawler.parsers.fukuoka import parse_fukuoka
from boatrace_crawler.parsers.gamagori import (
    parse_daily_comments,
    parse_motor_marks,
    parse_times,
)
from boatrace_crawler.parsers.hamanako import parse_exhibitions, parse_ratings
from boatrace_crawler.parsers.heiwajima import parse_heiwajima
from boatrace_crawler.parsers.karatsu import parse_karatsu
from boatrace_crawler.parsers.kiryu import parse_kiryu
from boatrace_crawler.parsers.kojima import parse_kojima
from boatrace_crawler.parsers.mikuni import parse_mikuni
from boatrace_crawler.parsers.miyajima import parse_miyajima
from boatrace_crawler.parsers.naruto import parse_naruto
from boatrace_crawler.parsers.official import (
    Official,
    UnconfirmedMeetingEnd,
    confirmed_meeting_end,
    parse_official,
)
from boatrace_crawler.parsers.omura import parse_comments, parse_race
from boatrace_crawler.parsers.open_api.models import JST
from boatrace_crawler.parsers.period import parse_period
from boatrace_crawler.parsers.shimonoseki import parse_shimonoseki
from boatrace_crawler.parsers.suminoe import parse_suminoe
from boatrace_crawler.parsers.tamagawa import parse_tamagawa
from boatrace_crawler.parsers.tide import hourly_tides
from boatrace_crawler.parsers.toda import parse_toda
from boatrace_crawler.parsers.tokoname import parse_tokoname
from boatrace_crawler.parsers.tokuyama import parse_tokuyama
from boatrace_crawler.parsers.tsu import parse_tsu
from boatrace_crawler.parsers.wakamatsu import parse_wakamatsu
from boatrace_crawler.repositories.attempts import finish, start
from boatrace_crawler.repositories.daily import STADIUMS
from boatrace_crawler.repositories.external import save_tides
from boatrace_crawler.repositories.official import save_official, save_period
from boatrace_crawler.repositories.stadium import (
    save_comments,
    save_gamagori_marks,
    save_heiwajima_marks,
    save_race,
)
from boatrace_crawler.services.locking import job_lock
from boatrace_crawler.services.publication import publish_fetch, register_fetch
from boatrace_crawler.storage.raw_storage import (
    load_metadata,
    read_raw,
    save_raw,
    write_metadata,
)

EXHIBITION_PARSERS = {
    "tamagawa_race": parse_tamagawa,
    "gamagori_race": parse_times,
    "biwako_race": parse_biwako,
}


def unclassified(
    engine: Engine, day: date, stadium: int, race: int | None
) -> list[int]:
    with engine.connect() as c:
        return list(
            c.scalars(
                text("""SELECT r.race_number FROM races r WHERE race_date=:day AND stadium_number=:s AND (:r IS NULL OR race_number=:r)
        AND NOT EXISTS(SELECT 1 FROM race_results rr JOIN source_fetches f ON rr.fetch_id=f.id WHERE rr.race_id=r.id AND f.available_at_utc IS NOT NULL AND rr.result_status IN ('finished','void','cancelled'))
        ORDER BY r.race_number"""),
                dict(day=day, s=stadium, r=race),
            )
        )


def unpack(body: bytes) -> bytes:
    tool = shutil.which("bsdtar") or (
        "/usr/bin/tar" if sys.platform == "darwin" else None
    )
    if not tool:
        raise ValueError("libarchive-tools が必要です")
    if body[2:5] != b"-lh":
        raise ValueError("期別成績のLZH形式が不正です")
    return subprocess.run(
        [tool, "-xOf", "-"], input=body, capture_output=True, check=True, timeout=30
    ).stdout


def collect_official_page(
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    day: date,
    stadium: int | None,
    race: int | None,
    page: str,
    *,
    metadata: Path | None = None,
    resume: bool = False,
    tide: tuple[str, TideKind] | None = None,
    period: tuple[int, int] | None = None,
) -> int:
    if tide:
        station, kind = tide
        if not stadium or period or race or page != f"jma_{kind}_{stadium:02d}":
            raise ValueError("潮位の対象が不正です")
        url = tide_url(day, station, kind)
    elif period:
        year, half = period
        if page != "racer_period" or half not in (1, 2) or not 2000 <= year <= 2099:
            raise ValueError("適用期が不正です")
        code = f"{(year - (half == 1)) % 100:02d}" + ("10" if half == 1 else "04")
        url = f"{BASE}/static_extra/pc_static/download/data/kibetsu/fan{code}.lzh"
    else:
        builder = stadium_url if page in STADIUM_SOURCES else official_url
        url = builder(day, stadium, race, page)
    target = f"{page}:{stadium}:{race}"
    if tide:
        target = f"{page}:{station}"
    with job_lock(
        engine, f"official:{engine.url.database}:{day}:{stadium}"
    ) as sessions:
        with sessions.begin() as session:
            params = dict(page=page, target=target, day=day, s=stadium, r=race)
            if resume and not metadata:
                # 当日途中のコメントを過去日の最終取得として扱わない。
                params["after"] = (
                    datetime.combine(day + timedelta(days=1), time.min, JST)
                    .astimezone(UTC)
                    .replace(tzinfo=None)
                    if page
                    in (
                        "suminoe_comments",
                        "omura_comments",
                        "tokoname_comments",
                        "amagasaki_comments",
                        "shimonoseki_comments",
                        "miyajima_race",
                        "tokuyama_ratings",
                        "fukuoka_ratings",
                        "naruto_ratings",
                        "wakamatsu_ratings",
                        "ashiya_comments",
                        "tsu_comments",
                        "mikuni_comments",
                        "karatsu_comments",
                        "gamagori_comments",
                        "gamagori_ratings",
                    )
                    else None
                )
                existing = session.scalar(
                    text(
                        """SELECT a.fetch_id FROM collection_attempts a JOIN source_fetches f ON a.fetch_id=f.id WHERE a.target=:target AND a.target_date=:day AND a.source_kind=:page AND a.status='success' AND f.available_at_utc IS NOT NULL AND (:after IS NULL OR f.fetched_at_utc >= :after) ORDER BY f.fetched_at_utc DESC,f.id DESC LIMIT 1"""
                    ),
                    params,
                )
                if existing:
                    return existing
                if page == "rankingmotor":
                    existing = session.scalar(
                        text(
                            """SELECT p.fetch_id FROM pre_inspections p JOIN meetings m ON m.id=p.meeting_id JOIN source_fetches f ON f.id=p.fetch_id WHERE m.stadium_number=:s AND :day BETWEEN m.start_date AND m.end_date AND f.available_at_utc IS NOT NULL LIMIT 1"""
                        ),
                        params,
                    )
                    if existing:
                        return existing
            attempt = start(session, page, day, target, url)
            session.execute(
                text(
                    "UPDATE collection_attempts SET stadium_number=:s,race_number=:r WHERE id=:a"
                ),
                params | dict(a=attempt),
            )
        fid = http = size = None
        try:
            if metadata:
                raw = load_metadata(root, metadata, page)
                if raw.source_url != url or Path(raw.raw_path).parts[1] != str(day):
                    raise ValueError("取得URLまたは対象日が一致しません")
            else:
                extension = "txt" if tide else "lzh" if period else "html"
                if page == "suminoe_comments":
                    extension = "json"
                if url.endswith(".xml"):
                    extension = "xml"
                if url.endswith(".js"):
                    extension = "js"
                raw = save_raw(root, page, day, fetcher.get(url), extension)
                http = 200
                write_metadata(root, raw)
            fid = register_fetch(sessions, raw)
            body = read_raw(root, raw)
            size = len(body)
            status = "success"

            def save(session: Session) -> None:
                nonlocal status
                if tide:
                    save_tides(
                        session,
                        fid,
                        stadium,
                        station,
                        kind,
                        DATUM[kind],
                        hourly_tides(body, day, station),
                    )
                elif period:
                    save_period(session, parse_period(unpack(body), *period), fid)
                elif page.startswith("kojima_"):
                    ratings, exhibitions, comments = parse_kojima(
                        body, day, race, page, raw.fetched_at_utc.astimezone(JST).date()
                    )
                    save_race(
                        session,
                        day,
                        stadium,
                        page,
                        race,
                        fid,
                        ratings,
                        exhibitions,
                        comments,
                    )
                    if not (ratings or exhibitions or comments):
                        status = "no_event"
                        print(f"{day} 児島{race}R {page} 未掲載")
                elif page == "edogawa_race":
                    ratings, exhibitions = parse_edogawa(body, day, race)
                    save_race(
                        session, day, stadium, page, race, fid, ratings, exhibitions
                    )
                    if not ratings or not exhibitions:
                        status = "no_event"
                        print(f"{day} 江戸川{race}R 機力または展示評価が未掲載")
                elif page == "toda_race":
                    exhibitions, names = parse_toda(body)
                    save_race(
                        session,
                        day,
                        stadium,
                        page,
                        race,
                        fid,
                        [],
                        exhibitions,
                        racer_names=names,
                    )
                    if not exhibitions:
                        status = "no_event"
                        print(f"{day} 戸田{race}R 展示未掲載")
                elif page in EXHIBITION_PARSERS:
                    exhibitions = EXHIBITION_PARSERS[page](body, day, race)
                    save_race(session, day, stadium, page, race, fid, [], exhibitions)
                    if not exhibitions:
                        status = "no_event"
                elif page == "heiwajima_ratings":
                    if not save_heiwajima_marks(
                        session, day, fid, parse_heiwajima(body)
                    ):
                        status = "no_event"
                elif page == "gamagori_ratings":
                    if not save_gamagori_marks(
                        session, day, fid, parse_motor_marks(body)
                    ):
                        status = "no_event"
                elif page == "gamagori_comments":
                    comments = parse_daily_comments(body)
                    save_comments(session, day, fid, comments, stadium=stadium)
                    if not comments:
                        status = "no_event"
                elif page.startswith(
                    (
                        "suminoe_",
                        "naruto_",
                        "miyajima_",
                        "tokuyama_",
                        "fukuoka_",
                        "tokoname_",
                        "tsu_",
                        "mikuni_",
                        "kiryu_",
                        "karatsu_",
                        "amagasaki_",
                        "shimonoseki_",
                        "wakamatsu_",
                        "ashiya_",
                    )
                ):
                    parser = {
                        12: parse_suminoe,
                        14: parse_naruto,
                        17: parse_miyajima,
                        18: parse_tokuyama,
                        22: parse_fukuoka,
                        8: parse_tokoname,
                        9: parse_tsu,
                        10: parse_mikuni,
                        1: parse_kiryu,
                        23: parse_karatsu,
                        13: parse_amagasaki,
                        19: parse_shimonoseki,
                        20: parse_wakamatsu,
                        21: parse_ashiya,
                    }[stadium]
                    ratings, exhibitions, comments = parser(body, day, race, page)
                    save_race(
                        session,
                        day,
                        stadium,
                        page,
                        race,
                        fid,
                        ratings,
                        exhibitions,
                        comments,
                    )
                    if not (ratings or exhibitions or comments):
                        status = "no_event"
                        print(f"{day} {STADIUMS[stadium - 1]}{race}R {page} 未掲載")
                elif page in (
                    "hamanako_comments",
                    "hamanako_ratings",
                    "hamanako_before",
                ):
                    ratings, comments = parse_ratings(body, day, race, page)
                    save_race(
                        session, day, stadium, page, race, fid, ratings, [], comments
                    )
                    if not ratings or (page == "hamanako_comments" and not comments):
                        status = "no_event"
                        print(f"{day} 浜名湖{race}R {page} 未掲載")
                elif page in ("hamanako_race", "omura_race"):
                    name = STADIUMS[stadium - 1]
                    if page == "hamanako_race":
                        ratings, exhibitions = [], parse_exhibitions(body, day, race)
                    else:
                        ratings, exhibitions = parse_race(body, day, race)
                    save_race(
                        session, day, stadium, page, race, fid, ratings, exhibitions
                    )
                    if not exhibitions:
                        status = "no_event"
                        print(f"{day} {name}{race}R 展示未掲載")
                    elif any(
                        None in (e.lap_time_sec, e.turn_time_sec, e.straight_time_sec)
                        for e in exhibitions
                    ):
                        print(f"{day} {name}{race}R 未計測あり")
                elif page == "omura_comments":
                    try:
                        comments = parse_comments(body, day)
                    except ValueError as exc:
                        # 過去日URLが開催中の一覧を返す。当日コメントは保存しない。
                        if str(exc) != "対象日が一致しません":
                            raise
                        comments = []
                        print(f"{day} 大村 対象日のコメントなし")
                    save_comments(session, day, fid, comments)
                    if not comments:
                        status = "no_event"
                else:
                    # 再処理でも判定が変わらないよう、原文の取得日時を使う。
                    obs = parse_official(
                        body,
                        day,
                        stadium,
                        race,
                        page,
                        fetched_on=raw.fetched_at_utc.astimezone(JST).date(),
                    )
                    if (
                        obs.no_event
                        or (page == "raceresult" and not obs.race.result)
                        or (page == "beforeinfo" and not obs.race.previews)
                    ):
                        status = "no_event"
                    save_official(session, day, stadium, page, obs, fid)

            if not publish_fetch(sessions, fid, save):
                status = "skipped"
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError):
                http = exc.response.status_code
            with sessions.begin() as session:
                finish(
                    session,
                    attempt,
                    "failed",
                    fid=fid,
                    http=http,
                    size=size,
                    error=type(exc).__name__,
                )
            raise
        with sessions.begin() as session:
            finish(session, attempt, status, fid=fid, http=http, size=size)
        return fid


@dataclass
class MeetingSchedules:
    fetches: dict[int, int] = field(default_factory=dict)
    errors: dict[int, ValueError] = field(default_factory=dict)
    fetched: int | None = None
    fetch_count: int = 0


def collect_meeting_schedules(
    engine: Engine,
    root: Path,
    fetcher: HttpFetcher,
    day: date,
    stadiums: list[int],
    *,
    resume: bool = True,
) -> MeetingSchedules:
    # 月間日程は全場で同じURL。1回の取得を全場で共有し、同じ公開時刻で保存する。
    result = MeetingSchedules()
    targets = sorted(set(stadiums))
    if not targets:
        return result
    page = "meeting_schedule"
    url = official_url(day, targets[0], None, page)
    database = engine.url.database
    with job_lock(
        engine,
        f"schedule:{database}:{day}",
        [f"official:{database}:{day}:{s}" for s in targets],
    ) as sessions:
        attempts: dict[int, int] = {}
        with sessions.begin() as session:
            for stadium in targets:
                target = f"{page}:{stadium}:None"
                if resume:
                    existing = session.scalar(
                        text(
                            """SELECT a.fetch_id FROM collection_attempts a JOIN source_fetches f ON a.fetch_id=f.id WHERE a.target=:target AND a.target_date=:day AND a.source_kind=:page AND a.status='success' AND f.available_at_utc IS NOT NULL ORDER BY f.fetched_at_utc DESC,f.id DESC LIMIT 1"""
                        ),
                        dict(target=target, day=day, page=page),
                    )
                    if existing:
                        result.fetches[stadium] = existing
                        continue
                attempt = start(session, page, day, target, url)
                session.execute(
                    text(
                        "UPDATE collection_attempts SET stadium_number=:s WHERE id=:a"
                    ),
                    dict(s=stadium, a=attempt),
                )
                attempts[stadium] = attempt
        if not attempts:
            return result
        fid = http = size = None
        try:
            raw = save_raw(root, page, day, fetcher.get(url), "html")
            http = 200
            write_metadata(root, raw)
            fid = register_fetch(sessions, raw)
            body = read_raw(root, raw)
            size = len(body)
            parsed: dict[int, Official] = {}
            pending: dict[int, Official] = {}
            for stadium in attempts:
                try:
                    parsed[stadium] = parse_official(body, day, stadium, None, page)
                except UnconfirmedMeetingEnd as exc:
                    pending[stadium] = exc.obs
                except ValueError as exc:
                    result.errors[stadium] = exc
                except (AttributeError, IndexError, KeyError, TypeError) as exc:
                    result.errors[stadium] = ValueError(
                        f"日程の解析に失敗しました {type(exc).__name__}"
                    )

            def save(session: Session) -> None:
                for stadium, obs in parsed.items():
                    save_official(session, day, stadium, page, obs, fid)

            # 1場も解析できない原文は未公開のまま残す。
            if parsed:
                publish_fetch(sessions, fid, save)
            result.fetch_count = 1
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError):
                http = exc.response.status_code
            with sessions.begin() as session:
                for attempt in attempts.values():
                    finish(
                        session,
                        attempt,
                        "failed",
                        fid=fid,
                        http=http,
                        size=size,
                        error=type(exc).__name__,
                    )
            raise
        next_fid = next_http = next_size = None
        confirmed: dict[int, Official] = {}
        if pending:
            next_month = date(
                day.year + (day.month == 12),
                1 if day.month == 12 else day.month + 1,
                1,
            )
            next_url = official_url(next_month, targets[0], None, page)
            try:
                raw = save_raw(root, page, day, fetcher.get(next_url), "html")
                next_http = 200
                write_metadata(root, raw)
                next_fid = register_fetch(sessions, raw)
                next_body = read_raw(root, raw)
                next_size = len(next_body)
                result.fetch_count += 1
                for stadium, partial in pending.items():
                    # 月間日程の日付欄は対象月の1日から数える。翌月ページは翌月の日で読む。
                    confirm_day = (
                        partial.end
                        if partial.end and partial.end >= next_month
                        else next_month
                    )
                    try:
                        confirmed[stadium] = confirmed_meeting_end(
                            partial,
                            parse_official(next_body, confirm_day, stadium, None, page),
                        )
                    except ValueError as exc:
                        result.errors[stadium] = exc
                    except (AttributeError, IndexError, KeyError, TypeError) as exc:
                        result.errors[stadium] = ValueError(
                            f"日程の解析に失敗しました {type(exc).__name__}"
                        )

                def save_next(session: Session) -> None:
                    for stadium, obs in confirmed.items():
                        save_official(session, day, stadium, page, obs, next_fid)

                if confirmed:
                    publish_fetch(sessions, next_fid, save_next)
            except Exception:
                for stadium in pending:
                    result.errors.setdefault(
                        stadium, ValueError("開催節の両端を確認できません")
                    )
        with sessions.begin() as session:
            for stadium, attempt in attempts.items():
                if stadium in parsed:
                    finish(session, attempt, "success", fid=fid, http=http, size=size)
                    result.fetches[stadium] = fid
                elif stadium in confirmed:
                    finish(
                        session,
                        attempt,
                        "success",
                        fid=next_fid,
                        http=next_http,
                        size=next_size,
                    )
                    result.fetches[stadium] = next_fid
                else:
                    finish(
                        session,
                        attempt,
                        "failed",
                        fid=next_fid if stadium in pending else fid,
                        http=next_http if stadium in pending else http,
                        size=next_size if stadium in pending else size,
                        error="ValueError",
                    )
        result.fetched = next_fid or fid
        return result
