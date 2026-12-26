import re
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import combinations, permutations
from typing import Annotated, Self
from unicodedata import normalize
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel, Field, field_validator, model_validator

from boatrace_crawler.odds_types import PAGES, Bet

Price = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


class Trifecta(BaseModel):
    first_entry: int
    second_entry: int
    third_entry: int
    odds: Price | None
    raw_odds: str = Field(max_length=40)


class OtherOdds(BaseModel):
    bet_type: Bet
    combination: str
    odds: Price | None
    minimum_odds: Price | None
    maximum_odds: Price | None
    raw_odds: str = Field(max_length=64)

    @field_validator("bet_type", mode="before")
    @classmethod
    def normalize_bet(cls, value: object) -> object:
        return "quinella_place" if value == "quinellaPlace" else value

    @model_validator(mode="after")
    def validate_combination(self) -> Self:
        patterns = {
            "trio": "[1-6]=[1-6]=[1-6]",
            "exacta": "[1-6]-[1-6]",
            "quinella": "[1-6]=[1-6]",
            "quinella_place": "[1-6]=[1-6]",
            "win": "[1-6]",
            "place": "[1-6]",
        }
        if (
            not re.fullmatch(patterns.get(self.bet_type, ""), self.combination)
            or not self.combination
        ):
            raise ValueError("賭式と組番が一致しません")
        lanes = self.combination[::2]
        if len(set(lanes)) != len(lanes) or (
            "=" in self.combination and lanes != "".join(sorted(lanes))
        ):
            raise ValueError("組番が不正です")
        if self.minimum_odds is not None or self.maximum_odds is not None:
            if (
                self.bet_type not in ("place", "quinella_place")
                or self.odds is not None
                or self.minimum_odds is None
                or self.maximum_odds is None
                or self.minimum_odds > self.maximum_odds
            ):
                raise ValueError("倍率の範囲が不正です")
        return self


class OddsSnapshot(BaseModel):
    source_updated_at_utc: datetime | None
    is_closing: bool | None
    entries: list[Trifecta | OtherOdds]
    # 中止告知でオッズ表が無い画面。観測行は作らない。
    cancelled: bool = False


def _identity(
    soup: BeautifulSoup, day: date, stadium: int, race: int, page: str
) -> None:
    # 他のRへのリンクもあるので、非選択の見出しを除く。
    links = soup.select('th:not(.is-thColor2):not(.is-thColor3) > a[href*="odds"]')
    if len(links) == 1:
        link = links[0]
        query = parse_qs(urlsplit(str(link["href"])).query)
        if (
            urlsplit(str(link["href"])).path.split("/")[-1] == page
            and query.get("hd") == [f"{day:%Y%m%d}"]
            and query.get("jcd") == [f"{stadium:02d}"]
            and query.get("rno") == [str(race)]
            and normalize("NFKC", link.get_text(strip=True)) == f"{race}R"
        ):
            return
    raise ValueError(
        f"{day} 場{stadium} {race}R: 選択中の公式オッズページと一致しません"
    )


def _grid(table: Tag, columns: int) -> list[list[Tag]]:
    # 1着ごとに3列。2着の行見出しは通常4行で共有される。
    grid: dict[tuple[int, int], Tag] = {}
    rows = table.find_all("tr")
    if not 2 <= len(rows) <= 21:
        raise ValueError("行数が不正です")
    for y, row in enumerate(rows):
        x = 0
        for cell in row.find_all(["th", "td"], recursive=False):
            while (y, x) in grid:
                x += 1
            width = int(str(cell.get("colspan", 1)))
            height = int(str(cell.get("rowspan", 1)))
            if not 1 <= width <= columns - x or not 1 <= height <= len(rows) - y:
                raise ValueError("オッズ表の結合範囲が不正です")
            for j in range(y, y + height):
                for i in range(x, x + width):
                    if (j, i) in grid:
                        raise ValueError("オッズ表のセルが重複しています")
                    grid[j, i] = cell
    if len(grid) != len(rows) * columns:
        raise ValueError("オッズ表に欠落があります")
    return [[grid[y, x] for x in range(columns)] for y in range(len(rows))]


def _lane(cell: Tag) -> int:
    value = normalize("NFKC", cell.get_text(strip=True))
    if not re.fullmatch("[1-6]", value):
        raise ValueError(f"艇番が不正です {value}")
    return int(value)


