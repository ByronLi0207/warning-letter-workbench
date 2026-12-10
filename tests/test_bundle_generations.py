from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from docai import bundle


def staging(parent, value, *, metrics=True, overview="sample-overview.pdf"):
    stage = parent / value
    stage.mkdir()
    for name in ("index.html", "source-manifest.json", "letters.jsonl", overview):
        (stage / name).write_text(value)
    if metrics:
        (stage / "metrics.json").write_text(value)
    return stage


def test_managed_generation_preserves_legacy_outputs_on_interrupt(tmp_path, monkeypatch):
    output = staging(tmp_path, "previous", overview="trend-report.pdf")
    working = output / "source"
    working.mkdir()
    (working / "cache.json").write_text("unrelated")
    pending = staging(tmp_path, "new", metrics=False)
    replace_link = bundle._replace_link
    switches = []

    def abort_replacement(path, target):
        if path.name == "current":
            switches.append(target)
            if len(switches) == 2:
                raise KeyboardInterrupt
        replace_link(path, target)

    monkeypatch.setattr(bundle, "_replace_link", abort_replacement)
    with pytest.raises(KeyboardInterrupt):
        bundle.publish_bundle(pending, output)
    previous = bundle.pin_bundle(output)
    assert previous != output
    assert (output / "metrics.json").read_text() == "previous"
    assert (output / "source-manifest.json").read_text() == "previous"
    assert (output / "trend-report.pdf").read_text() == "previous"
    assert previous.name in (output / "index.html").read_text()
    assert (working / "cache.json").read_text() == "unrelated"

    active = bundle.publish_bundle(pending, output)
    assert bundle.pin_bundle(output) == active
    assert (output / "source-manifest.json").read_text() == "new"
    assert (output / "letters.jsonl").read_text() == "new"
    assert (output / "sample-overview.pdf").read_text() == "new"
    assert not (output / "trend-report.pdf").is_symlink()
    assert (previous / "trend-report.pdf").read_text() == "previous"
    assert active.name in (output / "index.html").read_text()
    assert not (output / "metrics.json").is_symlink()
    assert (previous / "metrics.json").read_text() == "previous"
    assert (working / "cache.json").read_text() == "unrelated"


def test_concurrent_managed_publications_expose_whole_versions(tmp_path):
    output = tmp_path / "output"
    stages = [staging(tmp_path, version) for version in ("first", "second")]
    ready = Barrier(2)

    def publish(stage):
        ready.wait(timeout=8)
        return bundle.publish_bundle(stage, output)

    with ThreadPoolExecutor(max_workers=2) as pool:
        published = list(pool.map(publish, stages))
    for version in published + [bundle.pin_bundle(output)]:
        manifest = (version / "source-manifest.json").read_bytes()
        assert (version / "letters.jsonl").read_bytes() == manifest
        assert (version / "metrics.json").read_bytes() == manifest
        assert (version / "sample-overview.pdf").read_bytes() == manifest
    assert len(set(published)) == 2


def test_launcher_update_creates_new_version_without_modifying_old_generation(tmp_path, monkeypatch):
    output = tmp_path / "output"
    pending = staging(tmp_path, "unchanged")
    previous = bundle.publish_bundle(pending, output)
    previous_launcher = (output / "index.html").read_text()
    old_markup = bundle._launcher_markup
    monkeypatch.setattr(bundle, "_launcher_markup", lambda link: old_markup(link) + "<!-- updated -->")

    active = bundle.publish_bundle(pending, output)

    assert active != previous
    assert (previous / ".docai-open.html").read_text() == previous_launcher
    assert (output / "index.html").read_text().endswith("<!-- updated -->")
    assert (active / "letters.jsonl").read_bytes() == (previous / "letters.jsonl").read_bytes()


def test_static_exchange_keeps_prior_tree_on_interrupt(tmp_path, monkeypatch):
    output = staging(tmp_path, "previous", overview="trend-report.pdf")
    pending = staging(tmp_path, "new", metrics=False)
    exchange = bundle._exchange_directories

    def interrupt(*_paths):
        raise KeyboardInterrupt

    monkeypatch.setattr(bundle, "_exchange_directories", interrupt)
    with pytest.raises(KeyboardInterrupt):
        bundle.publish_bundle(pending, output, static=True)
    assert (output / "letters.jsonl").read_text() == "previous"
    assert (output / "metrics.json").read_text() == "previous"
    monkeypatch.setattr(bundle, "_exchange_directories", exchange)
    assert bundle.publish_bundle(pending, output, static=True) == output
    assert (output / "letters.jsonl").read_text() == "new"
    assert (output / "index.html").read_text() == "new"
    assert not (output / "metrics.json").exists()
    assert not (output / "trend-report.pdf").exists()
    assert (output / "sample-overview.pdf").read_text() == "new"
    assert all(not artifact.is_symlink() for artifact in output.iterdir())


def test_static_exchange_refuses_to_replace_unrelated_files(tmp_path):
    output = staging(tmp_path, "previous")
    pending = staging(tmp_path, "new")
    (output / "operator-notes.txt").write_text("keep")
    with pytest.raises(ValueError, match="unrelated"):
        bundle.publish_bundle(pending, output, static=True)
    assert (output / "letters.jsonl").read_text() == "previous"
    assert (output / "operator-notes.txt").read_text() == "keep"


def test_managed_publish_can_recover_an_incomplete_legacy_build(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    (output / "metrics.json").write_text("previous")
    pending = staging(tmp_path, "new", metrics=False)

    bundle.publish_bundle(pending, output)

    assert (output / "letters.jsonl").read_text() == "new"
    assert not (output / "metrics.json").exists()


def test_managed_and_static_writers_share_the_destination_lock(tmp_path):
    output = tmp_path / "output"
    managed, static = [staging(tmp_path, item) for item in ("managed", "static")]
    ready = Barrier(2)

    def publish(stage, plain):
        ready.wait(timeout=8)
        try:
            return bundle.publish_bundle(stage, output, static=plain)
        except ValueError as error:
            assert plain and "managed bundle" in str(error)
            return output

    with ThreadPoolExecutor(max_workers=2) as pool:
        managed_job = pool.submit(publish, managed, False)
        static_job = pool.submit(publish, static, True)
        active = managed_job.result(timeout=8)
        static_job.result(timeout=8)
    assert bundle.pin_bundle(output) == active
    assert (output / "source-manifest.json").read_text() == "managed"
    assert (output / "letters.jsonl").read_text() == "managed"
