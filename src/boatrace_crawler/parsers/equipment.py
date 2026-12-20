import re
from datetime import date, datetime
from typing import Literal

from bs4 import BeautifulSoup

type Kind = Literal["motor", "boat"]
KINDS: tuple[Kind, ...] = ("motor", "boat")


def parse_notice(body: bytes, start: date) -> None:
    doc = BeautifulSoup(body.decode(), "lxml")
    title = f"{start:%Y/%m/%d}の展望"
    heading = doc.select_one(".midashi")
    article = doc.select_one(".nextrace_tenbou")
    if not (
        doc.title
        and "ボートレース大村" in doc.title.get_text()
        and heading
        and heading.get_text(strip=True) == title
        and article
    ):
        raise ValueError("大村の展望の日付または掲載欄が不正です")
    # 一部の機材交換や次節の予定を全機入れ替えと誤認しない。
    if not re.search(
        r"(?:^|。)今節から新(?:エンジン|モーター)、新ボートが使用される。",
        "".join(article.get_text().split()),
    ):
        raise ValueError("今節のモーター・ボート一斉交換を確認できません")


def parse_roster(body: bytes, start: date, kind: Kind) -> list[int]:
    doc = BeautifulSoup(body.decode(), "lxml")
    label = {"motor": "モーター", "boat": "ボート"}[kind]
    if (
        not doc.title
        or "ボートレース大村" not in doc.title.get_text()
        or not doc.title.get_text(strip=True).endswith(label + "成績表")
    ):
        raise ValueError(f"大村の{label}成績表ではありません")
    note = doc.select_one("#datacomment")
    match = re.search(
        r"令和(元|\d+)年(\d+)月(\d+)日からの通算成績",
        note.get_text(strip=True) if note else "",
    )
    if (
        not match
        or date(2018 + int(match[1].replace("元", "1")), int(match[2]), int(match[3]))
        != start
    ):
        raise ValueError(f"{label}の通算開始日と交換日が一致しません")
    tables = [
        t
        for t in doc.select("table")
        if [h.get_text(strip=True) for h in t.select("th")[:2]] == ["No.", "算出期間"]
    ]
    if len(tables) != 1:
        raise ValueError("機材の一覧表が不正です")
    rows = tables[0].select("tr")[2:]
    numbers = set()
    for row, detail in zip(rows[::2], rows[1::2], strict=True):
        cells = row.select("td")
        if (
            len(cells) < 2
            or cells[0].get("rowspan") != "2"
            or len(detail.select("td")) != 3
        ):
            raise ValueError("機材明細の構成が不正です")
        number = int(cells[0].get_text(strip=True))
        if not 1 <= number <= 65535 or number in numbers:
            raise ValueError("機材番号の範囲外または重複です")
        # 個別の初出走は節初日より遅い場合がある。算出期間の末日は廃止日ではない。
        first, last = [
            datetime.strptime(x.strip(), "%Y/%m/%d").date()
            for x in re.split("[〜～]", cells[1].get_text(strip=True))
        ]
        if not start <= first <= last:
            raise ValueError("機材の算出期間が不正です")
        numbers.add(number)
    if not numbers:
        raise ValueError("機材番号が未掲載です")
    return sorted(numbers)


def parse_hamanako_roster(body: bytes, start: date, kind: Kind) -> list[int]:
    return parse_site_roster(body, start, kind, 6)


