"""Validate analyst decisions and write an overlay separate from extraction."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from collections.abc import Sequence
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator

from .export import REVIEW_NOTE_LIMITS, _cell, extraction_fingerprint, letter_schema, read_jsonl

_REQUIRED_COLUMNS = {"id", "source_sha256", "field", "decision", "corrected_value",
                     "reviewer", "reviewed_at", "extraction_fingerprint"}
_DECISIONS = {"accept", "correct", "escalate"}


def compile_decisions(records: list[dict], rows, *, _typed_corrections: bool = False) -> list[dict]:
    """Return validated decisions and effective values without changing predictions."""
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
    for index, row in enumerate(rows, 2):
        record_id, digest, name = (row.get(key, "").strip()
                                   for key in ("id", "source_sha256", "field"))
        key = (record_id, name)
        if key in seen:
            raise ValueError(f"Duplicate review input at row {index}.")
        seen.add(key)
        if record_id not in by_id or digest != by_id[record_id]["source_sha256"]:
            raise ValueError(f"Unknown record or stale source digest at review row {index}.")
        if name not in validators:
            raise ValueError(f"Unknown review field at row {index}.")
        record = by_id[record_id]
        original = record["fields"][name]["value"]
        fingerprint = extraction_fingerprint(record, name)
        if row.get("extraction_fingerprint") != fingerprint:
            raise ValueError(f"Missing or stale extraction fingerprint at review row {index}.")
        if "proposed_value" in row and row["proposed_value"] != str(_cell(original)):
            raise ValueError(f"The extracted value changed at review row {index}.")

        decision, reviewer, timestamp = (
            row.get(column, "").strip()
            for column in ("decision", "reviewer", "reviewed_at")
        )
        correction = row.get("corrected_value", "")
        if not _typed_corrections or isinstance(correction, str):
            correction = correction.strip()
        notes = {}
        for column, limit in REVIEW_NOTE_LIMITS.items():
            value = row.get(column, "")
            if not isinstance(value, str) or len(value.strip()) > limit or "\0" in value:
                raise ValueError(f"Invalid {column} at review row {index}.")
            if value := value.strip():
                notes[column] = value
        if not any((decision, correction, reviewer, timestamp, notes)):
            continue
        if decision not in _DECISIONS or not reviewer:
            raise ValueError(f"A valid decision and reviewer are required at row {index}.")
        try:
            reviewed_at = datetime.fromisoformat(timestamp)
        except ValueError as error:
            raise ValueError(f"Invalid review timestamp at row {index}.") from error
        if reviewed_at.utcoffset() is None:
            raise ValueError(f"Review timestamp needs a time zone at row {index}.")

        effective = original
        if decision == "correct":
            effective = correction
            if not _typed_corrections:
                if correction == "null":
                    effective = None
                elif name in {"cfr", "topics"}:
                    try:
                        effective = json.loads(correction)
                    except json.JSONDecodeError as error:
                        raise ValueError(f"Invalid correction at row {index}. Use a JSON array.") from error
            if not validators[name].is_valid(effective):
                raise ValueError(f"Invalid correction for {name} at row {index}.")
        elif correction:
            raise ValueError(f"Only a correct decision may include a correction at row {index}.")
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
    rows = []
    for item in ledger:
        rows.append({
            **{key: item[key] for key in _REQUIRED_COLUMNS - {"corrected_value"}},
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
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        if len(set(fieldnames)) != len(fieldnames) or not _REQUIRED_COLUMNS <= set(fieldnames):
            raise ValueError("Decision CSV must have unique columns and all review metadata.")
        rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError("Decision CSV contains a row with an unexpected column count.")
    return rows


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
                rows = (_validate_ledger(records, read_jsonl(path)) if is_prior
                        else compile_decisions(records, _read_decision_csv(path)))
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

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-review-", dir=output.parent) as stage:
        pending = Path(stage) / "review.jsonl"
        pending.write_text("".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n"
                                    for row, _ in merged.values()), encoding="utf-8")
        pending.chmod(0o600)
        try:
            os.link(pending, output)
        except FileExistsError as error:
            raise ValueError("Review audit already exists. Choose a new output path.") from error
    return len(merged)
