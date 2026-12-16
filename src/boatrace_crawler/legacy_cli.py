import argparse
import json
import sys
from datetime import date
from pathlib import Path

import httpx
from pydantic import ValidationError

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.open_api import SOURCE_KIND, daily_url, today_jst
from boatrace_crawler.config import RawSettings
from boatrace_crawler.storage.raw_storage import save_gzip


def collect(day: date, output: Path) -> Path:
    with httpx.Client(follow_redirects=True) as client:
        fetched = HttpFetcher(client).get(daily_url(day))
    payload = json.loads(fetched.body)
    if not isinstance(payload, dict) or not isinstance(payload.get("programs"), dict):
        raise ValueError("programs オブジェクトがありません")
    if not isinstance(payload["programs"].get("stadiums"), dict):
        raise ValueError("stadiums オブジェクトがありません")

    target = (
        output / day.isoformat() / f"{fetched.fetched_at_utc:%Y%m%dT%H%M%S%fZ}.json.gz"
    )
    save_gzip(target, fetched.body)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Boatrace Open APIの日別JSONを保存")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help="開催日 YYYY-MM-DD（既定は日本時間の当日）",
    )
    parser.add_argument(
        "--output", type=Path, help="保存先（既定は RAW_DATA_DIR/open_api）"
    )
    args = parser.parse_args()
    day = args.date or today_jst()
    try:
        output = (
            args.output
            if args.output is not None
            else RawSettings().raw_data_dir / SOURCE_KIND
        )
        path = collect(day, output)
    except httpx.HTTPStatusError as exc:
        print(f"{day}: HTTP {exc.response.status_code}", file=sys.stderr)
        return 1
    except (httpx.RequestError, OSError, ValidationError, ValueError) as exc:
        print(f"{day}: {exc}", file=sys.stderr)
        return 1
    print(path)
    return 0