def parse_site_roster(body: bytes, start: date, kind: Kind, stadium: int) -> list[int]:
    from urllib.parse import parse_qs, urlsplit

    doc = BeautifulSoup(body.decode(), "lxml")
    if stadium == 12:
        return _suminoe_roster(doc, start, kind)
    if stadium == 18:
        return _tokuyama_roster(doc, start, kind)
    if stadium == 22:
        return _fukuoka_roster(doc, start, kind)
    if stadium == 16:
        return _kojima_roster(doc, start, kind)
    if stadium == 15:
        return _marugame_roster(doc, start, kind)
    if stadium == 7:
        return _gamagori_roster(doc, start, kind)
    label, title = {
        "motor": ("モーター", "モーターランキング"),
        "boat": ("ボート", "ボートデータ"),
    }[kind]
    prefix = {
        3: "ボートレース江戸川",
        5: "ボートレース多摩川 Official Site",
        6: "ボートレース浜名湖 Official Site",
        8: "ボートレースとこなめ 公式サイト",
        9: "ボートレース津オフィシャルサイト",
        10: "ボートレース三国 Official Site",
        11: "ボートレースびわこ Official Site",
        13: "ボートレース尼崎 Official Site",
        14: "ボートレース鳴門 Official Site",
        19: "ボートレース下関 Official Site",
        20: "ボートレース若松 公式サイト",
        21: "ボートレース芦屋 Official Site",
        23: "ボートレースからつ Official Site",
    }[stadium]
    if stadium == 3:
        title = "攻略データ"
    if stadium == 21 and kind == "motor":
        title = "モーター台帳"
    if stadium == 20:
        title = label + "ランキング"
    if stadium in (5, 8, 9, 10, 14, 19, 23) and kind == "motor":
        title = "モーターデータ"
    separator = "｜" if stadium == 9 else " - "
    if not doc.title or doc.title.get_text(strip=True) != prefix + separator + title:
        raise ValueError("対象場の機材一覧ではありません")
    pattern, fmt = (
        (r"(\d{4}/\d{1,2}/\d{1,2})", "%Y/%m/%d")
        if stadium == 14
        else (r"([0-9]+年[0-9]+月[0-9]+日)", "%Y年%m月%d日")
    )
    dates = re.findall(
        rf"現{label}の使用開始\s*[：:]\s*" + pattern,
        doc.get_text(strip=True),
    )
    if len(dates) != 1 or datetime.strptime(dates[0], fmt).date() != start:
        raise ValueError(f"{label}使用開始日と指定日が一致しません")
    if stadium == 3:
        tables = doc.select(f"table.linetbl.{kind}_data")
        if len(tables) != 1:
            raise ValueError("江戸川の機材一覧がありません")
        rows = tables[0].select(":scope > tr")
        if not rows or [c.get_text(strip=True) for c in rows[0].select("td.bg_item")][
            :3
        ] != [label + "番号", "算出期間", "節数"]:
            raise ValueError("江戸川の機材見出しが不正です")
        numbers = set()
        for row in rows[1:]:
            cells = row.find_all("td", recursive=False)
            if len(cells) != 16:
                raise ValueError("江戸川の機材列数が不正です")
            value = cells[0].get_text(strip=True)
            if (
                not re.fullmatch("[0-9]{3}", value)
                or not int(value)
                or int(value) in numbers
            ):
                raise ValueError("江戸川の機材番号が不正です")
            if kind == "motor":
                link = cells[0].a
                href = urlsplit(link.get("href", "") if link else "")
                if href.path != "motor_setsukan.php" or parse_qs(href.query).get(
                    "m"
                ) != [value]:
                    raise ValueError("江戸川の機番が一致しません")
            numbers.add(int(value))
        if not numbers:
            raise ValueError("江戸川の機材一覧が空です")
        return sorted(numbers)
    # モーターは同じ機材のランキングが左右に並ぶ。左表のみを対象にする。
    tables = doc.select(
        ".motor-tbl.left table" if kind == "motor" else "table.par-table01"
    )
    if stadium == 9:
        # 津は右表が当節込み。左表は前節までで初使用の機番が抜ける。
        selector = ".motor-tbl.right table" if kind == "motor" else "table.par-table01"
        tables = doc.select(selector + ":not(.tbl_history)")
    index = 2 if kind == "motor" else 0
    if stadium in (5, 14):
        tables = doc.select("table.par-table01.normal")
        index = 0
    if stadium == 11:
        tables = doc.select(
            ".left.couple table.com-table01.normal"
            if kind == "motor"
            else ".boatrank table.com-table01.normal"
        )
    if stadium == 23:
        tables = doc.select("table.com-table01.normal")
        index = 0
    if len(tables) != 1 or [
        c.get_text(strip=True) for c in tables[0].select("thead th")
    ][index : index + 1] != [label + "番号"]:
        raise ValueError("機材の番号表が不正です")
    numbers = set()
    for row in tables[0].select(":scope > tbody > tr"):
        cells = row.select("td")
        link = cells[index].select_one("a[href]") if len(cells) > index else None
        if stadium == 9:
            modal = (
                cells[index].select_one("div.history_modal")
                if len(cells) > index
                else None
            )
            if not modal:
                raise ValueError("津の機材番号欄が不正です")
            if link:
                number = int(link.get_text(strip=True))
                heading = modal.select_one(".ttl_history")
                if (
                    not heading
                    or heading.get_text(strip=True) != f"{number}番{label}の節間成績"
                ):
                    raise ValueError("津の機材履歴と番号が一致しません")
            else:
                number = int(modal.get_text(strip=True))
        elif stadium in (11, 23) and kind == "boat":
            if not cells or cells[0].a:
                raise ValueError("ボート番号欄が不正です")
            number = int(cells[0].get_text(strip=True))
        elif stadium in (5, 10, 14, 19, 21) and kind == "boat":
            # 多摩川・三国・鳴門・下関・芦屋は履歴リンクを掲載せず、番号を直接表示する。
            if not cells or "boat_no" not in cells[0].get("class", []) or cells[0].a:
                raise ValueError("ボート番号欄が不正です")
            number = int(cells[0].get_text(strip=True))
        else:
            if not link:
                raise ValueError("機材番号リンクがありません")
            number = int(link.get_text(strip=True))
            params = parse_qs(urlsplit(link["href"]).query)
            history = "index_motor_histdtl" if stadium == 21 else f"index_{kind}_hist"
            if stadium == 20 and kind == "motor":
                check_wakamatsu_motor(link["href"], number)
            elif params.get(f"{kind}_no") not in (
                [str(number)],
                [f"{number:02d}"],
            ) or params.get("page") != [history]:
                raise ValueError("機材番号の履歴リンク不一致")
        if not 1 <= number <= 65535 or number in numbers:
            raise ValueError("機材番号の範囲外または重複です")
        numbers.add(number)
    if not numbers:
        raise ValueError("機材番号が未掲載です")
    return sorted(numbers)


