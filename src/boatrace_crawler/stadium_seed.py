"""確認済みの場固定情報。未確認の列は入れない。"""

import json
from decimal import Decimal
from typing import Any

# 公式水面図のスタートライン位置のうち、大時計側に記載された幅。
# 三国公式は同じ位置の62mを「スタートライン上のコース幅」と記す。
# 戸田公式はスリット付近のホーム側幅を50mと記す。両岸の和は使わない。
# 尼崎の図は55.937mで、DECIMAL(7,2)に丸めずに格納できないためNULL。
_WIDTHS: dict[int, tuple[str, str]] = {
    1: ("57.5", "https://www.boatrace.jp/static_extra/pc/images/img_water1_01.png"),
    2: ("50", "https://www.boatrace.jp/static_extra/pc/images/img_water1_02.png"),
    3: ("58.2", "https://www.boatrace.jp/static_extra/pc/images/img_water1_03.png"),
    4: ("49", "https://www.boatrace.jp/static_extra/pc/images/img_water1_04.png"),
    5: ("56", "https://www.boatrace.jp/static_extra/pc/images/img_water1_05.png"),
    6: ("59.0", "https://www.boatrace.jp/static_extra/pc/images/img_water1_06.png"),
    7: ("57", "https://www.boatrace.jp/static_extra/pc/images/img_water1_07.png"),
    8: ("57", "https://www.boatrace.jp/static_extra/pc/images/img_water1_08.png"),
    9: ("55", "https://www.boatrace.jp/static_extra/pc/images/img_water1_09.png"),
    10: ("62", "https://www.boatrace.jp/static_extra/pc/images/img_water1_10.png"),
    11: (
        "59",
        "https://www.boatrace-biwako.jp/modules/datafile/images/img-s44-watersurface.png?v=1",
    ),
    12: ("51", "https://www.boatrace.jp/static_extra/pc/images/img_water1_12.png"),
    14: ("55", "https://www.boatrace.jp/static_extra/pc/images/img_water1_14.png"),
    15: ("58.5", "https://www.boatrace.jp/static_extra/pc/images/img_water1_15.png"),
    16: ("59", "https://www.boatrace.jp/static_extra/pc/images/img_water1_16.png"),
    17: ("55", "https://www.boatrace.jp/static_extra/pc/images/img_water1_17.png"),
    18: ("60", "https://www.boatrace.jp/static_extra/pc/images/img_water1_18.png"),
    19: ("50", "https://www.boatrace.jp/static_extra/pc/images/img_water1_19.png"),
    20: ("50", "https://www.boatrace.jp/static_extra/pc/images/img_water1_20.png"),
    21: ("55", "https://www.boatrace.jp/static_extra/pc/images/img_water1_21.png"),
    22: ("63.75", "https://www.boatrace.jp/static_extra/pc/images/img_water1_22.png"),
    23: (
        "55",
        "https://www.boatrace-karatsu.jp/modules/datafile/images/img-s25-map.png?v=20251208",
    ),
    24: ("58", "https://www.boatrace.jp/static_extra/pc/images/img_water1_24.png"),
}

# 場公式が独自計測を案内した場だけ true。江戸川は独自計測案内を確認できない。
_ORIGINAL: dict[int, str] = {
    1: "https://www.kiryu-kyotei.com/sp/ajax/ajax_cyokuzen.php?day=20261202&race=1",
    2: "https://www.boatrace-toda.jp/index_open_pc.html",
    4: "https://www.heiwajima.gr.jp/sp/help/help.htm",
    5: "https://www.boatrace-tamagawa.com/modules/yosou/oriten.php?day=20261218&race=1&if=1",
    6: "https://www.boatrace-hamanako.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1",
    7: "https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/time/time202612190701.htm",
    8: "https://www.boatrace-tokoname.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1",
    9: "https://www.boatrace-tsu.com/modules/yosou/group-tenji.php?day=20261219&race=12&kind=1&if=1",
    10: "https://www.boatrace-mikuni.jp/modules/yosou/group-cyokuzen.php?day=20261218&race=1&kind=2&if=1",
    11: "https://www.boatrace-biwako.jp/modules/yosou/cyokuzen.php?day=20261212&race=1&if=1&kind=2",
    12: "https://www.boatrace-suminoe.jp/asp/suminoe/00info/info.php?page=3",
    13: "https://www.boatrace-amagasaki.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1",
    14: "https://www.n14.jp/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1",
    15: "https://www.marugameboat.jp/faq.htm",
    16: "https://www.kojimaboat.jp/asp/kyogi/16/pc/st0201.htm",
    17: "https://www.boatrace-miyajima.com/race_common/require/kaisai_reload.php?race=1&date=20261219",
    18: "http://www.boatrace-tokuyama.jp/tenji-keisoku/m/?day=20261214&race=1",
    19: "https://www.boatrace-shimonoseki.jp/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1",
    20: "https://www.wmb.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&kind=2&if=1",
    21: "https://www.boatrace-ashiya.com/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1",
    22: "https://www.boatrace-fukuoka.com/modules/yosou/tenji_info.php?day=20261218&race=1&if=1&nowmode=1",
    23: "https://www.boatrace-karatsu.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&if=1&kind=2",
    24: "https://omurakyotei.jp/yosou/sp/syussou/?day=20261219&race=01",
}

