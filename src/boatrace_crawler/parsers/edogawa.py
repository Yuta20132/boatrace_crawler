from dataclasses import dataclass
from datetime import date
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from boatrace_crawler.parsers.exhibition import Exhibition
from boatrace_crawler.parsers.omura import Rating
from boatrace_crawler.parsers.stadium import mobile_mark


@dataclass(frozen=True)
class MarkedExhibition(Exhibition):
    exhibition_rating_mark: str | None = None


def _rows(doc: BeautifulSoup, cls: str, headers: list[str]) -> list[Tag]:
    tables = doc.select(f".{cls} > table.com-table")
    if (
        len(tables) != 1
        or [h.get_text(strip=True) for h in tables[0].select("thead th")] != headers
    ):
        raise ValueError("江戸川の表の見出しが不正です")
    return tables[0].select(":scope > tbody > tr")


def parse_edogawa(
    body: bytes, day: date, race: int
) -> tuple[list[Rating], list[Exhibition]]:
    doc = BeautifulSoup(body.decode(), "lxml")
    if (
        doc.select(".js-unit .error")
        and not doc.table
        and set(doc.stripped_strings) == {"更新までしばらくお待ちください"}
    ):
        return [], []
    rows = _rows(
        doc,
        "syussou2",
        "枠 選手名登番/支部/年齢 モーター 波巧拙 モーター評価 番号 ２連対率 出足 伸足".split(),
    )
    racers = {}
    ratings = []
    for row in rows:
        c = row.find_all("td", recursive=False)
        if len(c) != 7:
            raise ValueError("江戸川の機力欄が不正です")
        lane = int(c[0].get_text(strip=True))
        # 欠場行は .item-pinfo と機番が無い。艇番と登録番号は残し、機番は作らない。
        if "欠場" in c[1].get_text() and not c[2].get_text(strip=True):
            href = c[1].a.get("href", "") if c[1].a else ""
            toban = href.rsplit("?toban=", 1)[-1] if "?toban=" in href else ""
            if (
                lane not in range(1, 7)
                or lane in racers
                or not toban.isdigit()
                or not 1000 <= (racer := int(toban)) <= 9999
                or racer in racers.values()
                or not href.endswith(f"?toban={racer}")
            ):
                raise ValueError("江戸川の枠・選手・機番・開催日・Rが一致しません")
            racers[lane] = racer
            continue
        if not c[1].a or not c[2].a or not (info := c[1].select_one(".item-pinfo")):
            raise ValueError("江戸川の機力欄が不正です")
        racer = int(info.get_text(strip=True).split("/")[0])
        motor = int(c[2].get_text(strip=True))
        link = urlsplit(c[2].a.get("href", ""))
        if (
            lane not in range(1, 7)
            or lane in racers
            or racer in racers.values()
            or not 1000 <= racer <= 9999
            or not c[1].a.get("href", "").endswith(f"?toban={racer}")
            or motor <= 0
            or link.path != "./index.php"
            or parse_qs(link.query)
            != {
                "page": ["raceinfo-motor_detail"],
                "no": [str(motor)],
                "day": [day.strftime("%Y%m%d")],
                "race": [str(race)],
            }
        ):
            raise ValueError("江戸川の枠・選手・機番・開催日・Rが一致しません")
        racers[lane] = racer
        # 波巧拙は機力から除外する。
        ratings.append(
            Rating(lane, racer, motor, None, mobile_mark(c[5]), mobile_mark(c[6]), None)
        )
    if len(racers) != 6:
        raise ValueError("江戸川の艇数が不正です")
    if not any(r.acceleration_rating or r.straight_rating for r in ratings):
        ratings = []
    if (
        not doc.select(".cyokuzen2")
        and "更新までしばらくお待ちください" in doc.get_text()
    ):
        return ratings, []
    rows = _rows(doc, "cyokuzen2", "コ｜ス 枠 今節平均 展示評価 ST ST/ST順".split())
    times = []
    if len(rows) != 12:
        raise ValueError("江戸川の展示行が不正です")
    for row in rows[::2]:
        c = row.find_all("td", recursive=False)
        if len(c) not in (4, 5) or "item-body-waku" not in c[1].get("class", []):
            raise ValueError("江戸川の展示枠欄が不正です")
        lane = int(c[1].get_text(strip=True))
        if lane not in racers:
            raise ValueError("江戸川の展示枠が不正です")
        times.append(
            MarkedExhibition(
                lane,
                None,
                None,
                None,
                racer_number=racers.pop(lane),
                exhibition_rating_mark=mobile_mark(c[3]),
            )
        )
    return ratings, times if any(t.exhibition_rating_mark for t in times) else []
