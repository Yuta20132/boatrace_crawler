import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from unicodedata import normalize
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Comment, Tag
from pydantic import BaseModel, Field

from boatrace_crawler.parsers.open_api.models import (
    EntryProgram,
    EntryResult,
    Payout,
    Preview,
    Race,
    RaceProgram,
    Result,
    Weather,
)
from boatrace_crawler.parsers.wind import IMAGES


class Official(BaseModel):
    title: str | None = None
    grade: str | None = None
    grade_number: int | None = None
    meeting_type: str | None = None
    start: date | None = None
    end: date | None = None
    race: Race | None = None
    conditions: dict = Field(default_factory=dict)
    records: list[dict] = Field(default_factory=list)
    withdrawals: dict[int, list[int]] = Field(default_factory=dict)
    night_basis: str | None = None
    no_event: bool = False


# Open API codes.md の grade_number_source。出走表見出しの is- クラスと対応する。
_RACELIST_GRADES = {
    "SGa": 1,
    "G1b": 2,
    "G2b": 3,
    "G3b": 4,
    "ippan": 5,
    "G1a": 6,
}
# 月間日程の凡例は SG・PG1 と G1・G2 を同じ色にまとめる。一意な色だけコード化する。
_SCHEDULE_GRADES = {"Ippan": 5, "G3": 4}
# 月間日程の凡例にある開催区分。グレード色とは別。
_SCHEDULE_TYPES = {
    "Lady": "オールレディース",
    "Venus": "ヴィーナスシリーズ",
    "Rookie": "ルーキーシリーズ",
    "Takumi": "マスターズリーグ",
}
_RANKS = {"A1": 1, "A2": 2, "B1": 3, "B2": 4}
_PREFECTURES = {
    name: n
    for n, name in enumerate(
        "北海道 青森 岩手 宮城 秋田 山形 福島 茨城 栃木 群馬 埼玉 千葉 東京 神奈川 "
        "新潟 富山 石川 福井 山梨 長野 岐阜 静岡 愛知 三重 滋賀 京都 大阪 兵庫 "
        "奈良 和歌山 鳥取 島根 岡山 広島 山口 徳島 香川 愛媛 高知 福岡 佐賀 長崎 "
        "熊本 大分 宮崎 鹿児島 沖縄".split(),
        1,
    )
} | {
    name: n
    for n, name in enumerate(
        "北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 "
        "千葉県 東京都 神奈川県 新潟県 富山県 石川県 福井県 山梨県 長野県 岐阜県 静岡県 "
        "愛知県 三重県 滋賀県 京都府 大阪府 兵庫県 奈良県 和歌山県 鳥取県 島根県 岡山県 "
        "広島県 山口県 徳島県 香川県 愛媛県 高知県 福岡県 佐賀県 長崎県 熊本県 大分県 "
        "宮崎県 鹿児島県 沖縄県".split(),
        1,
    )
}


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", normalize("NFKC", value))


def _code(table: dict[str, int], label: str) -> int | None:
    return table.get(_compact(label))


def txt(node: Tag | None) -> str:
    return normalize("NFKC", node.get_text(strip=True)).strip() if node else ""


def query(link: Tag) -> dict[str, list[str]]:
    return parse_qs(urlsplit(link["href"]).query)


def number(value: str) -> Decimal | None:
    if value in ("", "-", "--", "欠場", "未計測"):
        return None
    if not re.fullmatch(r"[+-]?\d*\.?\d+", value):
        raise ValueError(f"数値欄が不正です {value}")
    return Decimal(value)


def integer(value: str) -> int | None:
    return int(value) if value not in ("", "-", "--") else None


class UnconfirmedMeetingEnd(ValueError):
    # 表示上の終了日は採用せず、翌月ページで実終了を確認する。
    def __init__(self, obs: Official):
        super().__init__("開催節の両端を確認できません")
        self.obs = obs


def confirmed_meeting_end(partial: Official, confirmed: Official) -> Official:
    if (
        confirmed.start != partial.start
        or confirmed.title != partial.title
        or confirmed.end is None
        or partial.end is None
        or confirmed.end < partial.end
    ):
        raise ValueError("開催節の両端を確認できません")
    return confirmed