def check_wakamatsu_motor(url: str, number: int) -> None:
    if number <= 0 or url not in (
        f"https://info.wmb.jp/pc/motor.php?no={number}",
        f"https://info.wmb.jp/pc/motor.php?no={number:02d}",
    ):
        raise ValueError("若松のモーター履歴リンク不一致")


def _gamagori_roster(doc: BeautifulSoup, start: date, kind: Kind) -> list[int]:
    # 履歴の集計開始日だけでは交換を断定できないため、公式出走表で確認した世代に限定する。
    dates = doc.select("p.syukei")
    tables = doc.select("table.ta_rank")
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != "モーター・ボート履歴｜BOAT RACE蒲郡オフィシャルサイト"
        or len(dates) != 1
        or len(tables) != 1
    ):
        raise ValueError("蒲郡の機材履歴ではありません")
    if start != date(2026, 8, 11) or not "".join(
        dates[0].get_text().split()
    ).startswith("データ集計：2026/8/11～"):
        raise ValueError("蒲郡の使用開始日が未確認または不一致です")
    rows = tables[0].select("tr")
    if len(rows) < 3 or [th.get_text(strip=True) for th in rows[0].select("th")][
        :2
    ] != ["順位", "No."]:
        raise ValueError("蒲郡の機材番号表が不正です")
    numbers = set()
    for row in rows[2:]:
        links = row.select("td.NO a[href]")
        if len(links) != 1:
            raise ValueError("蒲郡の機材番号リンクが不正です")
        number = int(links[0].get_text(strip=True))
        if (
            not 1 <= number <= 999
            or number in numbers
            or not re.search(
                rf"/{kind}_result/{kind}_result[0-9]{{8}}07{number:03d}\.htm\?type=1$",
                links[0]["href"],
            )
        ):
            raise ValueError("蒲郡の機材番号が重複または履歴と不一致です")
        numbers.add(number)
    return sorted(numbers)


