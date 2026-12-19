"""https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/codes.md"""

VERSION = "start-line-v1"
API_SOURCES = ("open_api", "archive", "archive_zip")
OFFICIAL_SOURCES = ("beforeinfo", "raceresult")
DIRECTIONS = "北 北北東 北東 東北東 東 東南東 南東 南南東 南 南南西 南西 西南西 西 西北西 北西 北北西 無風".split()
LABELS = {label: i for i, label in enumerate(DIRECTIONS, 1)}
IMAGES = {f"is-wind{i}": i for i in range(1, 18)}


def classify_wind(source: str, number: int | None, label: str | None) -> str | None:
    # 公式の矢印とv1の方位名はスタートライン基準。真北基準の風は対象外。
    if source in OFFICIAL_SOURCES:
        number = IMAGES.get(label or "")
    elif source in API_SOURCES:
        if number is None:
            number = LABELS.get(label or "")
        elif label and LABELS.get(label) != number:
            return None
    else:
        return None
    if number is None or not 1 <= number <= 17:
        return None
    if number == 17:
        return "無風"
    if 3 <= number <= 7:
        return "追い風"
    if 11 <= number <= 15:
        return "向かい風"
    return "横風"
