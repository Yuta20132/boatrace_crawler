import gzip
import hashlib
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from boatrace_crawler.clients.base import FetchedBody, HttpFetcher
from boatrace_crawler.legacy_cli import collect, main
from boatrace_crawler.services.collect_raw import collect_raw
from boatrace_crawler.storage.raw_storage import read_raw, save_raw


def test_raw_collection_preserves_body_and_each_acquisition(tmp_path):
    body = b'{"programs": {"stadiums": {}}}\n'
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body))
    ) as client:
        day = date(2026, 12, 1)
        fetcher = HttpFetcher(client, min_interval=0)
        first = collect_raw(fetcher, tmp_path, day)
        second = collect_raw(fetcher, tmp_path, day)

    assert first.raw_path.startswith("open_api/2026-12-01/")
    assert first.raw_path != second.raw_path
    assert first.fetched_at_utc.tzinfo is UTC
    assert first.body_sha256 == second.body_sha256 == hashlib.sha256(body).digest()
    assert read_raw(tmp_path, first) == read_raw(tmp_path, second) == body

    (tmp_path / first.raw_path).write_bytes(gzip.compress(b"changed"))
    with pytest.raises(ValueError, match="SHA-256"):
        read_raw(tmp_path, first)


def test_failed_file_publication_leaves_no_partial_file(tmp_path, monkeypatch):
    def fail_rename(_temp_path, _target):
        raise OSError("rename failed")

    monkeypatch.setattr("boatrace_crawler.storage.raw_storage.os.replace", fail_rename)
    fetched = FetchedBody("https://example.com", b"body", datetime.now(UTC))
    with pytest.raises(OSError, match="rename failed"):
        save_raw(tmp_path, "open_api", date(2026, 12, 1), fetched)
    assert not list((tmp_path / "open_api" / "2026-12-01").iterdir())


@pytest.mark.parametrize(
    ("day", "url_suffix"),
    [(None, "/today.json"), (date(2026, 12, 1), "/2026/20261201.json")],
)
def test_legacy_collection_preserves_filename_and_output(
    tmp_path, monkeypatch, day, url_suffix
):
    body = b'{"programs":{"stadiums":{}}}'
    fetched = FetchedBody(
        "https://example.com", body, datetime(2026, 12, 1, tzinfo=UTC)
    )
    monkeypatch.setattr(
        "boatrace_crawler.legacy_cli.today_jst", lambda: date(2026, 12, 1)
    )

    def get(_fetcher, url):
        assert url == f"https://boatraceopenapi.github.io/api/v1{url_suffix}"
        return fetched

    monkeypatch.setattr(HttpFetcher, "get", get)
    path = collect(day, tmp_path)
    assert path.relative_to(tmp_path) == Path(
        "2026-12-01/20261201T000000000000Z.json.gz"
    )
    assert gzip.decompress(path.read_bytes()) == body


def test_print_json_outputs_readable_payload_and_keeps_original(
    tmp_path, monkeypatch, capsys
):
    body = '{"programs":{"stadiums":{"24":{"name":"大村","result":null}}}}'.encode()
    fetched = FetchedBody(
        "https://example.com", body, datetime(2026, 12, 1, tzinfo=UTC)
    )
    monkeypatch.setattr(HttpFetcher, "get", lambda _self, _url: fetched)
    monkeypatch.setattr(
        sys, "argv", ["crawler.py", "--output", str(tmp_path), "--print-json"]
    )

    assert main() == 0
    stdout, stderr = capsys.readouterr()
    assert json.loads(stdout) == json.loads(body)
    assert '\n  "programs":' in stdout
    assert "大村" in stdout
    (raw_path,) = tmp_path.rglob("*.json.gz")
    assert str(raw_path) in stderr
    assert gzip.decompress(raw_path.read_bytes()) == body
