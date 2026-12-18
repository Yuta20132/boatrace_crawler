import argparse
import json
import sys
from datetime import date
from pathlib import Path

import httpx
from pydantic import ValidationError

from boatrace_crawler.clients.base import HttpFetcher
from boatrace_crawler.clients.open_api import (
    SOURCE_KIND,
    TODAY_URL,
    daily_url,
    today_jst,
)
from boatrace_crawler.config import RawSettings
from boatrace_crawler.storage.raw_storage import save_gzip


def collect(day: date | None, output: Path) -> Path:
    """原文を取得し、保存した gzip のパスを返す。"""
    path, _ = _collect(day, output)
    return path


def _collect(day: date | None, output: Path) -> tuple[Path, dict[str, object]]:
    # 当日分は配信元の固定 URL を使う。日付を指定した場合は従来の日別 URL を使う。
    url = TODAY_URL if day is None else daily_url(day)
    storage_day = day if day is not None else today_jst()
    with httpx.Client(follow_redirects=True) as client:
        fetched = HttpFetcher(client).get(url)

    # 開催がない日は場の一覧が空でもよい。ここでは API の外枠を確認する。
    payload = json.loads(fetched.body)
    if not isinstance(payload, dict) or not isinstance(payload.get("programs"), dict):
        raise ValueError("programs オブジェクトがありません")
    if not isinstance(payload["programs"].get("stadiums"), dict):
        raise ValueError("stadiums オブジェクトがありません")

    target = (
        output
        / storage_day.isoformat()
        / f"{fetched.fetched_at_utc:%Y%m%dT%H%M%S%fZ}.json.gz"
    )
    # 再検証に使えるよう、gzip には整形前の受信バイト列を保存する。
    save_gzip(target, fetched.body)
    return target, payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Boatrace Open APIの日別JSONを保存")
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help="開催日 YYYY-MM-DD（省略時は today.json）",
    )
    parser.add_argument(
        "--output", type=Path, help="保存先（既定は RAW_DATA_DIR/open_api）"
    )
    parser.add_argument(
        "--print-json", action="store_true", help="取得内容を整形して標準出力に表示する"
    )
    args = parser.parse_args()
    try:
        output = (
            args.output
            if args.output is not None
            else RawSettings().raw_data_dir / SOURCE_KIND
        )
        path, payload = _collect(args.date, output)
        if args.print_json:
            # JSON を別ファイルにリダイレクトできるよう、保存先は標準エラーに出す。
            # 日本語はそのまま表示し、未掲載の null や確認済みの空配列も維持する。
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            print(f"原文の保存先 {path}", file=sys.stderr)
        else:
            print(path)
    except httpx.HTTPStatusError as exc:
        print(
            f"{args.date or 'today.json'}: HTTP {exc.response.status_code}",
            file=sys.stderr,
        )
        return 1
    except (httpx.RequestError, OSError, ValidationError, ValueError) as exc:
        print(f"{args.date or 'today.json'}: {exc}", file=sys.stderr)
        return 1
    return 0
