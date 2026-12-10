import csv
import json
from copy import deepcopy

import pytest

from docai.cli import main
from docai.export import extraction_fingerprint
from docai.extract import extract
from docai.review import apply_review, compile_decisions


def prediction():
    return extract({
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "a" * 64,
        "company": "Example Company",
        "letter_date": "2025-02-04",
        "paragraphs": ["The findings included violations of 21 CFR 111.70."],
    })


def decision(record, **overrides):
    field = overrides.get("field", "cfr")
    return {
        "id": record["id"], "source_sha256": record["source_sha256"], "field": "cfr",
        "decision": "correct", "corrected_value": '["111.70", "111.75"]',
        "reviewer": "reviewer-1", "reviewed_at": "2025-02-05T13:10:00Z",
        "extraction_fingerprint": extraction_fingerprint(record, field),
        **overrides,
    }


def test_import_keeps_source_and_records_effective_values():
    record = prediction()
    original = deepcopy(record)
    rows = [decision(record), decision(record, field="topics", decision="escalate", corrected_value="")]
    corrected, escalated = compile_decisions([record], rows)
    assert record == original
    assert corrected["original_value"] == ["111.70"]
    assert corrected["effective_value"] == ["111.70", "111.75"]
    assert escalated["decision"] == "escalate"
    assert escalated["effective_value"] == record["fields"]["topics"]["value"]


def test_audit_cannot_be_imported_after_evidence_changes():
    record = prediction()
    row = decision(record)
    ledger = compile_decisions([record], [row])
    revised = deepcopy(record)
    revised["fields"]["cfr"]["evidence"].append("Different evidence on the same source.")
    with pytest.raises(ValueError, match="fingerprint"):
        compile_decisions([revised], [row])
    with pytest.raises(ValueError, match="fingerprint"):
        apply_review([revised], ledger)


def test_private_view_has_corrected_accepted_and_unresolved_states():
    record = prediction()
    original = deepcopy(record)
    rows = [
        decision(record),
        decision(record, field="company", decision="accept", corrected_value=""),
        decision(record, field="topics", decision="escalate", corrected_value=""),
    ]
    reviewed, summary = apply_review([record], compile_decisions([record], rows))
    assert record == original
    fields = reviewed[0]["fields"]
    assert fields["cfr"]["value"] == ["111.70", "111.75"]
    assert fields["cfr"]["analyst_review"]["original_value"] == ["111.70"]
    assert not fields["cfr"]["review_required"]
    assert fields["company"]["analyst_review"]["decision"] == "accept"
    assert fields["topics"]["review_required"]
    assert summary == {"accepted": 1, "corrected": 1, "escalated": 1}


@pytest.mark.parametrize(("rows", "reason"), [
    ({"source_sha256": "b" * 64}, "stale"),
    ({"corrected_value": '["invalid"]'}, "correction"),
    ({"reviewed_at": "2025-02-05"}, "time zone"),
    ({"proposed_value": "111.75"}, "changed"),
    ({"extraction_fingerprint": ""}, "fingerprint"),
    ({"field": "company", "corrected_value": " "}, "correction"),
    ({"field": "cfr", "corrected_value": "null"}, "correction"),
    ({"field": "topics", "corrected_value": "null"}, "correction"),
])
def test_import_rejects_invalid_or_stale_rows(rows, reason):
    record = prediction()
    with pytest.raises(ValueError, match=reason):
        compile_decisions([record], [decision(record, **rows)])


def test_import_rejects_duplicate_rows():
    record = prediction()
    row = decision(record)
    with pytest.raises(ValueError, match="Duplicate"):
        compile_decisions([record], [row, row])


def test_cli_import_publishes_audit_without_overwriting_prior_output(tmp_path):
    record = prediction()
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text(json.dumps(record) + "\n")
    decisions = tmp_path / "decisions.csv"
    row = decision(record)
    with decisions.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
    target = tmp_path / "audit.jsonl"
    args = ["import-review", "--predictions", str(predictions), "--decisions", str(decisions),
            "--output", str(target)]
    assert main(args) == 0
    archived = target.read_text()
    assert json.loads(archived)["effective_value"] == ["111.70", "111.75"]
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    assert target.read_text() == archived