LABELS = {
    "trifecta": "3連単",
    "trio": "3連複",
    "exacta": "2連単",
    "quinella": "2連複",
    "quinella_place": "拡連複",
    "win": "単勝",
    "place": "複勝",
}
NUMBER = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?"


def _entry(bet: Bet, key: tuple[int, ...], raw: str) -> Trifecta | OtherOdds:
    value = normalize("NFKC", raw)
    odds = low = high = None
    if re.fullmatch(NUMBER, value):
        odds = Decimal(value.replace(",", ""))
    elif match := re.fullmatch(rf"({NUMBER})\s*[-~〜–]\s*({NUMBER})", value):
        low, high = (Decimal(n.replace(",", "")) for n in match.groups())
        if bet == "trifecta":
            raise ValueError(f"倍率の範囲が不正です {raw}")
    elif re.search(r"\d", value):
        raise ValueError(f"倍率が不正です {raw}")
    if bet == "trifecta":
        return Trifecta(
            first_entry=key[0],
            second_entry=key[1],
            third_entry=key[2],
            odds=odds,
            raw_odds=raw,
        )
    sep = "-" if bet == "exacta" else "="
    return OtherOdds(
        bet_type=bet,
        combination=sep.join(map(str, key)),
        odds=odds,
        minimum_odds=low,
        maximum_odds=high,
        raw_odds=raw,
    )


def _table(table: Tag, bet: Bet) -> list[Trifecta | OtherOdds]:
    size = 3 if bet in ("trifecta", "trio") else 1 if bet in ("win", "place") else 2
    ordered = bet in ("trifecta", "exacta")
    columns = 3 if size == 1 else 6 * size
    header, *rows = _grid(table, columns)
    lanes = set(range(1, 7))
    if size > 1 and {_lane(header[x]) for x in range(0, columns, size)} != lanes:
        raise ValueError("表頭の艇番が不正です")
    expected = set((permutations if ordered else combinations)(sorted(lanes), size))
    entries = []
    for row in rows:
        for x in range(0, columns, 3 if size == 1 else size):
            cell = row[2 if size == 1 else x + size - 1]
            if "oddsPoint" not in cell.get("class", []):
                if "is-disabled" in cell.get("class", []) and not cell.get_text(
                    strip=True
                ):
                    continue
                raise ValueError(f"{bet} 倍率欄が不正です")
            key = (
                (_lane(row[0]),)
                if size == 1
                else (_lane(header[x]), *map(_lane, row[x : x + size - 1]))
            )
            if not ordered:
                key = tuple(sorted(key))
            if key not in expected:
                raise ValueError(f"{bet} 組番が不正です {key}")
            expected.remove(key)
            entries.append(_entry(bet, key, cell.get_text(strip=True)))
    # 欠場艇を明記した表だけ、その艇を含む非掲載組を許す。
    absent = {
        _lane(header[x])
        for x in range(0, columns, size)
        if size > 1 and "欠場" in header[x + 1].get_text()
    }
    if not entries or any(absent.isdisjoint(key) for key in expected):
        raise ValueError(f"{bet} 組番が欠落しています")
    return entries


def _cancelled(soup: BeautifulSoup) -> bool:
    # 全国公式オッズ画面の中止告知。日タブの順延だけでは判定しない。
    return "該当レースは中止になりました" in normalize(
        "NFKC", soup.get_text(" ", strip=True)
    )


def parse_odds(
    body: bytes, day: date, stadium: int, race: int, page: str = "odds3t"
) -> OddsSnapshot:
    html = re.sub(r"^<\?xml[^>]*\?>", "", body.decode("utf-8-sig"))
    soup = BeautifulSoup(html, "lxml")
    _identity(soup, day, stadium, race, page)
    tables = soup.select("table:has(.oddsPoint)")
    if page not in PAGES or len(tables) != len(PAGES[page]):
        if page in PAGES and not tables and _cancelled(soup):
            return OddsSnapshot(
                source_updated_at_utc=None,
                is_closing=None,
                entries=[],
                cancelled=True,
            )
        raise ValueError("オッズ表を特定できません")
    entries = []
    for table, bet in zip(tables, PAGES[page], strict=True):
        heading = table.find_previous(["h2", "h3", "h4", "caption"])
        if (
            not heading
            or normalize("NFKC", heading.get_text(strip=True)) != LABELS[bet] + "オッズ"
        ):
            raise ValueError(f"{bet} 見出しが一致しません")
        entries.extend(_table(table, bet))
    stamp = soup.select_one(".tab4_time") or soup.select_one(".tab4_refreshText")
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