def schedule(soup: BeautifulSoup, day: date, stadium: int) -> Official:
    # 月の前後も表示される。リンクのhdは節初日とは限らない。
    link = soup.select_one(f'tbody th a[href$="stadium?jcd={stadium:02d}"]')
    row = link.find_parent("tr") if link else None
    if not row:
        raise ValueError("月間日程の場が不一致です")
    headers = [
        int(next(h.stripped_strings))
        for h in row.find_parent("table").select("thead th")[1:]
    ]
    first = day.replace(day=1) - timedelta(days=headers.index(1))
    if any((first + timedelta(days=n)).day != d for n, d in enumerate(headers)):
        raise ValueError("日程の日付欄が不正です")
    start = first
    for cell in row.select("td"):
        end = start + timedelta(days=int(cell.get("colspan", 1)) - 1)
        if start <= day <= end:
            if not cell.a or not txt(cell) or start == first:
                raise ValueError("開催節の両端を確認できません")
            q = query(cell.a)
            if (
                q.get("jcd") != [f"{stadium:02d}"]
                or not start <= date.fromisoformat(q["hd"][0]) <= end
            ):
                raise ValueError("開催日程リンクが一致しません")
            grade = next(
                (
                    c.removeprefix("is-gradeColor")
                    for c in cell.get("class", [])
                    if c.startswith("is-gradeColor")
                ),
                None,
            )
            obs = Official(
                title=cell.a.get_text(strip=True),
                start=start,
                end=end,
                grade=grade,
                grade_number=_SCHEDULE_GRADES.get(grade) if grade else None,
                meeting_type=_SCHEDULE_TYPES.get(grade) if grade else None,
            )
            if end == first + timedelta(days=len(headers) - 1):
                raise UnconfirmedMeetingEnd(obs)
            return obs
        start = end + timedelta(days=1)
    raise ValueError("日程がありません")


def day_tabs(soup: BeautifulSoup, day: date, obs: Official) -> str:
    label = ""
    for tab in soup.select(".tab2_inner"):
        m = re.match(r"(\d+)月(\d+)日", txt(tab))
        if not m:
            continue
        month, d = map(int, m.groups())
        year = (
            day.year
            + (day.month == 12 and month == 1)
            - (day.month == 1 and month == 12)
        )
        current = date(year, month, d)
        if tab.has_attr("href") and query(tab).get("hd") != [f"{current:%Y%m%d}"]:
            raise ValueError("開催日タブが不一致です")
        if "is-active2" in tab.parent.get("class", []):
            if current != day:
                raise ValueError("選択日が不一致です")
            label = txt(tab.span)
        if txt(tab.span) == "初日":
            obs.start = current
        if txt(tab.span) == "最終日":
            obs.end = current
    if (obs.start and obs.start > day) or (obs.end and obs.end < day):
        raise ValueError("開催期間外です")
    return label


def program_entries(table: Tag) -> list[EntryProgram]:
    entries = []
    for body in table.select("tbody"):
        cells = body.tr.select("td")
        if len(cells) < 8:
            raise ValueError("出走表の列不足")
        info = cells[2].select("div")
        reg, rank = map(str.strip, txt(info[0]).split("/"))
        branch, birth, age, weight = re.split(
            r"/|歳",
            normalize("NFKC", info[-1].get_text("/", strip=True)).replace("歳/", "歳"),
        )
        if query(info[1].a).get("toban") != [reg]:
            raise ValueError("登録番号が不一致です")
        values = {}
        for key, cell in zip(
            ("st", "national", "local", "motor", "boat"), cells[3:8], strict=True
        ):
            lines = [
                normalize("NFKC", x.strip())
                for x in re.split(r"<br\s*/?>", cell.decode_contents())
            ]
            a, b, c = lines
            if key == "st":
                values.update(
                    flying_count=integer(a.removeprefix("F")),
                    late_count=integer(b.removeprefix("L")),
                    average_start_timing=number(c),
                )
            else:
                if key in ("motor", "boat"):
                    values[key + "_number"] = integer(a)
                else:
                    values[key + "_win_rate"] = number(a)
                values[key + "_top_2_percent"] = number(b)
                values[key + "_top_3_percent"] = number(c)
        entries.append(
            EntryProgram(
                entry_number=int(txt(cells[0])),
                number=int(reg),
                name=info[1].get_text(strip=True),
                rank_number_source=rank,
                branch_number_source=branch,
                birthplace_number_source=birth,
                rank_number=_code(_RANKS, rank),
                branch_number=_code(_PREFECTURES, branch),
                birthplace_number=_code(_PREFECTURES, birth),
                age=int(age),
                weight=number(weight.removesuffix("kg")),
                **values,
            )
        )
    return entries