@pytest.mark.parametrize("malformed", ["blank", "short", "timestamp", "quoting"])
def test_cli_review_csv_uses_physical_lines_and_guides_repairs(tmp_path, capsys, malformed):
    record = prediction()
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text(json.dumps(record) + "\n")
    decisions = tmp_path / "decisions.csv"
    first = decision(record, review_rationale="Read the evidence.\r\nKeep this in the audit.")
    second = decision(record, field="topics", decision="escalate", corrected_value="", review_rationale="")
    if malformed == "timestamp":
        second["reviewed_at"] = "2/5/25 05:10"
    with decisions.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(first)
        writer.writerow(first.values())
        writer.writerow([""] * len(first))
        if malformed == "quoting":
            handle.write('"unclosed\r\n')
        else:
            values = list(second.values())
            writer.writerow(values[:-1] if malformed == "short" else values)
    output = tmp_path / "audit.jsonl"
    args = ["import-review", "--predictions", str(predictions), "--decisions", str(decisions),
            "--output", str(output)]
    if malformed == "blank":
        assert main(args) == 0
        assert len(output.read_text().splitlines()) == 2
        return

    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 1
    message = capsys.readouterr().err
    assert "decisions.csv: line 5" in message
    assert {"short": "column 'review_rationale'", "timestamp": "column 'reviewed_at'",
            "quoting": "quote"}[malformed] in message
    assert not output.exists()


@pytest.mark.parametrize("duplicate", ["Decision", " decision "])
def test_cli_rejects_conflicting_review_headers(tmp_path, capsys, duplicate):
    record = prediction()
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text(json.dumps(record) + "\n")
    decisions = tmp_path / "conflicting-review.csv"
    first = decision(record, decision="accept", corrected_value="")
    second = decision(record, field="topics", decision="", corrected_value="", reviewer="", reviewed_at="")
    with decisions.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([*first, duplicate, "Reviewer", "Reviewed_At"])
        writer.writerow([*first.values(), "", "", ""])
        writer.writerow([*second.values(), "escalate", "reviewer-2", "2025-02-05T13:15:00Z"])
    output = tmp_path / "audit.jsonl"

    with pytest.raises(SystemExit) as error:
        main(["import-review", "--predictions", str(predictions), "--decisions", str(decisions),
              "--output", str(output)])
    assert error.value.code == 1
    message = capsys.readouterr().err
    assert "conflicting-review.csv: line 1" in message
    assert f"columns 4 ('decision') and 9 ({duplicate!r})" in message
    assert "keep one column" in message
    assert not output.exists()


def test_cli_merges_review_batches_and_prior_audit_idempotently(tmp_path):
    record = prediction()
    predictions = tmp_path / "pinned-letters.jsonl"
    predictions.write_text(json.dumps(record) + "\n")
    existing = decision(record, review_rationale="Preserve original decision and provenance.")
    prior = tmp_path / "prior.jsonl"
    archived = compile_decisions([record], [existing])
    prior.write_text(json.dumps(archived[0]) + "\n")
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    for path, row in ((first, existing), (second, decision(record, field="topics", decision="escalate",
                                                          corrected_value=""))):
        with path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            writer.writeheader()
            writer.writerow(row)
    output = tmp_path / "merged.jsonl"
    assert main(["import-review", "--predictions", str(predictions), "--prior-audit", str(prior),
                 "--decisions", str(first), "--decisions", str(second), "--output", str(output)]) == 0
    records = [json.loads(line) for line in output.read_text().splitlines()]
    assert records[0] == archived[0]
    assert [row["field"] for row in records] == ["cfr", "topics"]
    assert json.loads(prior.read_text()) == archived[0]
    assert output.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(("changes", "message"), [
    ({"corrected_value": '["111.80"]'}, "Conflicting review decisions"),
    ({"extraction_fingerprint": "outdated"}, "stale extraction fingerprint"),
])
def test_cli_rejects_conflicting_or_stale_batches_before_writing(tmp_path, capsys, changes, message):
    record = prediction()
    predictions = tmp_path / "pinned-letters.jsonl"
    predictions.write_text(json.dumps(record) + "\n")
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    for path, row in ((first, decision(record)), (second, decision(record, **changes))):
        with path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            writer.writeheader()
            writer.writerow(row)
    output = tmp_path / "merged.jsonl"
    with pytest.raises(SystemExit) as error:
        main(["import-review", "--predictions", str(predictions), "--decisions", str(first),
              "--decisions", str(second), "--output", str(output)])
    assert error.value.code == 1
    stderr = capsys.readouterr().err
    assert message in stderr and "second.csv" in stderr
    assert not output.exists()