_PREFECTURES = (
    "群馬県 埼玉県 東京都 東京都 東京都 静岡県 愛知県 愛知県 三重県 福井県 "
    "滋賀県 大阪府 兵庫県 徳島県 香川県 岡山県 広島県 山口県 山口県 福岡県 "
    "福岡県 福岡県 佐賀県 長崎県"
).split()
_WATER = (
    "fresh fresh brackish sea fresh brackish brackish sea brackish fresh "
    "fresh fresh fresh sea sea sea sea sea sea sea fresh brackish fresh sea"
).split()
_TIDE = (
    False,
    False,
    True,
    True,
    False,
    True,
    False,
    False,
    False,
    False,
    False,
    False,
    False,
    True,
    True,
    True,
    True,
    True,
    True,
    True,
    False,
    True,
    False,
    True,
)
_NAMES = (
    "桐生 戸田 江戸川 平和島 多摩川 浜名湖 蒲郡 常滑 津 三国 びわこ 住之江 "
    "尼崎 鳴門 丸亀 児島 宮島 徳山 下関 若松 芦屋 福岡 唐津 大村"
).split()

FILLABLE = (
    "official_name",
    "prefecture",
    "water_type",
    "has_tide",
    "course_width_m",
    "has_original_exhibition",
)
UNSEEDED = ("latitude", "longitude", "course_direction_deg")


def _place_url(number: int) -> str:
    return (
        f"https://www.boatrace.jp/owpc/pc/site/place/stadium/br{number:02d}/index.html"
    )


def _data_url(number: int) -> str:
    return f"https://www.boatrace.jp/owpc/pc/data/stadium?jcd={number:02d}"


def stadium_facts() -> list[dict[str, Any]]:
    rows = []
    for number, name in enumerate(_NAMES, 1):
        width = _WIDTHS.get(number)
        original = _ORIGINAL.get(number)
        sources = {
            "official_name": _place_url(number),
            "prefecture": _data_url(number),
            "water_type": _data_url(number),
            "has_tide": _data_url(number),
        }
        if width:
            sources["course_width_m"] = width[1]
        if original:
            sources["has_original_exhibition"] = original
        rows.append(
            {
                "stadium_number": number,
                "name": name,
                "official_name": f"{name}ボートレース場",
                "prefecture": _PREFECTURES[number - 1],
                "water_type": _WATER[number - 1],
                "has_tide": _TIDE[number - 1],
                "course_width_m": None if width is None else Decimal(width[0]),
                "has_original_exhibition": True if original else None,
                "latitude": None,
                "longitude": None,
                "course_direction_deg": None,
                "sources": sources,
            }
        )
    return rows


STADIUM_FACTS = stadium_facts()


def _same(current: Any, value: Any) -> bool:
    if isinstance(value, bool):
        return current is not None and bool(current) is value
    if isinstance(value, Decimal):
        return current is not None and Decimal(str(current)) == value
    return current == value


def plan_stadium_fill(
    existing: dict[str, Any], fact: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    """NULLの確認済み列だけを埋め、既存値と既存の出典は残す。"""
    refs = existing.get("reference_urls") or {}
    if isinstance(refs, str):
        refs = json.loads(refs)
    refs = dict(refs)
    updates: dict[str, Any] = {}
    for field in FILLABLE:
        value = fact[field]
        if value is None:
            continue
        current = existing.get(field)
        if current is None:
            updates[field] = value
            refs.setdefault(field, fact["sources"][field])
        elif _same(current, value):
            refs.setdefault(field, fact["sources"][field])
    return updates, refs