def starts(soup: BeautifulSoup) -> dict[int, dict]:
    result = {}
    for course, box in enumerate(soup.select(".table1_boatImage1"), 1):
        lane = int(txt(box.select_one(".table1_boatImage1Number")))
        if not 1 <= lane <= 6 or lane in result:
            raise ValueError("進入の枠が重複しています")
        value = txt(box.select_one(".table1_boatImage1Time"))
        m = re.match(r"^(F?\d*\.\d{2})(?!\d)", value)
        if m:
            result[lane] = dict(
                course_number=course, start_timing=number(m[1].replace("F", "-"))
            )
        elif value in ("L", "-"):
            result[lane] = dict(course_number=course)
        elif value not in ("", "欠場"):
            raise ValueError("STが不正です")
    return result


def previews(table: Tag, courses: dict) -> list[Preview]:
    rows = []
    for body in table.select("tbody"):
        tr = body.select("tr")
        cells = tr[0].select("td")
        lane = int(txt(cells[0]))
        parts = []
        for li in cells[7].select("li") or [cells[7]]:
            value = txt(li) or (
                normalize("NFKC", li.img.get("alt", "")) if li.img else ""
            )
            m = re.fullmatch(r"(.+?)(?:[×xX](\d+))?", value)
            if m:
                parts.append(dict(name=m[1], quantity=int(m[2] or 1)))
        if txt(cells[7]) and not parts:
            raise ValueError("部品交換欄が不正です")
        timing = number(txt(cells[4]))
        if (
            timing is None
            and lane not in courses
            and not parts
            and not txt(cells[5])
            and not txt(cells[6])
        ):
            continue
        rows.append(
            Preview(
                entry_number=lane,
                weight=number(txt(cells[3]).removesuffix("kg")),
                exhibition_time=timing,
                tilt_adjustment=number(txt(cells[5])),
                propeller=txt(cells[6]) or None,
                parts=parts,
                weight_adjustment=number(txt(tr[2].td).removesuffix("kg")),
                **courses.get(lane, {}),
            )
        )
    return rows


def weather(soup: BeautifulSoup, phase: str) -> list[Weather]:
    data = {}
    for box in soup.select(".weather1_bodyUnit"):
        key = txt(box.select_one(".weather1_bodyUnitLabelTitle"))
        val = txt(box.select_one(".weather1_bodyUnitLabelData"))
        if "is-weather" in box.get("class", []) and key:
            data["weather_number_source"] = key
        if "is-windDirection" in box.get("class", []) and box.p:
            data["wind_direction_number_source"] = next(
                (c for c in box.p.get("class", []) if re.fullmatch("is-wind[0-9]+", c)),
                None,
            )
        for label, field, unit in [
            ("気温", "air_temperature", "°C"),
            ("水温", "water_temperature", "°C"),
            ("波高", "wave_height", "cm"),
            ("風速", "wind_speed", "m"),
        ]:
            if label == key and val.endswith(unit):
                v = val.removesuffix(unit)
                data[field] = number(v) if unit == "°C" else integer(v)
    if not any(v is not None for v in data.values()):
        return []
    data["wind_direction_number"] = IMAGES.get(data.get("wind_direction_number_source"))
    observation = Weather(phase=phase, **data)
    observation.derive_wind("beforeinfo" if phase == "preview" else "raceresult")
    return [observation]


def seconds(value: str) -> Decimal | None:
    if not value or value in ("-", "--"):
        return None
    m = re.fullmatch(r"""(\d+)'([0-5]\d)"(\d{1,3})""", value)
    if not m:
        raise ValueError("走破タイムが不正です")
    return int(m[1]) * 60 + Decimal(f"{m[2]}.{m[3]}")


BETS = dict(
    zip(
        "3連単 3連複 2連単 2連複 拡連複 単勝 複勝".split(),
        "trifecta trio exacta quinella quinella_place win place".split(),
        strict=True,
    )
)


