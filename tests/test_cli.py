import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from docai.cli import main


def test_supplier_search_handles_names_outside_console_encoding(tmp_path):
    entity = "Caf\u00e9 \u0394 Botanicals"
    letters = tmp_path / "letters.csv"
    letters.write_text(
        f"company,letter_date,category,cfr\n{entity} LLC,2025-07-02,Food,111.70\n",
        encoding="utf-8",
    )
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_text(f"Supplier Name\n{entity}\n", encoding="utf-8")
    command = [sys.executable, "-m", "docai.cli", "search",
               "--input", str(letters), "--companies", str(suppliers)]
    options = {
        "capture_output": True,
        "encoding": "cp1252",
        "env": {**os.environ, "PYTHONIOENCODING": "cp1252:strict"},
    }
    result = subprocess.run(command, **options)
    assert result.returncode == 0, result.stderr
    assert "Caf\u00e9 \\u0394 Botanicals" in result.stdout
    assert "Matched 1 of 1 suppliers against 1 letters." in result.stdout
    assert result.stderr == ""

    output = tmp_path / "screened-\u0394.csv"
    result = subprocess.run([*command, "--output", str(output)], **options)
    assert result.returncode == 0, result.stderr
    assert "screened-\\u0394.csv" in result.stdout
    assert result.stderr == ""
    with output.open(encoding="utf-8", newline="") as handle:
        assert list(csv.DictReader(handle)) == [{"Supplier Name": entity, "match": "match"}]


def test_help_describes_search_and_lists_collector_default_paths(capsys):
    with pytest.raises(SystemExit) as terminated:
        main(["--help"])
    assert terminated.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "Search FDA warning letters and export the matches." in help_text

    with pytest.raises(SystemExit) as terminated:
        main(["collect", "--help"])
    assert terminated.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    for path in (".cache/fda", "build/source/fda_letters.jsonl", "build/source/source_manifest.json"):
        assert f"default: {Path(path)}" in help_text


@pytest.mark.parametrize("existing", [None, "source_manifest.json"])
def test_build_names_missing_collector_inputs_and_how_to_supply_them(tmp_path, monkeypatch, capsys, existing):
    monkeypatch.chdir(tmp_path)
    collected = tmp_path / "build" / "source"
    if existing is not None:
        collected.mkdir(parents=True)
        (collected / existing).write_text("{}")

    with pytest.raises(SystemExit) as terminated:
        main([
            "build", "--input", "build/source/fda_letters.jsonl",
            "--manifest", "build/source/source_manifest.json", "--output", "build/refresh",
        ])

    error = capsys.readouterr().err
    assert terminated.value.code == 1
    assert str(Path("build/source/fda_letters.jsonl")) in error
    assert (str(Path("build/source/source_manifest.json")) in error) == (existing is None)
    assert "docai collect" in error
    assert "--input" in error and "--manifest" in error
    assert not (tmp_path / "build" / "refresh").exists()


def test_build_keeps_custom_missing_path_diagnostic(tmp_path, capsys):
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")
    with pytest.raises(SystemExit) as terminated:
        main(["build", "--input", str(tmp_path / "missing.jsonl"), "--manifest", str(manifest)])
    error = capsys.readouterr().err
    assert terminated.value.code == 1
    assert "missing.jsonl" in error
    assert "docai collect" not in error


def test_baseline_build_drops_optional_status_from_reused_manifest(tmp_path):
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps({
        "source_url": "https://www.fda.gov/example", "source_sha256": "1" * 64,
        "letter_date": "2025-02-01", "company": "Example Company", "paragraphs": [],
    }) + "\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "documents": 1, "analyst_review": {"accepted": 1}, "topic_backend_failures": 2,
        "backend": "retired",
    }))
    output = tmp_path / "output"
    assert main(["build", "--input", str(source), "--manifest", str(manifest),
                 "--static", "--output", str(output)]) == 0
    current = json.loads((output / "source-manifest.json").read_text())
    assert "analyst_review" not in current
    assert "topic_backend_failures" not in current
    assert "backend" not in current


