from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from threading import Lock
from time import monotonic, sleep

import httpx
from tenacity import RetryCallState, Retrying, retry_if_exception, stop_after_attempt
from tenacity.wait import wait_exponential


@dataclass(frozen=True)
class FetchedBody:
    url: str
    body: bytes
    fetched_at_utc: datetime


def _retryable(error: BaseException) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in {429, 500, 502, 503, 504}
    return isinstance(
        error, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)
    )


def _retry_delay(state: RetryCallState) -> float:
    error = state.outcome.exception() if state.outcome is not None else None
    if isinstance(error, httpx.HTTPStatusError):
        header = error.response.headers.get("Retry-After", "").strip()
        if header.isascii() and header.isdecimal() and len(header) <= 10:
            return float(header)
        if header:
            try:
                retry_at = parsedate_to_datetime(header)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                return max(0, (retry_at - datetime.now(UTC)).total_seconds())
            except TypeError, ValueError, OverflowError:
                pass
    return wait_exponential(multiplier=1, max=8)(state)


class HttpFetcher:
    def __init__(self, client: httpx.Client, min_interval: float = 1) -> None:
        self._client = client
        self._min_interval = min_interval
        self._last_request: dict[str, float] = {}
        self._lock = Lock()

    def get(
        self,
        url: str,
        *,
        progress: Callable[[int, int | None], None] | None = None,
    ) -> FetchedBody:
        retry = Retrying(
            retry=retry_if_exception(_retryable),
            stop=stop_after_attempt(3),
            wait=_retry_delay,
            reraise=True,
        )
        return retry(self._get, url, progress)

    def _get(
        self, url: str, progress: Callable[[int, int | None], None] | None = None
    ) -> FetchedBody:
        host = httpx.URL(url).host
        with self._lock:
            wait = self._last_request.get(host, 0) + self._min_interval - monotonic()
            if wait > 0:
                sleep(wait)
            self._last_request[host] = monotonic()
        timeout = httpx.Timeout(30, connect=5)
        if progress is None:
            # 日別など既存の取得は一括受信のままにし、年別ZIPだけ分割受信する。
            response = self._client.get(url, timeout=timeout)
            fetched_at_utc = datetime.now(UTC)
            response.raise_for_status()
            return FetchedBody(url, response.content, fetched_at_utc)
        # 受信完了時刻は全文が揃った時点。途中の進捗表示では取得日時を変えない。
        with self._client.stream("GET", url, timeout=timeout) as response:
            if response.is_error:
                response.read()
                response.raise_for_status()
            chunks: list[bytes] = []
            received = 0
            total = _content_length(response)
            progress(0, total)
            for chunk in response.iter_bytes():
                chunks.append(chunk)
                received += len(chunk)
                progress(received, total)
            fetched_at_utc = datetime.now(UTC)
            return FetchedBody(url, b"".join(chunks), fetched_at_utc)


def _content_length(response: httpx.Response) -> int | None:
    raw = response.headers.get("content-length", "").strip()
    if raw.isascii() and raw.isdecimal():
        return int(raw)
    return None