def payouts(table: Tag) -> list[Payout]:
    items = []
    counts = Counter()
    bet = None
    for tr in table.select("tbody tr"):
        cells = [txt(c) for c in tr.select("td")]
        if not any(cells):
            continue
        if len(cells) == 4:
            bet = BETS.get(cells.pop(0))
        if not bet:
            raise ValueError("払戻の賭式が不明です")
        combo, amt, pop = cells
        label = None
        if not re.fullmatch(r"[1-6](?:[-=][1-6]){0,2}", combo):
            label = combo or amt
            combo = None
            if label not in ("不成立", "特払", "返還", "発売なし", "中止"):
                raise ValueError("組番が不正です")
            if amt == label:
                amt = ""
        else:
            sep = "=" if bet in ("trio", "quinella", "quinella_place") else "-"
            lanes = combo.split(sep)
            size = (
                3
                if bet in ("trifecta", "trio")
                else 1
                if bet in ("win", "place")
                else 2
            )
            if (
                len(lanes) != size
                or len(set(lanes)) != size
                or any(len(lane) != 1 for lane in lanes)
            ):
                raise ValueError("賭式と組番が不一致です")
            if sep == "=":
                combo = sep.join(sorted(lanes))
        items.append(
            Payout(
                bet_type=bet,
                item_index=counts[bet],
                combination=combo,
                amount=integer(amt.replace("¥", "").replace(",", "")),
                popularity=integer(pop),
                label=label,
            )
        )
        counts[bet] += 1
    return items


def result(tables: dict[str, Tag], courses: dict, status: str | None) -> Result | None:
    entries = []
    for tr in tables["着"].select("tbody tr") if "着" in tables else []:
        cells = tr.select("td")
        if not txt(tr):
            continue
        place, lane, who, time = map(txt, cells)
        if not place:
            continue
        code = int(place) if place in list("123456") else None
        entries.append(
            EntryResult(
                entry_number=int(lane),
                number=int(who[:4]),
                name=who[4:].strip(),
                place_number=code,
                place_number_source=place,
                accident_info=None if code else place,
                race_time_label=time or None,
                race_time_sec=seconds(time),
                **courses.get(int(lane), {}),
            )
        )
    prizes = payouts(tables["勝式"]) if "勝式" in tables else []
    if not entries and status not in ("void", "cancelled"):
        return None
    if len({e.entry_number for e in entries}) != len(entries):
        raise ValueError("着順の枠が重複しています")

    def field(key: str) -> str:
        return txt(tables[key].td) if key in tables else ""

    return Result(
        entries=entries,
        payouts=prizes,
        result_status=status or "finished",
        technique_number_source=field("決まり手") or None,
        remarks=field("備考") or None,
        refunds=[int(n) for n in re.findall("[1-6]", field("返還"))]
        if "返還" in tables
        else None,
    )


def meeting_rows(soup: BeautifulSoup, page: str, day: date, obs: Official) -> None:
    stages = {id(t): i for i, t in enumerate(soup.select("table"), 1)}
    for tr in soup.select("table tbody tr"):
        cells = [txt(c) for c in tr.select("td")]
        if page == "information":
            if not re.search("欠場|帰郷", txt(tr)):
                continue
            if txt(tr.th) not in (f"{day:%m/%d}", f"{day.month}/{day.day}"):
                continue
            race = re.fullmatch(r"(\d{1,2})R", cells[0])
            reg = re.search(r"(?<!\d)(\d{4})(?!\d)", " ".join(cells[1:]))
            link = tr.select_one('a[href*="toban="]')
            n = query(link)["toban"][0] if link else reg[1] if reg else None
            if race and n:
                obs.withdrawals.setdefault(int(race[1]), []).append(int(n))
            continue
        if not any(cells):
            continue
        table = tr.find_parent("table")
        headers = txt(table.thead)
        required = (
            ("登録番号", "モーター", "ボート", "前検タイム")
            if page == "rankingmotor"
            else ("登録番号", "得点率", "得点", "減点")
        )
        if not all(k in headers for k in required) or len(cells) != (
            9 if page == "rankingmotor" else 11
        ):
            raise ValueError("節別表の見出し・列数が不正です")
        row = dict(racer_number=int(cells[1]))
        if page == "rankingmotor":
            row.update(
                motor_number=integer(cells[4]),
                boat_number=integer(cells[6]),
                time_sec=number(cells[8]),
            )
        else:
            row.update(
                stage_index=stages[id(table)],
                stage_label=txt(table.find_previous(class_="title9_mainLabel")) or None,
                ranking=int(cells[0]) if cells[0].isdigit() else None,
                score_rate=number(cells[4]),
                points=integer(cells[6]),
                penalty_points=integer(cells[7]),
                remarks=cells[-1] or None,
            )
        obs.records.append(row)
    if page != "information" and not obs.records:
        raise ValueError("節の明細がありません")


