import gzip
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from uuid import uuid4

from boatrace_crawler.clients.base import FetchedBody


@dataclass(frozen=True)
class RawSnapshot:
    source_kind: str
    source_url: str
    fetched_at_utc: datetime
    raw_path: str
    body_sha256: bytes


def save_raw(
    root: Path,
    source_kind: str,
    day: date,
    fetched: FetchedBody,
    extension: str = "json",
) -> RawSnapshot:
    if not re.fullmatch(r"[a-z0-9_]{1,32}", source_kind) or not re.fullmatch(
        r"[a-z0-9]{1,12}", extension
    ):
        raise ValueError("取得元または原文の拡張子が不正です。")
    if fetched.fetched_at_utc.utcoffset() is None:
        raise ValueError("原文の取得日時にはタイムゾーンが必要です。")
    timestamp = fetched.fetched_at_utc.astimezone(UTC)
    filename = f"{timestamp:%Y%m%dT%H%M%S%fZ}-{uuid4().hex}.{extension}.gz"
    relative = PurePosixPath(source_kind, day.isoformat(), filename)
    body_sha256 = hashlib.sha256(fetched.body).digest()
    save_gzip(root / relative, fetched.body)
    return RawSnapshot(
        source_kind, fetched.url, timestamp, relative.as_posix(), body_sha256
    )


def save_gzip(target: Path, body: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
        try:
            with gzip.GzipFile(filename="", fileobj=tmp, mode="wb", mtime=0) as archive:
                archive.write(body)
            tmp.close()
            os.replace(temp_path, target)
        finally:
            temp_path.unlink(missing_ok=True)


def read_raw(root: Path, snapshot: RawSnapshot) -> bytes:
    path = (root / snapshot.raw_path).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("原文パスが RAW_DATA_DIR の外を参照しています。")
    with gzip.open(path, "rb") as archive:
        body = archive.read()
    if hashlib.sha256(body).digest() != snapshot.body_sha256:
        raise ValueError(f"原文の SHA-256 が一致しません ({snapshot.raw_path})。")
    return body


def write_metadata(root: Path, snapshot: RawSnapshot) -> None:
    path = (root / snapshot.raw_path).with_suffix(".meta.json")
    values = {
        **asdict(snapshot),
        "fetched_at_utc": snapshot.fetched_at_utc.isoformat(),
        "body_sha256": snapshot.body_sha256.hex(),
    }
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as tmp:
        temp = Path(tmp.name)
        try:
            json.dump(values, tmp, indent=2)
            tmp.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def load_metadata(root: Path, path: Path, source: str = "open_api") -> RawSnapshot:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        snapshot = RawSnapshot(
            data["source_kind"],
            data["source_url"],
            datetime.fromisoformat(data["fetched_at_utc"]),
            data["raw_path"],
            bytes.fromhex(data["body_sha256"]),
        )
        expected = path.relative_to(root).as_posix().removesuffix(".meta.json") + ".gz"
        if (
            snapshot.raw_path != expected
            or snapshot.source_kind != source
            or len(snapshot.body_sha256) != 32
            or snapshot.fetched_at_utc.utcoffset() is None
        ):
            raise ValueError
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError(f"取得情報が不正です {path}") from exc
    return snapshot