def _marugame_roster(doc: BeautifulSoup, start: date, kind: Kind) -> list[int]:
    label = "モーター" if kind == "motor" else "ボート"
    tables = doc.select("table#mot_list")
    dates = re.findall(
        label + r"使用開始：([0-9]{4}/[0-9]{1,2}/[0-9]{1,2})", doc.get_text(strip=True)
    )
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != "モーター・ボートデータ｜ボートレースまるがめオフィシャルサイト"
        or len(tables) != 1
        or len(dates) != 1
        or datetime.strptime(dates[0], "%Y/%m/%d").date() != start
    ):
        raise ValueError("丸亀の機材一覧・使用開始日が一致しません")
    headers = tables[0].select("thead th")
    if not headers or headers[0].get_text(strip=True) != "▼" + label + "番号":
        raise ValueError("丸亀の機材番号列がありません")
    numbers = set()
    for row in tables[0].select(":scope > tbody > tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != len(headers):
            raise ValueError("丸亀の機材一覧の列数が不正です")
        number = int(cells[0].get_text(strip=True))
        if not 1 <= number <= 65535 or number in numbers:
            raise ValueError("丸亀の機材番号が範囲外または重複しています")
        if kind == "motor":
            link = cells[0].a
            if not link or not link.get("href", "").endswith(
                f"/motor_result/motor_result15{number:03d}.htm"
            ):
                raise ValueError("丸亀の機番と履歴リンクが一致しません")
        numbers.add(number)
    if not numbers:
        raise ValueError("丸亀の機材番号が未掲載です")
    return sorted(numbers)


def _suminoe_roster(doc: BeautifulSoup, start: date, kind: Kind) -> list[int]:
    motor = kind == "motor"
    label = "モーター" if motor else "ボート"
    title = "モーターランキング" if motor else "ボートデータ"
    dates = re.findall(
        rf"現{label}の使用開始\s*[：:]\s*(\d+年\d+月\d+日)", doc.get_text(strip=True)
    )
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != title + "｜ボートレース住之江オフィシャルウェブサイト"
        or len(dates) != 1
        or datetime.strptime(dates[0], "%Y年%m月%d日").date() != start
    ):
        raise ValueError("住之江の機材一覧・使用開始日が不一致です")
    # 前節比の異なる左右のランキングから同一機番を二重登録しない。
    tables = doc.select(".mrank table" if motor else ".boat_wrap table#list")
    idx = 2 if motor else 0
    if len(tables) != 1 or [
        c.get_text(strip=True) for c in tables[0].select("thead th")
    ][idx : idx + 1] != [label + "番号"]:
        raise ValueError("住之江の番号列が不正です")
    numbers = set()
    for row in tables[0].select("tbody tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) <= idx or "col1" not in cells[idx].get("class", []):
            raise ValueError("住之江の機材番号欄が不正です")
        number = int(cells[idx].get_text(strip=True))
        if not 1 <= number <= 999 or number in numbers:
            raise ValueError("住之江の機材番号が範囲外または重複しています")
        if motor:
            link = cells[idx].a
            if not link or not link.get("data-href", "").endswith(
                f"/motor_result/motor_result12{number:03d}.htm"
            ):
                raise ValueError("住之江の履歴と機番が一致しません")
        numbers.add(number)
    if not numbers:
        raise ValueError("住之江の機材一覧が空です")
    return sorted(numbers)


def _tokuyama_roster(doc: BeautifulSoup, start: date, kind: Kind) -> list[int]:
    from urllib.parse import parse_qs, urlsplit

    label = "モーター" if kind == "motor" else "ボート"
    title = "モーターデータ" if kind == "motor" else "ボートデータ"
    dates = re.findall(
        rf"現{label}の使用開始\s*[：:]\s*(\d+年\d+月\d+日)", doc.get_text(strip=True)
    )
    tables = doc.select("table.c_table.u-mt_25")
    if (
        not doc.title
        or doc.title.get_text(strip=True) != f"ボートレース徳山 Official Site - {title}"
        or len(dates) != 1
        or datetime.strptime(dates[0], "%Y年%m月%d日").date() != start
        or len(tables) != 1
        or tables[0].select_one("thead th").get_text(strip=True) != label + "番号"
    ):
        raise ValueError("徳山の機材一覧・使用開始日が一致しません")
    numbers = set()
    for row in tables[0].select(":scope > tbody > tr"):
        cell = row.find("td", recursive=False)
        if not cell:
            raise ValueError("徳山の機材番号欄が不正です")
        if kind == "motor":
            link = cell.a
            if not link:
                raise ValueError("徳山の機番リンクがありません")
            number = int(link.get_text(strip=True))
            params = parse_qs(urlsplit(link.get("href", "")).query)
            if params.get("page") != ["index_motor_hist"] or params.get("motor_no") != [
                str(number)
            ]:
                raise ValueError("徳山のモーター履歴と番号が一致しません")
        else:
            if "boat_no" not in cell.get("class", []) or cell.a:
                raise ValueError("徳山のボート番号欄が不正です")
            number = int(cell.get_text(strip=True))
        if not 1 <= number <= 65535 or number in numbers:
            raise ValueError("徳山の機材番号が範囲外または重複しています")
        numbers.add(number)
    if not numbers:
        raise ValueError("徳山の機材一覧が空です")
    return sorted(numbers)


def _fukuoka_roster(doc: BeautifulSoup, start: date, kind: Kind) -> list[int]:
    from urllib.parse import parse_qs, urlsplit

    # モーター成績には使用開始日が無いため、ボートだけ世代登録する。
    if kind != "boat":
        raise ValueError("福岡のモーター使用開始日は未確認です")
    dates = re.findall(
        r"現ボートの使用開始\s*[：:]\s*(\d+年\d+月\d+日)", doc.get_text(strip=True)
    )
    tables = doc.select("table.table")
    rows = tables[0].select("tr") if tables else []
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != "ボートレース福岡 Official Site - ボート成績"
        or len(dates) != 1
        or datetime.strptime(dates[0], "%Y年%m月%d日").date() != start
        or len(tables) != 1
        or not rows
        or rows[0].select_one("th").get_text(strip=True) != "ボート番号"
    ):
        raise ValueError("福岡のボート一覧・使用開始日が一致しません")
    numbers = set()
    for row in rows[1:]:
        link = row.select_one("td.col1 a")
        if not link:
            raise ValueError("福岡のボート番号リンクがありません")
        number = int(link.get_text(strip=True))
        params = parse_qs(urlsplit(link.get("href", "")).query)
        if (
            params.get("page") != ["index_boat_hist"]
            or params.get("boat_no") != [str(number)]
            or not 1 <= number <= 65535
            or number in numbers
        ):
            raise ValueError("福岡のボート番号が不正です")
        numbers.add(number)
    if not numbers:
        raise ValueError("福岡のボート一覧が空です")
    return sorted(numbers)