def _classes(node: Tag) -> list[str]:
    return node.get("class", [])


def _empty_meeting_page(
    soup: BeautifulSoup, page: str, label: str, identity: dict[str, list[str]]
) -> bool:
    # 一般戦の特記事項・得点率はタブが無く、データなしの表示だけを返す。
    # ページ名とタブの開催日・場、データなしの表示がそろった場合だけ空として扱う。
    if page not in ("information", "pointrank"):
        return False
    if txt(soup.title).split("|")[0] != label:
        return False
    frames = soup.select(".contentsFrame1_inner")
    if len(frames) != 1:
        return False
    frame = frames[0]
    if any(
        not isinstance(s, Comment) and s.strip()
        for s in frame.find_all(string=True, recursive=False)
    ):
        return False
    blocks = frame.find_all(recursive=False)
    if len(blocks) < 2 or "tab3" not in _classes(blocks[0]):
        return False
    tabs = blocks[0].select("li")
    if not tabs or any(
        "is-active" in _classes(tab)
        or label in txt(tab)
        or not tab.a
        or not tab.a.has_attr("href")
        or f"/race/{page}?" in tab.a["href"]
        or query(tab.a) != identity
        for tab in tabs
    ):
        return False
    if not any("/race/raceindex?" in tab.a["href"] for tab in tabs):
        return False
    body = blocks[1:]
    if page == "pointrank":
        return (
            len(body) == 1
            and "title12" in _classes(body[0])
            and body[0].select_one(".title12_title") is not None
            and _compact(txt(body[0])) == "※データはありません。"
        )
    if len(body) % 2:
        return False
    for head, table in zip(body[::2], body[1::2], strict=True):
        rows = table.select("tr")
        if (
            "title7" not in _classes(head)
            or not txt(head.select_one(".title7_mainLabel"))
            or "table1" not in _classes(table)
            or len(table.select("table")) != 1
            or len(rows) != 1
            or len(rows[0].find_all(["td", "th"])) != 1
            or _compact(txt(rows[0])) != "※現在、お知らせはありません。"
            or _compact(txt(table)) != _compact(txt(rows[0]))
        ):
            return False
    return True


