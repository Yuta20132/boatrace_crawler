from datetime import date, datetime

from lxml import etree

from boatrace_crawler.parsers.equipment_report import EquipmentReport
from boatrace_crawler.parsers.exhibition import Exhibition, decimal_value


def _xml(body: bytes, tag: str) -> etree._Element:
    try:
        root = etree.fromstring(
            body,
            etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False),
        )
    except etree.XMLSyntaxError as exc:
        raise ValueError("戸田のXMLが不正です") from exc
    if root.tag != tag or root.getroottree().docinfo.doctype:
        raise ValueError("戸田のXMLの形式が一致しません")
    return root


def _field(node: etree._Element, tag: str) -> str:
    fields = node.findall(tag)
    if len(fields) != 1 or len(fields[0]):
        raise ValueError(f"戸田の{tag}欄が不正です")
    return (fields[0].text or "").strip()


def parse_toda(body: bytes) -> tuple[list[Exhibition], dict[int, str]]:
    root = _xml(body, "table")
    rows = root.findall("record")
    if not len(root):
        if (root.text or "").strip():
            raise ValueError("戸田の展示XMLの内容が不明です")
        return [], {}
    if len(rows) != 6 or len(root) != 6:
        raise ValueError("戸田の艇数が不正です")
    times = []
    names = {}
    for row in rows:
        lane = int(_field(row, "teiban"))
        name = "".join(_field(row, "name").split())
        if lane in names or lane not in range(1, 7) or not name:
            raise ValueError("戸田の枠・氏名が不正です")
        names[lane] = name
        # ttime は全国共通の展示。戸田独自の未計測表示はハイフン。
        values = [_field(row, k) for k in ("rnd", "cnr", "str")]
        times.append(
            Exhibition(
                lane,
                *(decimal_value(v if v not in ("", "-") else None) for v in values),
            )
        )
    if not any(
        v is not None
        for t in times
        for v in (t.lap_time_sec, t.turn_time_sec, t.straight_time_sec)
    ):
        times = []
    return times, names


def parse_toda_report(body: bytes, kind: str, day: date) -> EquipmentReport:
    root = _xml(body, "boatrace")
    if len(root) != 1 or root[0].tag != "record" or root[0].get("jcd") != "02":
        raise ValueError("戸田の機材ランキングではありません")
    key = {"motor": "mno", "boat": "bno"}[kind]
    periods = {}
    for row in root[0]:
        if row.tag != "rank":
            raise ValueError("戸田のランキング行が不正です")
        number = int(_field(row, key))
        start, end = (
            datetime.strptime(x, "%Y/%m/%d").date()
            for x in _field(row, "sdate").split("〜")
        )
        if not 1 <= number <= 65535 or number in periods or not start <= end <= day:
            raise ValueError("戸田の機材番号または算出期間が不正です")
        periods[number] = (start, end)
    if not periods or max(end for _, end in periods.values()) != day:
        raise ValueError("戸田のランキング集計日が一致しません")
    return EquipmentReport(periods)
