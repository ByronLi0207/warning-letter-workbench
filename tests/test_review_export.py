import csv
import json
import os
import subprocess
import sys

import pytest

from docai.cli import main
from docai.export import extraction_fingerprint
from docai.extract import extract
from docai.review import compile_decisions


@pytest.fixture
def review_files(tmp_path):
    baseline = extract({
        "source_url": "https://www.fda.gov/example-review",
        "source_sha256": "a" * 64,
        "company": "Example Laboratory",
        "letter_date": "2025-02-04",
        "office": "Example Office",
        "paragraphs": ["The findings cited 21 CFR 211.194."],
    })
    predictions = tmp_path / "letters.jsonl"
    predictions.write_text(json.dumps(baseline) + "\n", encoding="utf-8")
    audit = tmp_path / "audit.jsonl"
    report = tmp_path / "report.csv"
    args = ["export-review", "--predictions", str(predictions), "--audit", str(audit),
            "--output", str(report)]
    return baseline, predictions, audit, report, args


def completed_review(baseline, field, decision, **values):
    return {
        "id": baseline["id"], "source_sha256": baseline["source_sha256"],
        "extraction_fingerprint": extraction_fingerprint(baseline, field),
        "field": field, "decision": decision, "reviewer": "LAB-QS-01",
        "reviewed_at": "2025-02-05T13:10:00Z", **values,
    }


def test_export_review_writes_one_private_csv_row_per_decision(review_files, capsys):
    baseline, _, audit, report, args = review_files
    rows = compile_decisions([baseline], [
        completed_review(baseline, "cfr", "accept", review_reference="Findings, paragraph 1"),
        completed_review(baseline, "topics", "escalate", reviewer="LAB-QS-02",
                         review_rationale="Check training scope."),
    ])
    audit.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    assert main(args) == 0
    assert "Wrote 2 review rows" in capsys.readouterr().out
    with report.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert "source_sha256" not in reader.fieldnames
        assert "extraction_fingerprint" not in reader.fieldnames
        accepted, escalated = list(reader)
    assert accepted == {
        "id": baseline["id"], "company": "Example Laboratory", "letter_date": "2025-02-04",
        "field": "cfr", "decision": "accept", "original_value": "211.194",
        "effective_value": "211.194", "reviewer": "LAB-QS-01", "reviewed_at": "2025-02-05T13:10:00+00:00",
        "review_rationale": "", "review_reference": "Findings, paragraph 1",
        "source_url": "https://www.fda.gov/example-review",
    }
    assert (escalated["id"], escalated["field"], escalated["reviewer"], escalated["decision"],
            escalated["review_rationale"]) == (
                baseline["id"], "topics", "LAB-QS-02", "escalate", "Check training scope.",
            )
    assert report.stat().st_mode & 0o777 == 0o600

    original = report.read_bytes()
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    assert "Review report already exists" in capsys.readouterr().err
    assert report.read_bytes() == original


def test_export_review_one_crlf_review_escapes_formulas_and_keeps_protected_link_blank(review_files):
    baseline, predictions, audit, report, args = review_files
    baseline["source_url"] = "urn:docai:source:" + "b" * 32
    predictions.write_bytes((json.dumps(baseline) + "\r\n").encode())
    row, = compile_decisions([baseline], [
        completed_review(baseline, "office", "correct", corrected_value="null",
                         review_rationale="R\u00e9sum\u00e9, line 1\r\nline 2",
                         review_reference="=1+1"),
    ])
    audit.write_bytes((json.dumps(row, ensure_ascii=False) + "\r\n").encode())

    assert main(args) == 0
    with report.open(newline="", encoding="utf-8") as handle:
        result, = csv.DictReader(handle)
    assert result["effective_value"] == result["source_url"] == ""
    assert result["review_reference"] == "'=1+1"
    assert result["review_rationale"] == "R\u00e9sum\u00e9, line 1\r\nline 2"


def test_export_review_rejects_a_stale_fingerprint(review_files, capsys):
    baseline, predictions, audit, report, args = review_files
    row, = compile_decisions([baseline], [completed_review(baseline, "cfr", "accept")])
    audit.write_text(json.dumps(row) + "\n", encoding="utf-8")
    baseline["fields"]["cfr"]["evidence"].append("Changed evidence.")
    predictions.write_text(json.dumps(baseline) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    assert "stale extraction fingerprint" in capsys.readouterr().err
    assert not report.exists()


@pytest.mark.parametrize(("column", "value"), [("reviewer", 1.5), ("reviewed_at", 45998.5)])
def test_export_review_rejects_numeric_audit_fields(review_files, capsys, column, value):
    baseline, _, audit, report, args = review_files
    row, = compile_decisions([baseline], [completed_review(baseline, "cfr", "accept")])
    row[column] = value
    audit.write_text(json.dumps(row) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    assert f"audit.jsonl: row 1: {column!r} must be a string" in capsys.readouterr().err
    assert not report.exists()


@pytest.mark.parametrize(("parent", "column", "remove"), [
    ("record", "source_url", True),
    ("record", "source_url", False),
    ("fields", "company", False),
    ("fields", "letter_date", True),
])
def test_export_review_checks_prediction_metadata(review_files, capsys, parent, column, remove):
    baseline, predictions, audit, report, args = review_files
    row, = compile_decisions([baseline], [completed_review(baseline, "cfr", "accept")])
    audit.write_text(json.dumps(row) + "\n", encoding="utf-8")
    container = baseline if parent == "record" else baseline["fields"]
    if remove:
        del container[column]
    else:
        container[column] = None
    predictions.write_text(json.dumps(baseline) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    stderr = capsys.readouterr().err
    assert "letters.jsonl" in stderr and column in stderr
    assert not report.exists()


def test_export_review_rejects_audit_bom(review_files, capsys):
    baseline, _, audit, report, args = review_files
    row, = compile_decisions([baseline], [completed_review(baseline, "cfr", "accept")])
    audit.write_text("\ufeff" + json.dumps(row) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    assert capsys.readouterr().err == (
        "docai: audit.jsonl: line 1, column 1: Save the JSONL as UTF-8 without a byte order mark.\n"
    )
    assert not report.exists()


def test_export_review_rejects_published_docs_output(review_files, capsys, monkeypatch):
    baseline, _, audit, report, args = review_files
    row, = compile_decisions([baseline], [completed_review(baseline, "cfr", "accept")])
    audit.write_text(json.dumps(row) + "\n", encoding="utf-8")
    monkeypatch.chdir(report.parent)
    report = report.parent / "docs" / report.name
    args[-1] = str(report)

    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    assert "private output directory outside docs" in capsys.readouterr().err
    assert not report.exists()


def test_export_review_unicode_output_path_under_ascii_console(review_files):
    baseline, _, audit, report, args = review_files
    row, = compile_decisions([baseline], [completed_review(baseline, "cfr", "accept")])
    audit.write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = report.with_name("r\u00e9sum\u00e9.csv")
    args[-1] = str(report)

    result = subprocess.run(
        [sys.executable, "-m", "docai.cli", *args], capture_output=True, text=True, encoding="ascii",
        env={**os.environ, "PYTHONIOENCODING": "ascii"}, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert r"r\xe9sum\xe9.csv" in result.stdout
    assert report.exists()