def parse_official(
    body: bytes,
    day: date,
    stadium: int,
    race: int | None,
    page: str,
    *,
    fetched_on: date | None = None,
) -> Official:
    soup = BeautifulSoup(
        re.sub(r"^\s*<\?xml.*?\?>", "", body.decode("utf-8-sig")), "lxml"
    )
    if page == "meeting_schedule":
        return schedule(soup, day, stadium)
    heading = soup.select_one(".heading2_title")
    if not heading or not soup.select_one(
        f'.heading2_area img[src$="_{stadium:02d}.png"]'
    ):
        raise ValueError("開催場が一致しません")
    source = next(
        (c[3:] for c in heading.get("class", []) if c.startswith("is-")),
        None,
    )
    # 既存の grade_label は末尾の a を除いた表記を維持する。
    grade = source.removesuffix("a") if source else None
    obs = Official(
        title=heading.h2.get_text(strip=True),
        grade=grade,
        grade_number=_RACELIST_GRADES.get(source) if source else None,
    )
    identity = {"hd": [f"{day:%Y%m%d}"], "jcd": [f"{stadium:02d}"]}
    labels = {
        "rankingmotor": "前検タイム",
        "pointrank": "得点率一覧",
        "information": "レース特記事項",
    }
    if page in labels:
        if not any(
            query(a) == identity for a in soup.select('a[href*="/race/raceindex?"]')
        ):
            raise ValueError("節ページが一致しません")
        if not any(labels[page] in txt(x) for x in soup.select("li.is-active")):
            if source == "ippan" and _empty_meeting_page(
                soup, page, labels[page], identity
            ):
                obs.no_event = True
                return obs
            raise ValueError("節ページが一致しません")
        meeting_rows(soup, page, day, obs)
        return obs
    links = soup.select(
        f'th:not(.is-thColor2):not(.is-thColor3) > a[href*="/race/{page}?"]'
    )
    if (
        len(links) != 1
        or txt(links[0]) != f"{race}R"
        or query(links[0]) != identity | {"rno": [str(race)]}
    ):
        raise ValueError("開催日・場・R・ページが一致しません")
    day_label = day_tabs(soup, day, obs)
    tables = {txt(t.th): t for t in soup.select("table") if t.th}
    detail = txt(soup.select_one(".title16_titleDetail__add2020"))
    labels_text = txt(soup.select_one(".title16__add2020")) + txt(
        soup.select_one(".is-active2")
    )
    labels_text += " ".join(
        img["alt"] for img in soup.select(".title16__add2020 img[alt]")
    )
    for label, key in [
        ("進入固定", "is_fixed_entry"),
        ("安定板", "has_stabilizer"),
        ("周回短縮", "is_shortened"),
    ]:
        if label in labels_text:
            obs.conditions[key] = label + "解除" not in labels_text
    status = None
    for label, code in [
        ("中止", "cancelled"),
        ("順延", "postponed"),
        ("不成立", "void"),
    ]:
        if label in labels_text or (
            "備考" in tables and label in txt(tables["備考"].td)
        ):
            status = code
            obs.conditions.update(
                race_status=code, status_label=label, is_cancelled=code == "cancelled"
            )
            break
    # 締切後の中止は結果欄の見出し「レース中止」だけに出る。当日の見出しは後から
    # 順延に変わることがあるため、開催日より後のJST日に取得した画面だけで採用する。
    # 順延日にも同じ見出しが出るため、日タブなどの状態を優先する。
    # 着順・払戻の表がある画面には使わない。
    if (
        status is None
        and fetched_on is not None
        and fetched_on > day
        and page == "raceresult"
        and "着" not in tables
        and "勝式" not in tables
        and [txt(h) for h in soup.select(".title12 > .title12_title")] == ["レース中止"]
    ):
        status = "cancelled"
        obs.conditions.update(
            race_status=status, status_label="レース中止", is_cancelled=True
        )
    r = Race(
        race_date=day,
        stadium_number=stadium,
        race_number=race,
        program=RaceProgram(),
        entries=[],
        previews=[],
        weather=[],
        result=None,
    )
    obs.race = r
    if page == "racelist":
        match = re.search(r"(\d{3,4})m", detail)
        deadlines = links[0].find_parent("table").select("td")
        close = (
            txt(deadlines[race])
            if len(deadlines) > race and "締切" in txt(deadlines[0])
            else ""
        )
        n = re.match(r"(\d+)日目", day_label)
        r.program = RaceProgram(
            title=obs.title,
            subtitle=detail[: match.start()].strip() if match else detail or None,
            distance=int(match[1]) if match else None,
            closed_at=f"{day} {close}:00"
            if re.fullmatch(r"\d{1,2}:\d{2}", close)
            else None,
            day_number_source=day_label or None,
            day_number=int(n[1]) if n else 1 if day_label == "初日" else None,
            grade_number_source=grade,
            grade_number=obs.grade_number,
        )
        if soup.select_one('.heading2 .is-night,.heading2 [alt="ナイター"]'):
            obs.night_basis = "official"
        elif any(
            re.fullmatch(r"(?:1[89]|2[0-3]):[0-5]\d", txt(cell))
            for cell in deadlines[1:]
        ):
            obs.night_basis = "inferred"
        if "枠" in tables:
            r.entries = program_entries(tables["枠"])
        if not status and sorted(e.entry_number for e in r.entries) != list(
            range(1, 7)
        ):
            raise ValueError("出走表の枠が不正です")
    elif page == "beforeinfo":
        if "枠" in tables:
            r.previews = previews(tables["枠"], starts(soup))
        r.weather = weather(soup, "preview")
    elif page == "raceresult":
        r.result = result(tables, starts(soup), status)
        if r.result:
            r.weather = weather(soup, "result")
    else:
        raise ValueError("画面が不明です")
    return obs
