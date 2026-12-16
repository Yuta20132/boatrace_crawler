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
