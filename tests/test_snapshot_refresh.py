import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from docai import source


@pytest.mark.parametrize('status', (None, 403, 429))
def test_interrupted_refresh_keeps_the_prior_generation_and_cached_response(tmp_path, monkeypatch, status):
    first = source.ORIGIN + source.LETTER_PATH + "example-first"
    second = source.ORIGIN + source.LETTER_PATH + "example-second"
    third = source.ORIGIN + source.LETTER_PATH + "example-third"
    urls = [first]
    interrupt_at = set()
    downloads = []
    cache = tmp_path / "cache"

    class Client:
        def __init__(self, cache_dir):
            self.cache_dir = cache_dir
            self.rules = SimpleNamespace(delay=30)

        def path_for(self, url):
            return self.cache_dir / (source.digest(url.encode()) + ".body")

        def get(self, url):
            target = self.path_for(url)
            if target.is_file():
                return target.read_bytes()
            if url in interrupt_at:
                if status is None:
                    raise KeyboardInterrupt
                raise HTTPError(url, status, 'Fixture response', None, None)
            downloads.append(url)
            body = (
                '<div role="main"><p class="content-type-label">WARNING LETTER</p>'
                '<p>FDA investigated quality controls and found compliance issues. '
                + "A complete response was requested. " * 8
                + "</p></div>"
            ).encode()
            source._write(target, body)
            return body

    def inventory(client, _start, _end):
        client.get(source.ARCHIVE_URL)
        client.get(source.ROBOTS_URL)
        return [
            {
                "source_url": url, "letter_date": "2025-07-01",
                "company": "Demo Evidence, M.D." if url == third else "Example Company",
            }
            for url in urls
        ], [], 0, 0

    monkeypatch.setattr(source, "FDAClient", Client)
    monkeypatch.setattr(source, "_inventory", inventory)
    output = tmp_path / "records" / "letters.jsonl"
    manifest = tmp_path / "release" / "manifest.json"
    population = manifest.with_name("source_population.jsonl")

    def collect():
        source.collect(
            date(2025, 1, 1), date(2025, 12, 31), cache, output, manifest,
            priority_urls=urls,
        )

    collect()
    prior = [path.read_bytes() for path in (output, manifest, population)]
    urls[:] = [second, third]
    interrupt_at.add(third)
    with pytest.raises(KeyboardInterrupt if status is None else RuntimeError):
        collect()
    assert [path.read_bytes() for path in (output, manifest, population)] == prior

    from docai.snapshot import pin_inputs

    pinned_output, pinned_manifest = pin_inputs(output, manifest)
    interrupt_at.clear()
    collect()
    assert downloads.count(second) == 1
    assert [pinned_output.read_bytes(), pinned_manifest.read_bytes()] == prior[:2]
    assert output.read_bytes() != prior[0]
    assert manifest.read_bytes() != prior[1]
    assert population.read_bytes() != prior[2]
    updated = json.loads(manifest.read_text())
    for file in (output, manifest, population):
        assert third not in file.read_text()
    private_aliases = json.loads((cache / source.PRIVATE_SOURCE_MAP).read_text())
    assert updated['selected_urls'] == [second, private_aliases[third]]


def test_failed_pointer_promotion_preserves_and_can_upgrade_legacy_files(tmp_path, monkeypatch):
    from docai.snapshot import pin_inputs, publish_snapshot

    output = tmp_path / "release" / "letters.jsonl"
    manifest = tmp_path / "release" / "manifest.json"
    population = manifest.with_name("source_population.jsonl")
    output.parent.mkdir()
    legacy = [b"legacy body", b"legacy manifest", b"legacy frame"]
    for path, payload in zip((output, manifest, population), legacy, strict=True):
        path.write_bytes(payload)
    original_replace = Path.replace
    attempted = []

    def stop_on_new_current(path, target):
        if Path(target).name == "current":
            attempted.append(target)
            if len(attempted) == 2:
                raise KeyboardInterrupt
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", stop_on_new_current)
    with pytest.raises(KeyboardInterrupt):
        publish_snapshot(output, manifest, b"new body", b"new manifest", b"new frame")
    assert [path.read_bytes() for path in (output, manifest, population)] == legacy
    previous_output, previous_manifest = pin_inputs(output, manifest)
    publish_snapshot(output, manifest, b"new body", b"new manifest", b"new frame")
    assert [path.read_bytes() for path in (output, manifest, population)] == [
        b"new body", b"new manifest", b"new frame"
    ]
    assert [previous_output.read_bytes(), previous_manifest.read_bytes()] == legacy[:2]


def test_limited_collection_replays_draw_after_detail_page_protects_source(tmp_path, monkeypatch):
    first, protected, last = [source.ORIGIN + source.LETTER_PATH + key for key in ("a", "b", "c")]
    record_urls = {first, protected, last}
    downloads = []

    class Client:
        def __init__(self, cache_dir):
            self.cache_dir = cache_dir
            self.rules = SimpleNamespace(delay=30)

        def path_for(self, url):
            return self.cache_dir / (source.digest(url.encode()) + ".body")

        def get(self, url):
            path = self.path_for(url)
            if not path.exists():
                if url in record_urls:
                    downloads.append(url)
                title = "Demo Evidence, M.D." if url == protected else "Example Company"
                html = ('<p class="content-type-label">WARNING LETTER</p>'
                        f'<h1 class="content-title">{title}</h1><div role="main"><p>'
                        + "FDA investigated quality controls and requested a complete response. " * 4
                        + "</p></div>")
                source._write(path, html.encode())
            return path.read_bytes()

    def inventory(client, _start, _end):
        client.get(source.ARCHIVE_URL)
        client.get(source.ROBOTS_URL)
        return [{"source_url": url, "letter_date": "2025-07-01", "company": "Example Company"}
                for url in record_urls], [], 0, 0

    monkeypatch.setattr(source, "FDAClient", Client)
    monkeypatch.setattr(source, "_inventory", inventory)
    output = tmp_path / "release" / "letters.jsonl"
    manifest = output.with_name("source_manifest.json")
    frame = output.with_name("source_population.jsonl")
    cache = tmp_path / "cache"
    for _ in range(2):
        source.collect(date(2025, 1, 1), date(2025, 12, 31), cache, output, manifest, limit=1)

    public_frame = [json.loads(line) for line in frame.read_text().splitlines()]
    replayed = [row["source_url"] for row in source.select_sample(public_frame, 1)]
    assert downloads == [protected, last]
    assert json.loads(manifest.read_text())["selected_urls"] == replayed == [last]
    assert json.loads(output.read_text())["source_url"] == last
    assert protected not in frame.read_text()
