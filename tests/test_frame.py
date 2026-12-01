import hashlib
import json
from pathlib import Path

import pytest

from docai.cli import main


FIRST = "https://www.fda.gov/example-a"
SECOND = "https://www.fda.gov/example-b"
THIRD = "https://www.fda.gov/example-c"
ISSUED = "2025-01-02"


def _jsonl(rows):
    return "".join(json.dumps(row) + "\n" for row in rows).encode()


@pytest.fixture
def source_build(tmp_path):
    frame = [{"source_url": identifier, "letter_date": ISSUED}
             for identifier in (FIRST, SECOND, THIRD)]
    corpus = [{**frame[0], "source_sha256": "1" * 64, "paragraphs": []}]
    manifest = {
        "population_file": "other-population.jsonl",
        "population_size": 3,
        "start_date": "2025-01-01",
        "end_date": "2025-01-31",
        "selected_urls": [FIRST, SECOND],
        "attempted": 2,
        "documents": 1,
        "failed": [{"source_url": SECOND, "reason": "unavailable"}],
        "acquisition_order": "historical-membership-v2",
        "sample_seed": None,
    }
    output = tmp_path / "public"

    def build(*, raw_frame=None):
        payload = _jsonl(frame) if raw_frame is None else raw_frame
        corpus_bytes = _jsonl(corpus)
        (tmp_path / "other-population.jsonl").write_bytes(payload)
        (tmp_path / "letters.jsonl").write_bytes(corpus_bytes)
        manifest["population_sha256"] = hashlib.sha256(payload).hexdigest()
        manifest["snapshot_sha256"] = hashlib.sha256(corpus_bytes).hexdigest()
        (tmp_path / "manifest.json").write_text(json.dumps(manifest))
        return main([
            "build", "--input", str(tmp_path / "letters.jsonl"), "--manifest", str(tmp_path / "manifest.json"),
            "--static", "--output", str(output),
        ])

    return build, manifest, frame, corpus, output


@pytest.mark.parametrize(
    ("change", "error"), [
        (lambda rows: rows.append(rows[-1].copy()), "unique"),
        (lambda rows: rows.reverse(), "public identifier order"),
        (lambda rows: rows[1].update(letter_date="20250102"), "YYYY-MM-DD"),
        (lambda rows: rows[1].update(letter_date="2025-02-01"), "outside"),
        (lambda rows: rows[1].update(source_url="https://example.com/"), "public source identifier"),
        (lambda rows: rows[1].update(private_rank=10), "source_url and letter_date"),
    ],
)
def test_build_rejects_consistently_hashed_invalid_frame_rows(source_build, capsys, change, error):
    build, _, frame, _, output = source_build
    change(frame)
    with pytest.raises(SystemExit) as stopped:
        build()
    assert stopped.value.code == 1
    assert error in capsys.readouterr().err
    assert not output.exists()


def test_build_rejects_duplicate_json_keys_in_a_frame_row(source_build, capsys):
    build, _, frame, _, output = source_build
    first = json.dumps(frame[0]).removesuffix("}") + ', "letter_date": "2025-01-02"}\n'
    with pytest.raises(SystemExit) as stopped:
        build(raw_frame=first.encode() + _jsonl(frame[1:]))
    assert stopped.value.code == 1
    assert "duplicate" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize(
    ("change", "error"), [
        (lambda manifest: manifest.pop("population_size"), "population_size"),
        (lambda manifest: manifest.pop("population_file"), "population_file"),
        (lambda manifest: manifest.pop("end_date"), "end_date"),
        (lambda manifest: manifest.update(population_size=2), "count"),
        (lambda manifest: manifest.update(documents=True), "documents"),
        (lambda manifest: manifest.update(attempted=3), "attempted"),
        (lambda manifest: manifest.update(selected_urls=[FIRST, FIRST]), "unique"),
        (lambda manifest: manifest.update(selected_urls=[FIRST, "https://www.fda.gov/unknown"]), "frame"),
        (lambda manifest: manifest.update(reference_rank_seed=1), "private reference ranks"),
        (lambda manifest: manifest["failed"].append(manifest["failed"][0].copy()), "unique"),
        (lambda manifest: manifest["failed"][0].update(source_url=FIRST), "reconcile"),
        (lambda manifest: manifest["failed"][0].update(source_url=THIRD), "reconcile"),
        (lambda manifest: manifest["failed"][0].pop("reason"), "reason"),
    ],
)
def test_build_rejects_inconsistent_acquisition_manifest(source_build, capsys, change, error):
    build, manifest, _, _, output = source_build
    change(manifest)
    with pytest.raises(SystemExit) as stopped:
        build()
    assert stopped.value.code == 1
    assert error in capsys.readouterr().err
    assert not output.exists()


def test_build_rejects_corpus_that_disagrees_with_archive_issue_date(source_build, capsys):
    build, _, _, corpus, output = source_build
    corpus[0]["letter_date"] = "2025-01-03"
    with pytest.raises(SystemExit) as stopped:
        build()
    assert stopped.value.code == 1
    assert "issue date" in capsys.readouterr().err
    assert not output.exists()


def test_build_rejects_duplicate_rows_in_acquired_corpus(source_build, capsys):
    build, manifest, _, corpus, output = source_build
    corpus.append(corpus[0].copy())
    manifest["documents"] = 2
    with pytest.raises(SystemExit) as stopped:
        build()
    assert stopped.value.code == 1
    assert "unique" in capsys.readouterr().err
    assert not output.exists()


def test_build_exports_the_same_frame_bytes_it_validated(source_build, monkeypatch):
    build, _, frame, _, output = source_build
    original_read = Path.read_bytes

    def change_source_after_read(path):
        payload = original_read(path)
        if path.name == "other-population.jsonl":
            path.write_bytes(b"replacement\n")
        return payload

    monkeypatch.setattr(Path, "read_bytes", change_source_after_read)
    assert build() == 0
    assert (output / "source_population.jsonl").read_bytes() == _jsonl(frame)


def test_build_keeps_historical_membership_and_replays_the_public_draw(source_build, capsys):
    build, manifest, frame, corpus, output = source_build
    assert build() == 0
    published = output / "source_population.jsonl"
    assert published.read_bytes() == _jsonl(frame)
    assert json.loads((output / "source-manifest.json").read_text())["selected_urls"] == [FIRST, SECOND]

    # With three frame rows, a one-target draw with seed 17439 selects the middle row.
    manifest.update(acquisition_order="public-id-order-v1", sample_seed=17439,
                    selected_urls=[FIRST], attempted=1, failed=[])
    with pytest.raises(SystemExit) as stopped:
        build()
    assert stopped.value.code == 1
    assert "draw cannot be reproduced" in capsys.readouterr().err
    assert json.loads((output / "source-manifest.json").read_text())["selected_urls"] == [FIRST, SECOND]

    corpus[0]["source_url"] = SECOND
    manifest["selected_urls"] = [SECOND]
    assert build() == 0
    assert json.loads((output / "source-manifest.json").read_text())["selected_urls"] == [SECOND]


def test_build_requires_all_frame_members_for_an_unlimited_public_draw(source_build, capsys):
    build, manifest, _, _, output = source_build
    manifest["acquisition_order"] = "public-id-order-v1"
    with pytest.raises(SystemExit) as stopped:
        build()
    assert stopped.value.code == 1
    assert "draw cannot be reproduced" in capsys.readouterr().err
    assert not output.exists()

    manifest.update(selected_urls=[FIRST, SECOND, THIRD], attempted=3)
    manifest["failed"].append({"source_url": THIRD, "reason": "unavailable"})
    assert build() == 0
