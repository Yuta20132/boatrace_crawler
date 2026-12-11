import argparse
import gzip
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zoneinfo import ZoneInfo


def collect(day: date, output: Path) -> Path:
    url = f"https://boatraceopenapi.github.io/api/v1/{day:%Y}/{day:%Y%m%d}.json"
    with urlopen(url, timeout=30) as response:
        raw = response.read()
    fetched_at = datetime.now(timezone.utc)
    payload = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("programs"), dict):
        raise ValueError("programs オブジェクトがありません")
    if not isinstance(payload["programs"].get("stadiums"), dict):
        raise ValueError("stadiums オブジェクトがありません")

    folder = output / day.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{fetched_at:%Y%m%dT%H%M%S%fZ}.json.gz"
    with NamedTemporaryFile(dir=folder, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        with gzip.open(temp_path, "wb") as archive:
            archive.write(raw)
        os.replace(temp_path, target)
    finally:
        temp_path.unlink(missing_ok=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Boatrace Open APIの日別JSONを保存")
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(ZoneInfo("Asia/Tokyo")).date(),
                        help="開催日 YYYY-MM-DD（既定は日本時間の当日）")
    parser.add_argument("--output", type=Path, default=Path("data/raw/open_api"))
    args = parser.parse_args()
    try:
        path = collect(args.date, args.output)
    except HTTPError as exc:
        print(f"{args.date}: HTTP {exc.code}", file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError) as exc:
        print(f"{args.date}: {exc}", file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
