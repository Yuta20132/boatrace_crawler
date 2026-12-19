import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.open_api.models import JST


@dataclass(frozen=True)
class Rating:
    entry_number: int
    racer_number: int
    motor_number: int
    motor_rating: str | None
    acceleration_rating: str | None
    straight_rating: str | None
    turn_rating: str | None


@dataclass(frozen=True)
class Exhibition:
    entry_number: int
    lap_time_sec: Decimal | None
    turn_time_sec: Decimal | None
    straight_time_sec: Decimal | None
    start_type: str | None
    exhibition_rating: Decimal | None
    rating_max: int | None


@dataclass(frozen=True)
class Comment:
    racer_number: int
    body: str
    comment_type: str
    published_at_utc: datetime | None


def _document(body: bytes) -> BeautifulSoup:
    doc = BeautifulSoup(body.decode("utf-8"), "lxml")
    if not doc.title or "ボートレース大村" not in doc.title.get_text():
        raise ValueError("大村のページではありません")
    return doc


def _rows(doc: BeautifulSoup, header: str) -> list[Tag]:
    matches = []
    for table in doc.select("table"):
        rows = table.select("tr")
        if (
            rows
            and " ".join("".join(c.stripped_strings) for c in rows[0].select("th,td"))
            == header
        ):
            matches.append(rows[1:])
    if len(matches) != 1:
        raise ValueError(f"表の見出しが不正です {header}")
    return matches[0]


def _number(row: Tag, selector: str, day: date | None = None) -> int:
    link = row.select_one(selector)
    if not link:
        raise ValueError("選手リンクがありません")
    params = parse_qs(urlsplit(str(link["href"])).query)
    if day and params.get("day") != [day.strftime("%Y%m%d")]:
        raise ValueError("対象日が一致しません")
    values = params.get("num" if day else "toban", [])
    if len(values) != 1 or not re.fullmatch("[1-9][0-9]{3}", values[0]):
        raise ValueError("登録番号が不正です")
    return int(values[0])


def _cell(cell: Tag) -> str | None:
    value = cell.get_text(strip=True)
    if cell.img:
        raise ValueError("未確認の画像表記です")
    return None if value in ("", "-", "--", "―", "欠場", "未計測") else value


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3})?", value):
        raise ValueError("展示の数値が不正です")
    return Decimal(value)


def parse_race(
    body: bytes, day: date, race: int
) -> tuple[list[Rating], list[Exhibition]]:
    doc = _document(body)
    selected = {
        o.get("value") for o in doc.select("select[name=race] option[selected]")
    }
    if selected != {str(race)} or not doc.find(
        "a", href=f"/yosou/syussou.php?day={day:%Y%m%d}&race={race:02d}"
    ):
        raise ValueError("開催日またはR番号が一致しません")
    ratings = []
    rows = _rows(doc, "枠 選手名 M評価(記者) 出足 伸足 回足")
    for row, detail in zip(rows[::2], rows[1::2], strict=True):
        lane, _, score, motor, *marks = row.select("td")
        if len(marks) != 3:
            raise ValueError("機力評価の列数が不正です")
        n = int(lane.get_text(strip=True))
        racer = _number(detail, 'a[href*="past.php?"]', day)
        if racer != _number(doc, f'td.sp_waku{n} a[href*="toban="]'):
            raise ValueError("枠と登録番号が一致しません")
        ratings.append(
            Rating(
                n,
                racer,
                int(motor.get_text(strip=True).removesuffix("号機")),
                _cell(score),
                *map(_cell, marks),
            )
        )
    if (
        sorted(r.entry_number for r in ratings) != list(range(1, 7))
        or len({r.racer_number for r in ratings}) != 6
    ):
        raise ValueError("機力評価の枠または登録番号が不正です")
    # 展示前は機力のみ公開し、見出し変更による解析失敗と区別する。
    if "展示航走終了後から開始" in doc.get_text():
        return ratings, []
    legend = re.search(
        r"展示評価は(\d+)点満点",
        "".join(p.get_text(strip=True) for p in doc.select(".tenji_text")),
    )
    maximum = int(legend[1]) if legend else None
    exhibitions = []
    for row in _rows(
        doc, "枠 ST 展示タイム 一周 まわり足 直線 チルト スタート 展示評価"
    ):
        lane, _, _, lap, turn, straight, _, start, score = map(_cell, row.select("td"))
        rating = _decimal(score)
        if (
            not lane
            or start not in ("S", "D", None)
            or (maximum is not None and rating is not None and rating > maximum)
        ):
            raise ValueError("展示の枠・進入区分・評価が不正です")
        exhibitions.append(
            Exhibition(
                int(lane),
                _decimal(lap),
                _decimal(turn),
                _decimal(straight),
                start,
                rating,
                maximum,
            )
        )
    if sorted(e.entry_number for e in exhibitions) != list(range(1, 7)):
        raise ValueError("展示枠の重複または不足")
    return ratings, exhibitions


def parse_comments(body: bytes, day: date) -> list[Comment]:
    doc = _document(body)
    comments = []
    seen = set()
    for row in _rows(doc, "選手名 コメント モーター 過去コメント"):
        profile, cell, _, past = row.select("td")
        racer = _number(profile, 'a[href*="toban="]')
        if racer in seen or racer != _number(past, 'a[href*="comment_past.php?"]', day):
            raise ValueError("コメントの登録番号が不正です")
        seen.add(racer)
        # 赤字の追記は元発言から分離し、時刻は当日の追記にだけ付ける。
        additions = [
            tag.extract().get_text(" ", strip=True)
            for tag in cell.select("font[color=red]")
        ]
        if cell.find(lambda tag: tag.name != "br"):
            raise ValueError("未確認のコメント書式です")
        original = cell.get_text(" ", strip=True)
        for index, value in enumerate([original, *additions]):
            published = None
            if index and (stamp := re.search(r"\[(\d{1,2}):(\d{2})\]$", value)):
                published = (
                    datetime.combine(day, time(int(stamp[1]), int(stamp[2])), JST)
                    .astimezone(UTC)
                    .replace(tzinfo=None)
                )
                value = value[: stamp.start()].strip()
            if not value or value in ("-", "―"):
                continue
            kind = (
                "update"
                if index or value.startswith(("(当日気配)", "（当日気配）"))
                else "unknown"
            )
            for label, code in [
                ("レース後", "post_race"),
                ("（レース後）", "post_race"),
                ("前検", "preinspection"),
                ("直前", "before_race"),
                ("当日気配", "update"),
            ]:
                if (
                    value.removeprefix("(当日気配)")
                    .removeprefix("（当日気配）")
                    .strip()
                    .startswith(label)
                ):
                    kind = code
                    break
            comments.append(Comment(racer, value, kind, published))
    if not seen:
        raise ValueError("選手一覧が空です")
    return comments
