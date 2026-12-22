import httpx
import pytest

from boatrace_crawler.clients.base import HttpFetcher


def test_retries_connection_error_and_honors_retry_after(monkeypatch):
    responses = iter([None, 429, 200])
    delays = []
    monkeypatch.setattr("tenacity.nap.time.sleep", delays.append)

    def respond(request):
        code = next(responses)
        if code is None:
            raise httpx.ConnectError("test", request=request)
        return httpx.Response(code, headers={"Retry-After": "4"}, content=b"body")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert (
            HttpFetcher(client, min_interval=0).get("https://example.com").body
            == b"body"
        )
    assert delays == [1, 4]


@pytest.mark.parametrize(("status", "attempts"), [(404, 1), (503, 3)])
def test_stops_after_expected_attempts(status, attempts, monkeypatch):
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _: None)
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(status)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(httpx.HTTPStatusError):
            HttpFetcher(client, min_interval=0).get("https://example.com")
    assert len(requests) == attempts


def test_progress_download_streams_without_calling_network():
    body = b"abcdefghij"
    seen = []

    def respond(request):
        return httpx.Response(200, content=body)

    def progress(received, total):
        seen.append((received, total))

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        fetched = HttpFetcher(client, min_interval=0).get(
            "https://example.com/year.zip", progress=progress
        )
    assert fetched.body == body
    assert seen[0] == (0, len(body))
    assert seen[-1][0] == len(body)


def test_progress_download_keeps_http_error_body():
    def respond(request):
        return httpx.Response(404, content=b"missing")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(httpx.HTTPStatusError) as err:
            HttpFetcher(client, min_interval=0).get(
                "https://example.com/year.zip", progress=lambda *_: None
            )
    assert err.value.response.content == b"missing"