def test_cli_materializes_private_effective_values_and_review_state(tmp_path):
    source_row = {
        "source_url": "https://www.fda.gov/letter",
        "source_sha256": "b" * 64,
        "letter_date": "2025-02-04",
        "company": "Example Company",
        "paragraphs": ["The findings included violations of 21 CFR 111.70."],
    }
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps(source_row) + "\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"start_date":"2025-02-01","end_date":"2025-02-28","documents":1}')
    baseline = extract(source_row)
    report = tmp_path / "audit.jsonl"
    row = decision(baseline, review_rationale="Add the section stated in the supplementary text.",
                   review_reference="Reviewer evidence,\rparagraph 2")
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text(json.dumps(baseline) + "\n")
    decisions = tmp_path / "decisions.csv"
    with decisions.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
    assert main(["import-review", "--predictions", str(predictions), "--decisions", str(decisions),
                 "--output", str(report)]) == 0
    result = json.loads(report.read_text())
    assert result["review_rationale"] == row["review_rationale"]
    assert result["review_reference"] == row["review_reference"]
    output = tmp_path / "reviewed"
    assert main(["build", "--input", str(source), "--manifest", str(manifest),
                 "--review-audit", str(report), "--output", str(output)]) == 0
    serialized = json.loads((output / "letters.jsonl").read_text())
    assert serialized["fields"]["cfr"]["value"] == ["111.70", "111.75"]
    assert serialized["fields"]["cfr"]["evidence"] == baseline["fields"]["cfr"]["evidence"]
    assert serialized["fields"]["cfr"]["analyst_review"]["review_reference"] == row["review_reference"]
    with (output / "letters.csv").open(newline="") as handle:
        exported = next(csv.DictReader(handle))
        assert exported["cfr_review_state"] == "corrected"
        assert exported["cfr_review_rationale"] == row["review_rationale"]
        assert exported["cfr_review_reference"] == row["review_reference"]
    with (output / "review-queue.csv").open(newline="") as handle:
        assert "cfr" not in [row["field"] for row in csv.DictReader(handle)]


def test_cli_round_trips_explicit_null_corrections_in_private_exports(tmp_path):
    source_row = {
        "source_url": "https://www.fda.gov/letter",
        "source_sha256": "b" * 64,
        "letter_date": "2025-02-04",
        "company": "Example Company",
        "office": "Example Office",
        "paragraphs": ["The findings included violations of 21 CFR 111.70."],
    }
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps(source_row) + "\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"start_date":"2025-02-01","end_date":"2025-02-28","documents":1}')
    baseline = extract(source_row)
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text(json.dumps(baseline) + "\n")
    decisions = tmp_path / "decisions.csv"
    fields = ("company", "letter_date", "office", "category")
    rows = [decision(baseline, field=field, corrected_value="null") for field in fields]
    with decisions.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    audit = tmp_path / "audit.jsonl"
    assert main(["import-review", "--predictions", str(predictions), "--decisions", str(decisions),
                 "--output", str(audit)]) == 0
    audit_rows = [json.loads(line) for line in audit.read_text().splitlines()]
    assert {row["field"]: row["effective_value"] for row in audit_rows} == dict.fromkeys(fields)

    output = tmp_path / "reviewed"
    assert main(["build", "--input", str(source), "--manifest", str(manifest),
                 "--review-audit", str(audit), "--output", str(output)]) == 0
    serialized = json.loads((output / "letters.jsonl").read_text())["fields"]
    with (output / "letters.csv").open(newline="") as handle:
        csv_record = next(csv.DictReader(handle))
    for name in fields:
        assert serialized[name]["value"] is None
        assert serialized[name]["analyst_review"]["original_value"] == baseline["fields"][name]["value"]
        assert csv_record[name] == ""
        assert csv_record[f"{name}_review_state"] == "corrected"


def test_replay_preserves_literal_null_text_in_existing_audits():
    record = prediction()
    prior_audit = compile_decisions([record], [decision(record, field="company", corrected_value="Placeholder")])
    prior_audit[0]["effective_value"] = "null"
    reviewed, _ = apply_review([record], prior_audit)
    assert reviewed[0]["fields"]["company"]["value"] == "null"
