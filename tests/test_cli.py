import csv
import hashlib
import json

import pytest

from docai.cli import main


def test_baseline_build_drops_optional_status_from_reused_manifest(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps({
        "source_url": "https://www.fda.gov/example", "source_sha256": "1" * 64,
        "letter_date": "2025-02-01", "company": "Example Company", "paragraphs": [],
    }) + "\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "documents": 1, "analyst_review": {"accepted": 1}, "topic_backend_failures": 2,
    }))
    output = tmp_path / "output"
    assert main(["build", "--input", str(source), "--manifest", str(manifest),
                 "--static", "--output", str(output)]) == 0
    current = json.loads((output / "source-manifest.json").read_text())
    assert "analyst_review" not in current
    assert "topic_backend_failures" not in current


def test_build_emits_portable_bundle_and_safe_csv(tmp_path):
    source = tmp_path / "source.jsonl"
    manifest = tmp_path / "manifest.json"
    output = tmp_path / "bundle"
    source.write_text(json.dumps({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "1" * 64,
        "company": "=Company name",
        "letter_date": "2025-02-01",
        "office": "CDER",
        "subject": "Finished Pharmaceuticals",
        "paragraphs": ["Your finished pharmaceutical products failed CGMP under 21 CFR part 211."],
    }) + "\n")
    manifest.write_text(json.dumps({"start_date": "2025-01-01", "end_date": "2025-02-28", "documents": 1}))
    assert main([
        "build", "--input", str(source), "--manifest", str(manifest),
        "--output", str(output), "--threshold", "0.99",
    ]) == 0
    expected = {
        ".nojekyll", "data.js", "index.html", "letter.schema.json", "letters.csv", "letters.jsonl",
        "review-queue.csv", "source-manifest.json", "trend-report.pdf",
    }
    assert expected <= {path.name for path in output.iterdir()}
    with (output / "letters.csv").open(newline="") as handle:
        assert next(csv.DictReader(handle))["company"] == "'=Company name"
    with (output / "review-queue.csv").open(newline="") as handle:
        assert {row["field"] for row in csv.DictReader(handle)} == {"category", "cfr", "topics"}
    assert (output / "trend-report.pdf").read_bytes().startswith(b"%PDF")


def test_build_rejects_manifest_count_mismatch(tmp_path, capsys):
    source = tmp_path / "source.jsonl"
    manifest = tmp_path / "manifest.json"
    source.write_text("{}\n")
    manifest.write_text('{"documents": 2}')
    with pytest.raises(SystemExit) as terminated:
        main(["build", "--input", str(source), "--manifest", str(manifest)])
    assert terminated.value.code == 1
    assert "snapshot count disagrees" in capsys.readouterr().err


def test_build_rejects_a_changed_snapshot(tmp_path, capsys):
    source = tmp_path / "source.jsonl"
    manifest = tmp_path / "manifest.json"
    source.write_text("{}\n")
    manifest.write_text(json.dumps({"snapshot_sha256": "0" * 64}))
    with pytest.raises(SystemExit) as terminated:
        main(["build", "--input", str(source), "--manifest", str(manifest)])
    assert terminated.value.code == 1
    assert "snapshot digest disagrees" in capsys.readouterr().err


@pytest.mark.parametrize("paragraphs", ["21 CFR 117.35", ["A passage", 3], None])
def test_build_rejects_nontext_paragraph_arrays_with_source_location(tmp_path, capsys, paragraphs):
    source = tmp_path / "custom.jsonl"
    row = {"source_url": "https://www.fda.gov/example", "source_sha256": "1" * 64}
    source.write_text(json.dumps(row) + "\n\n" + json.dumps(row | {"paragraphs": paragraphs}) + "\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")
    output = tmp_path / "output"
    with pytest.raises(SystemExit) as terminated:
        main(["build", "--input", str(source), "--manifest", str(manifest), "--output", str(output)])
    assert terminated.value.code == 1
    assert "custom.jsonl:3: paragraphs must be an array of strings" in capsys.readouterr().err
    assert not output.exists()


def test_build_includes_only_the_digest_verified_population_frame(tmp_path, capsys):
    source = tmp_path / "source.jsonl"
    row = {"source_url": "https://www.fda.gov/example", "source_sha256": "1" * 64}
    source.write_text(json.dumps(row) + "\n")
    frame = tmp_path / "archive-frame.jsonl"
    frame.write_text(json.dumps({"source_url": row["source_url"], "letter_date": "2025-02-01"}) + "\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"population_file": frame.name,
                                    "population_sha256": hashlib.sha256(frame.read_bytes()).hexdigest()}))
    output = tmp_path / "output"
    command = ["build", "--input", str(source), "--manifest", str(manifest), "--static", "--output", str(output)]
    assert main(command) == 0
    published = json.loads((output / "source-manifest.json").read_text())
    assert (output / published["population_file"]).read_bytes() == frame.read_bytes()
    frame.write_text("replaced\n")
    with pytest.raises(SystemExit) as terminated:
        main(command)
    assert terminated.value.code == 1
    assert "Population frame digest disagrees" in capsys.readouterr().err
    assert (output / published["population_file"]).read_bytes() != frame.read_bytes()


@pytest.mark.parametrize(
    ("dates", "issue", "error"),
    [
        ({"start_date": "2025-01-01", "end_date": "2025-01-31"}, "2025-02-01", "outside"),
        ({"start_date": "2025-03-01"}, "2025-02-01", "outside"),
        ({"end_date": "20250201"}, "2025-02-01", "YYYY-MM-DD"),
        ({"start_date": "2025-02-30"}, "2025-02-01", "YYYY-MM-DD"),
        ({"start_date": None}, "2025-02-01", "YYYY-MM-DD"),
        ({"start_date": "2025-02-28", "end_date": "2025-02-01"}, "2025-02-01", "start_date"),
    ],
)
def test_build_rejects_invalid_manifest_windows(tmp_path, capsys, dates, issue, error):
    source = tmp_path / "source.jsonl"
    manifest = tmp_path / "manifest.json"
    output = tmp_path / "bundle"
    source.write_text(json.dumps({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "1" * 64,
        "letter_date": issue,
    }) + "\n")
    manifest.write_text(json.dumps(dates))
    with pytest.raises(SystemExit) as terminated:
        main([
            "build", "--input", str(source), "--manifest", str(manifest), "--output", str(output),
        ])
    assert terminated.value.code == 1
    assert error in capsys.readouterr().err
    assert not output.exists()