def test_demo_points_to_the_page_without_scoring(tmp_path, monkeypatch, capsys):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    assert main([
        "demo", "--input", str(root / "data/fda_letters.jsonl"),
        "--manifest", str(root / "data/source_manifest.json"),
    ]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Extracted 119 letters, routed 147 fields to review.",
        f"Open {Path('build/index.html')} in your browser.",
    ]
    assert (tmp_path / "build/index.html").is_file()
    assert not (tmp_path / "build/metrics.json").exists()


def test_build_emits_portable_bundle_and_safe_csv(tmp_path, capsys):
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
        "--output", str(output), "--threshold", "0.99", "--details",
    ]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[1] == f"Open {output / 'index.html'} in your browser."
    assert lines[2].startswith("Pinned bundle directory: ")
    assert (Path(lines[2].removeprefix("Pinned bundle directory: ")) / "index.html").is_file()
    expected = {
        ".nojekyll", "data.js", "index.html", "letter.schema.json", "letters.csv", "letters.jsonl",
        "review-queue.csv", "source-manifest.json", "sample-overview.pdf",
    }
    assert expected <= {path.name for path in output.iterdir()}
    with (output / "letters.csv").open(newline="") as handle:
        assert next(csv.DictReader(handle))["company"] == "'=Company name"
    with (output / "review-queue.csv").open(newline="") as handle:
        assert {row["field"] for row in csv.DictReader(handle)} == {"category", "cfr", "topics"}
    assert (output / "sample-overview.pdf").read_bytes().startswith(b"%PDF")


def test_build_keeps_explicit_title_21_subsections_searchable(tmp_path, capsys):
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps({
        "source_url": "https://www.fda.gov/example", "source_sha256": "1" * 64,
        "letter_date": "2023-08-30", "company": "Example Formula Company",
        "paragraphs": [
            "These controls are required under 21 C.F.R. § 106.55(a).",
            "The report also cites 40 C.F.R. § 106.55(b).",
        ],
    }) + "\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"documents": 1}')
    bundle = tmp_path / "bundle"
    assert main(["build", "--input", str(source), "--manifest", str(manifest),
                 "--output", str(bundle)]) == 0
    capsys.readouterr()

    for citation, matches in [("106.55(a)", 1), ("106.55(b)", 0), ("106.55", 1)]:
        assert main(["search", "--input", str(bundle), "--cfr", citation]) == 0
        result = capsys.readouterr()
        assert f"Matched {matches} of 1 letters." in result.out
        assert result.err == ""
    with (bundle / "letters.csv").open(newline="") as handle:
        assert next(csv.DictReader(handle))["cfr"] == "106.55 | 106.55(a)"
    record = json.loads((bundle / "letters.jsonl").read_text())
    assert record["fields"]["cfr"]["value"] == ["106.55"]


@pytest.mark.parametrize(("metadata", "message"), [
    pytest.param({"documents": 2}, "snapshot count disagrees", id="count"),
    pytest.param({"snapshot_sha256": "0" * 64}, "snapshot digest disagrees", id="digest"),
])
def test_build_rejects_snapshot_manifest_mismatch(tmp_path, capsys, metadata, message):
    source = tmp_path / "source.jsonl"
    manifest = tmp_path / "manifest.json"
    source.write_text("{}\n")
    manifest.write_text(json.dumps(metadata))
    with pytest.raises(SystemExit) as terminated:
        main(["build", "--input", str(source), "--manifest", str(manifest)])
    assert terminated.value.code == 1
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(("contents", "location", "repair"), [
    (b"\xef\xbb\xbf{}\r\n", "line 1, column 1", "without a byte order mark"),
    (b'\r\n{"source_url":}\r\n', "line 2, column 15", "one JSON object per line"),
])
def test_build_explains_bad_jsonl_at_the_source_location(tmp_path, capsys, contents, location, repair):
    source = tmp_path / "source.jsonl"
    source.write_bytes(contents)
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")
    output = tmp_path / "output"
    with pytest.raises(SystemExit) as terminated:
        main(["build", "--input", str(source), "--manifest", str(manifest), "--output", str(output)])
    assert terminated.value.code == 1
    message = capsys.readouterr().err
    assert f"source.jsonl: {location}" in message
    assert repair in message
    assert not output.exists()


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
