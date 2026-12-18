import re
from datetime import UTC, date, datetime
from decimal import Decimal
from unicodedata import normalize
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel, Field


class Trifecta(BaseModel):
    first_entry: int
    second_entry: int
    third_entry: int
    odds: Decimal | None = Field(max_digits=10, decimal_places=2)
    raw_odds: str = Field(max_length=40)


class OddsSnapshot(BaseModel):
    source_updated_at_utc: datetime | None
    is_closing: bool | None
    entries: list[Trifecta]


def _identity(soup: BeautifulSoup, day: date, stadium: int, race: int) -> None:
    # 他のRへのリンクもあるので、非選択の見出しを除く。
    links = soup.select('th:not(.is-thColor2) > a[href*="odds3t?"]')
    if len(links) == 1:
        link = links[0]
        query = parse_qs(urlsplit(str(link["href"])).query)
        if (
            query.get("hd") == [f"{day:%Y%m%d}"]
            and query.get("jcd") == [f"{stadium:02d}"]
            and query.get("rno") == [str(race)]
            and normalize("NFKC", link.get_text(strip=True)) == f"{race}R"
        ):
            return
    raise ValueError(
        f"{day} 場{stadium} {race}R: 選択中の公式オッズページと一致しません"
    )


def _grid(table: Tag) -> list[list[Tag]]:
    # 1着ごとに3列。2着の行見出しは通常4行で共有される。
    grid: dict[tuple[int, int], Tag] = {}
    rows = table.find_all("tr")
    if len(rows) != 21:
        raise ValueError("3連単の行数が不正です")
    for y, row in enumerate(rows):
        x = 0
        for cell in row.find_all(["th", "td"], recursive=False):
            while (y, x) in grid:
                x += 1
            width = int(str(cell.get("colspan", 1)))
            height = int(str(cell.get("rowspan", 1)))
            if not 1 <= width <= 18 - x or not 1 <= height <= 21 - y:
                raise ValueError("オッズ表の結合範囲が不正です")
            for j in range(y, y + height):
                for i in range(x, x + width):
                    if (j, i) in grid:
                        raise ValueError("オッズ表のセルが重複しています")
                    grid[j, i] = cell
    if len(grid) != 21 * 18:
        raise ValueError("オッズ表に欠落があります")
    return [[grid[y, x] for x in range(18)] for y in range(21)]


def _lane(cell: Tag) -> int:
    value = normalize("NFKC", cell.get_text(strip=True))
    if not re.fullmatch("[1-6]", value):
        raise ValueError(f"艇番が不正です {value}")
    return int(value)


def parse_odds(body: bytes, day: date, stadium: int, race: int) -> OddsSnapshot:
    html = re.sub(r"^<\?xml[^>]*\?>", "", body.decode("utf-8-sig"))
    soup = BeautifulSoup(html, "lxml")
    _identity(soup, day, stadium, race)
    tables = soup.select("table:has(.oddsPoint)")
    if len(tables) != 1:
        raise ValueError("3連単オッズ表を特定できません")
    header, *rows = _grid(tables[0])
    entries = []
    seen = set()
    for row in rows:
        for x in range(0, 18, 3):
            key = (_lane(header[x]), _lane(row[x]), _lane(row[x + 1]))
            cell = row[x + 2]
            if (
                len(set(key)) != 3
                or key in seen
                or "oddsPoint" not in cell.get("class", [])
            ):
                raise ValueError(f"3連単の組番または倍率欄が不正です {key}")
            seen.add(key)
            raw = cell.get_text(strip=True)
            value = normalize("NFKC", raw)
            odds = (
                Decimal(value.replace(",", ""))
                if re.fullmatch(
                    r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", value
                )
                else None
            )
            entries.append(
                Trifecta(
                    first_entry=key[0],
                    second_entry=key[1],
                    third_entry=key[2],
                    odds=odds,
                    raw_odds=raw,
                )
            )
    stamp = soup.select_one(".tab4_time")
    label = normalize("NFKC", stamp.get_text(strip=True)) if stamp else ""
    updated = None
    closing = True if "締切時オッズ" in label else None
    match = re.search(r"(\d{1,2}:\d{2}(?::\d{2})?)", label)
    if match and ("更新" in label or "現在" in label):
        clock = match[1]
        fmt = "%H:%M:%S" if clock.count(":") == 2 else "%H:%M"
        updated = datetime.combine(
            day, datetime.strptime(clock, fmt).time(), ZoneInfo("Asia/Tokyo")
        ).astimezone(UTC)
    if closing is None and ("発売中" in label or updated is not None):
        closing = False
    return OddsSnapshot(
        source_updated_at_utc=updated, is_closing=closing, entries=entries
    )
