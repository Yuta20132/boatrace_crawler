from collections.abc import Iterator
from datetime import date, timedelta
from io import BytesIO
from zipfile import ZipFile

from .open_api import Race, parse_daily


def year_members(body: bytes, year: int) -> Iterator[tuple[date, str, list[Race]]]:
    # ディスクへ展開せず、日付から生成した名前のメンバーだけを読む。
    with ZipFile(BytesIO(body)) as archive:
        day = date(year, 1, 1)
        names = [i.filename for i in archive.infolist() if not i.is_dir()]
        expected = {
            f"{year}/{day + timedelta(days=i):%Y%m%d}.json"
            for i in range((date(year + 1, 1, 1) - day).days)
        }
        if set(names) != expected or len(names) != len(expected):
            raise ValueError("年別ZIPの日付に重複・不足または対象外ファイルがあります")
        while day.year == year:
            name = f"{year}/{day:%Y%m%d}.json"
            if archive.getinfo(name).file_size > 32 * 1024 * 1024:
                raise ValueError(f"{name}: 日別JSONのサイズ超過")
            yield day, name, parse_daily(archive.read(name), day)
            day += timedelta(days=1)