def _kojima_roster(doc: BeautifulSoup, start: date, kind: Kind) -> list[int]:
    # 児島のモーターとボートは同じページ名で使用開始日が異なる。
    label = "モーター" if kind == "motor" else "ボート"
    dates = re.findall(
        rf"◆{label}使用開始：(\d{{4}}/\d{{1,2}}/\d{{1,2}})", doc.get_text(strip=True)
    )
    tables = doc.select("table.data_list#data02")
    if (
        not doc.title
        or doc.title.get_text(strip=True)
        != "モーター＆ボート｜ボートレース児島オフィシャルウェブサイト"
        or len(dates) != 1
        or datetime.strptime(dates[0], "%Y/%m/%d").date() != start
        or len(tables) != 1
    ):
        raise ValueError("児島の機材一覧・使用開始日が一致しません")
    headers = tables[0].select("thead th")
    if not headers or headers[0].get_text(strip=True) != label + "番号▼":
        raise ValueError("児島の機材種別が一致しません")
    numbers = set()
    for row in tables[0].select("tbody tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) != len(headers) or "col1" not in cells[0].get("class", []):
            raise ValueError("児島の機材番号欄が不正です")
        number = int(cells[0].get_text(strip=True))
        if not 1 <= number <= 65535 or number in numbers:
            raise ValueError("児島の機材番号が範囲外または重複しています")
        numbers.add(number)
    if not numbers:
        raise ValueError("児島の機材一覧が空です")
    return sorted(numbers)
