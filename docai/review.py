"""Validate analyst decisions and write an overlay separate from extraction."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from collections.abc import Sequence
from contextlib import closing
from copy import deepcopy
from datetime import datetime
from itertools import chain
from pathlib import Path

from jsonschema import Draft202012Validator

from .export import REVIEW_NOTE_LIMITS, _cell, _csv_lines, extraction_fingerprint, letter_schema, read_jsonl

_REQUIRED_COLUMNS = {"id", "source_sha256", "field", "decision", "corrected_value",
                     "reviewer", "reviewed_at", "extraction_fingerprint"}
_DECISIONS = {"accept", "correct", "escalate"}
_REPORT_COLUMNS = (
    "id", "company", "letter_date", "field", "decision", "original_value", "effective_value",
    "reviewer", "reviewed_at", *REVIEW_NOTE_LIMITS, "source_url",
)


def compile_decisions(records: list[dict], rows, *, _typed_corrections: bool = False) -> list[dict]:
    """Return validated decisions and effective values without changing predictions."""
    return _compile_decisions(records, enumerate(rows, 2), typed_corrections=_typed_corrections)


def _compile_decisions(records: list[dict], numbered_rows, *, typed_corrections: bool = False) -> list[dict]:
    by_id = {record["id"]: record for record in records}
    if len(by_id) != len(records):
        raise ValueError("Duplicate record ID in predictions.")
    fields = letter_schema()["properties"]["fields"]["properties"]
    validators = {
        name: Draft202012Validator(spec["properties"]["value"],
                                   format_checker=Draft202012Validator.FORMAT_CHECKER)
        for name, spec in fields.items()
    }
    seen = set()
    audit = []
    for line, row in numbered_rows:
        where = f"line {line}, column"
        record_id, digest, name = (row.get(key, "").strip()
                                   for key in ("id", "source_sha256", "field"))
        key = (record_id, name)
        if key in seen:
            raise ValueError(f"{where} 'field': Duplicate review input. Keep one decision per record and field.")
        seen.add(key)
        if record_id not in by_id:
            raise ValueError(f"{where} 'id': Unknown record. Use the queue from the matching build.")
        if digest != by_id[record_id]["source_sha256"]:
            raise ValueError(f"{where} 'source_sha256': The source digest is stale. Use the queue from the matching build.")
        if name not in validators:
            raise ValueError(f"{where} 'field': Unknown review field. Restore the field from the exported queue.")
        record = by_id[record_id]
        original = record["fields"][name]["value"]
        fingerprint = extraction_fingerprint(record, name)
        if row.get("extraction_fingerprint") != fingerprint:
            raise ValueError(f"{where} 'extraction_fingerprint': Missing or stale extraction fingerprint. "
                             "Reopen the evidence in the matching queue and record a fresh decision.")
        if "proposed_value" in row and row["proposed_value"] != str(_cell(original)):
            raise ValueError(f"{where} 'proposed_value': The extracted value changed. Restore the exported value.")

        decision, reviewer, timestamp = (
            row.get(column, "").strip()
            for column in ("decision", "reviewer", "reviewed_at")
        )
        correction = row.get("corrected_value", "")
        if not typed_corrections or isinstance(correction, str):
            correction = correction.strip()
        notes = {}
        for column, limit in REVIEW_NOTE_LIMITS.items():
            value = row.get(column, "")
            if not isinstance(value, str) or len(value.strip()) > limit or "\0" in value:
                raise ValueError(f"{where} {column!r}: Use at most {limit} characters and remove any NUL bytes.")
            if value := value.strip():
                notes[column] = value
        if not any((decision, correction, reviewer, timestamp, notes)):
            continue
        if decision not in _DECISIONS:
            raise ValueError(f"{where} 'decision': Enter accept, correct, or escalate.")
        if not reviewer:
            raise ValueError(f"{where} 'reviewer': Enter a reviewer ID.")
        try:
            reviewed_at = datetime.fromisoformat(timestamp)
        except ValueError as error:
            raise ValueError(f"{where} 'reviewed_at': Enter an ISO timestamp such as 2026-10-30T15:30:00Z.") from error
        if reviewed_at.utcoffset() is None:
            raise ValueError(f"{where} 'reviewed_at': Add a time zone, such as Z for UTC.")

        effective = original
        if decision == "correct":
            effective = correction
            if not typed_corrections:
                if correction == "null":
                    effective = None
                elif name in {"cfr", "topics"}:
                    try:
                        effective = json.loads(correction)
                    except json.JSONDecodeError as error:
                        raise ValueError(f"{where} 'corrected_value': Invalid correction. Use a JSON array.") from error
            if not validators[name].is_valid(effective):
                raise ValueError(f"{where} 'corrected_value': Invalid correction for {name}. See the runbook for allowed values.")
        elif correction:
            raise ValueError(f"{where} 'corrected_value': Leave this blank for accept or escalate decisions.")
        audit.append({
            "id": record_id,
            "source_sha256": digest,
            "field": name,
            "extraction_fingerprint": fingerprint,
            "decision": decision,
            "original_value": original,
            "effective_value": effective,
            "reviewer": reviewer,
            "reviewed_at": reviewed_at.isoformat(),
            **notes,
        })
    return audit


def _validate_ledger(records: list[dict], ledger: list[dict]) -> list[dict]:
    if not ledger:
        raise ValueError("The review audit contains no decisions.")
    columns = sorted(_REQUIRED_COLUMNS - {"corrected_value"})
    rows = []
    for index, item in enumerate(ledger, 1):
        invalid = next((key for key in columns if not isinstance(item.get(key), str)), None)
        if invalid:
            raise ValueError(f"row {index}: {invalid!r} must be a string in the review audit.")
        rows.append({
            **{key: item[key] for key in columns},
            "corrected_value": item["effective_value"] if item["decision"] == "correct" else "",
            **{key: item[key] for key in REVIEW_NOTE_LIMITS if key in item},
        })
    # Audit corrections retain their JSON types, including literal text and null.
    checked = compile_decisions(records, rows, _typed_corrections=True)
    if checked != ledger:
        raise ValueError("The review audit disagrees with its baseline or contains invalid data.")
    return checked


def apply_review(records: list[dict], ledger: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """Apply a validated ledger to a private copy of the baseline extraction."""
    checked = _validate_ledger(records, ledger)

    reviewed = deepcopy(records)
    by_id = {record["id"]: record for record in reviewed}
    states = {"accept": "accepted", "correct": "corrected", "escalate": "escalated"}
    summary = dict.fromkeys(states.values(), 0)
    for item in checked:
        field = by_id[item["id"]]["fields"][item["field"]]
        decision = item["decision"]
        field["value"] = item["effective_value"]
        field["review_required"] = decision == "escalate"
        field["analyst_review"] = {
            key: item[key]
            for key in ("decision", "original_value", "extraction_fingerprint", "reviewer", "reviewed_at",
                        *REVIEW_NOTE_LIMITS)
            if key in item
        }
        summary[states[decision]] += 1
    return reviewed, summary


def _read_decision_csv(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        fieldnames = None
        while True:
            line = reader.line_num + 1
            try:
                cells = next(reader)
            except StopIteration:
                if fieldnames is None:
                    raise ValueError("Decision CSV is empty. Start with an exported review queue.")
                return
            except UnicodeDecodeError as error:
                raise ValueError("Save the decision CSV with UTF-8 encoding and try again.") from error
            except csv.Error as error:
                raise ValueError(f"line {line}: Malformed CSV record ({error}). Check quotes and commas.") from error

            if not any(cell.strip() for cell in cells):
                continue
            if fieldnames is None:
                fieldnames = cells
                seen = {}
                for column, name in enumerate(fieldnames, 1):
                    normalized = name.strip().casefold()
                    if not normalized:
                        raise ValueError(f"line {line}, column {column}: Restore the unique header from the exported queue.")
                    if normalized in seen:
                        previous, previous_name = seen[normalized]
                        raise ValueError(
                            f"line {line}, columns {previous} ({previous_name!r}) and {column} ({name!r}): "
                            "Conflicting headers. Reconcile the values and keep one column. "
                            "Use the original queue header for review fields."
                        )
                    seen[normalized] = column, name
                if missing := sorted(_REQUIRED_COLUMNS - set(fieldnames)):
                    raise ValueError(f"line {line}, column {missing[0]!r}: Restore the missing header from the exported queue.")
                continue
            if len(cells) < len(fieldnames):
                raise ValueError(f"line {line}, column {fieldnames[len(cells)]!r}: Missing cell. "
                                 "Keep a cell for every header, even if it is blank.")
            if len(cells) > len(fieldnames):
                raise ValueError(f"line {line}, column {len(fieldnames) + 1}: Unexpected cell. "
                                 "Quote text containing commas.")
            yield line, dict(zip(fieldnames, cells))


def import_decisions(
    predictions: Path, decisions: Path | Sequence[Path], output: Path, *, prior_audits: Sequence[Path] = (),
) -> int:
    """Validate every batch against one extraction before writing a new private audit."""
    records = read_jsonl(predictions)
    batches = (decisions,) if isinstance(decisions, Path) else decisions
    merged = {}
    completed = 0
    for is_prior, paths in ((True, prior_audits), (False, batches)):
        for path in paths:
            try:
                if is_prior:
                    rows = _validate_ledger(records, read_jsonl(path))
                else:
                    with closing(_read_decision_csv(path)) as decisions_with_lines:
                        rows = _compile_decisions(records, decisions_with_lines)
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"{path.name}: {error}") from error
            if not is_prior:
                completed += len(rows)
            for row in rows:
                key = row["id"], row["field"]
                previous, previous_path = merged.setdefault(key, (row, path.name))
                if previous != row:
                    raise ValueError(f"Conflicting review decisions for {key[0]} / {key[1]} "
                                     f"in {previous_path} and {path.name}.")
    if not completed:
        raise ValueError("Decision CSV has no completed decisions.")

    lines = (json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row, _ in merged.values())
    _publish_private_file(output, lines, label="Review audit")
    return len(merged)


def export_decisions(predictions: Path, audit: Path, output: Path) -> int:
    """Build a field-level handoff from an audit and the extraction it reviewed."""
    if output.suffix.casefold() != ".csv":
        raise ValueError("--output must end in .csv.")
    if output.resolve().is_relative_to(Path("docs").resolve()):
        raise ValueError("Choose a private output directory outside docs for the review report.")

    records = read_jsonl(predictions)
    ledger = read_jsonl(audit)
    try:
        decisions = _validate_ledger(records, ledger)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"{audit.name}: {error}") from error

    by_id = {record["id"]: record for record in records}
    validator = Draft202012Validator(letter_schema(), format_checker=Draft202012Validator.FORMAT_CHECKER)
    for record_id in dict.fromkeys(decision["id"] for decision in decisions):
        if error := next(validator.iter_errors(by_id[record_id]), None):
            raise ValueError(f"{predictions.name}: record {record_id}, {error.json_path}: {error.message}")

    rows = []
    for decision in decisions:
        record = by_id[decision["id"]]
        source_url = record["source_url"]
        fields = {
            **decision,
            "company": record["fields"]["company"]["value"],
            "letter_date": record["fields"]["letter_date"]["value"],
            "source_url": source_url if source_url.startswith("https://www.fda.gov/") else "",
        }
        rows.append([fields.get(column, "") for column in _REPORT_COLUMNS])
    _publish_private_file(output, _csv_lines(chain((_REPORT_COLUMNS,), rows)), label="Review report")
    return len(rows)


def _publish_private_file(output: Path, lines, *, label: str) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-review-", dir=output.parent) as stage:
        pending = Path(stage) / "review"
        with pending.open("w", encoding="utf-8", newline="") as handle:
            handle.writelines(lines)
        pending.chmod(0o600)
        try:
            os.link(pending, output)
        except FileExistsError as error:
            raise ValueError(f"{label} already exists. Choose a new output path.") from error
