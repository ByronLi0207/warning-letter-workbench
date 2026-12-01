from io import BytesIO
from urllib.error import HTTPError

import pytest

from docai import source


def test_fda_requests_share_the_longest_policy_delay_across_caches(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    first = source.FDAClient(tmp_path / "cache-a")
    second = source.FDAClient(tmp_path / "cache-b")
    clock = [source.time.time()]
    calls = []
    monkeypatch.setattr(source.time, "time", lambda: clock[0])

    def delay(seconds):
        clock[0] += seconds

    monkeypatch.setattr(source.time, "sleep", delay)

    class FDAFixture:
        def open(self, request, timeout):
            calls.append(clock[0])
            return BytesIO(b"letter")

    for client, delay_seconds in ((first, 45), (second, 30)):
        client.opener = FDAFixture()
        source._write(client.path_for(source.ROBOTS_URL),
                      f"User-agent: *\nCrawl-delay: {delay_seconds}\n".encode())
    urls = [source.ORIGIN + source.LETTER_PATH + "example-" + str(index) for index in range(3)]
    assert first.get(urls[0]) == b"letter"
    assert second.get(urls[1]) == b"letter"
    assert second.get(urls[2]) == b"letter"
    assert [later - earlier for earlier, later in zip(calls, calls[1:])] == [45, 45]
    assert first.get(urls[0]) == b"letter"
    assert len(calls) == 3


def test_final_retry_after_is_shared_across_cache_directories(tmp_path, monkeypatch):
    pacing = tmp_path / "host-state"
    first = source.FDAClient(tmp_path / "cache-a", pacing_dir=pacing)
    second = source.FDAClient(tmp_path / "cache-b", pacing_dir=pacing)
    clock = [source.time.time()]
    final_error = []
    attempts = []
    monkeypatch.setattr(source.time, "time", lambda: clock[0])
    monkeypatch.setattr(source.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    letter = source.ORIGIN + source.LETTER_PATH + "example"

    class UnavailableFDA:
        def open(self, request, timeout):
            final_error.append(clock[0])
            raise HTTPError(request.full_url, 429, "fixture", {"Retry-After": "90"}, None)

    class AvailableFDA:
        def open(self, request, timeout):
            attempts.append(clock[0])
            return BytesIO(b"available")

    for client in (first, second):
        source._write(client.path_for(source.ROBOTS_URL), b"User-agent: *\nCrawl-delay: 30\n")
    first.opener = UnavailableFDA()
    second.opener = AvailableFDA()
    with pytest.raises(HTTPError, match="429"):
        first.get(letter)
    assert len(final_error) == 3
    assert second.get(letter) == b"available"
    assert attempts[0] - final_error[-1] == 90
