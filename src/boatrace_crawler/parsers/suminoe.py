import json
import re
from datetime import date

from boatrace_crawler.parsers.exhibition import Exhibition
from boatrace_crawler.parsers.omura import Comment, Rating


def parse_suminoe(
    body: bytes, day: date, race: int, page: str
) -> tuple[list[Rating], list[Exhibition], list[Comment]]:
    data = json.loads(body)
    if (
        page != "suminoe_comments"
        or not isinstance(data, dict)
        or data.get("date") != day.strftime("%Y年%m月%d日")
        or not isinstance(data.get("setsu"), dict)
        or data["setsu"].get("jo_id") != "12"
    ):
        raise ValueError("住之江の場・開催日が不一致です")
    races = data.get("race")
    program = data.get("program")
    if races == [] and program == [] and data["setsu"].get("setsu_name") == "非開催日":
        return [], [], []
    if (
        not isinstance(races, list)
        or len(races) != 1
        or not isinstance(races[0], dict)
        or races[0].get("race_id") != f"12{day:%Y%m%d}{race:02d}"
        or races[0].get("race_no") != str(race)
        or not isinstance(program, list)
        or len(program) != 1
        or not isinstance(program[0], list)
    ):
        raise ValueError("住之江のR番号または出走表が不正です")
    lanes = set()
    comments = []
    for row in program[0]:
        if (
            not isinstance(row, dict)
            or row.get("waku") not in list("123456")
            or not re.fullmatch("[1-9][0-9]{3}", str(row.get("racer_id")))
            or not isinstance(row.get("comment"), str)
        ):
            raise ValueError("住之江の選手コメント欄が不正です")
        lane = int(row["waku"])
        if lane in lanes:
            raise ValueError("住之江の枠番が重複しています")
        lanes.add(lane)
        # 新聞社の予想印や発言時刻の推測値は含めない。
        if message := row["comment"].strip():
            comments.append(
                Comment(int(row["racer_id"]), message, "before_race", None, lane)
            )
    if len(lanes) != 6:
        raise ValueError("住之江の枠番が不足しています")
    return [], [], comments
