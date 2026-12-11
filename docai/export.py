"""Validate and serialize workbench outputs."""

from __future__ import annotations

import csv
import hashlib
import json
from codecs import BOM_UTF8
from io import StringIO
from itertools import chain
from pathlib import Path

from jsonschema import Draft202012Validator

from .extract import FIELDS
from .privacy import PROTECTED_SOURCE_ID
from .taxonomy import CATEGORIES, TOPICS

FINGERPRINT_PATTERN = r"^v1:[a-f0-9]{64}$"
REVIEW_STATES = {"accept": "accepted", "correct": "corrected", "escalate": "unresolved"}
REVIEW_NOTE_LIMITS = {"review_rationale": 2000, "review_reference": 500}
REVIEW_QUEUE_COLUMNS = (
    "id", "source_url", "source_sha256", "field", "proposed_value", "confidence",
    "method", "evidence", "decision", "corrected_value", "reviewer", "reviewed_at",
    "extraction_fingerprint", *REVIEW_NOTE_LIMITS,
)
CSV_LEADING_CONTROLS = ("\t", "\r", "\n")


def extraction_fingerprint(record: dict, name: str) -> str:
    """Bind a decision to the exact extraction presented for one field."""
    field = record["fields"][name]
    binding = {
        "record_id": record["id"], "source_sha256": record["source_sha256"], "field": name,
        **{key: field[key] for key in ("value", "evidence", "confidence", "method")},
    }
    payload = json.dumps(binding, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return "v1:" + hashlib.sha256(payload).hexdigest()


def _array(items: dict) -> dict:
    return {"type": "array", "items": items, "uniqueItems": True}


def _object(properties: dict) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def letter_schema() -> dict:
    text = {"type": "string", "minLength": 1}
    optional_text = {"type": ["string", "null"], "minLength": 1}
    fields = {
        "company": optional_text,
        "letter_date": dict(optional_text, format="date"),
        "office": optional_text,
        "category": {"enum": [*CATEGORIES, None]},
        "cfr": _array({"type": "string", "pattern": r"^[0-9]+(?:\.[0-9]+[a-z]?(?:-[0-9]+)?)?$"}),
        "topics": _array({"enum": list(TOPICS)}),
    }
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Warning Letter Workbench record",
        "description": "One record per FDA warning letter. Confidence is a heuristic score.",
        **_object({
            "id": {"type": "string", "pattern": "^[0-9a-f]{16}$"},
            "source_url": {
                "type": "string", "format": "uri",
                "pattern": r"^(?:https://www[.]fda[.]gov/[^\s]+|urn:docai:source:[a-f0-9]{32})$",
            },
            "source_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "subject": {"type": "string"},
            "fields": _object({
                name: _object({
                    "value": spec,
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "evidence": _array(text),
                    "method": text,
                    "review_required": {"type": "boolean"},
                })
                for name, spec in fields.items()
            }),
        }),
    }
    schema_fields = schema["properties"]["fields"]["properties"]
    schema_fields["cfr"]["properties"]["subsections"] = _array({
        "type": "string", "pattern": r"^[0-9]+\.[0-9]+[a-z]?(?:-[0-9]+)?(?:\([a-z0-9]+\))+$",
    })
    for name, field in schema_fields.items():
        analyst = _object({
            "decision": {"enum": list(REVIEW_STATES)},
            "original_value": fields[name],
            "extraction_fingerprint": {"type": "string", "pattern": FINGERPRINT_PATTERN},
            "reviewer": text,
            "reviewed_at": dict(text, format="date-time"),
        })
        analyst["properties"].update({key: dict(text, maxLength=limit)
                                      for key, limit in REVIEW_NOTE_LIMITS.items()})
        field["properties"]["analyst_review"] = analyst
    return schema


def read_jsonl(path: Path, *, expected_sha256: str | None = None, validate_paragraphs: bool = False) -> list[dict]:
    rows = []
    payload = path.read_bytes()
    if expected_sha256 and hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise ValueError("Source snapshot digest disagrees with its manifest.")
    if payload.startswith(BOM_UTF8):
        raise ValueError(f"{path.name}: line 1, column 1: Save the JSONL as UTF-8 without a byte order mark.")
    for line_number, line in enumerate(payload.decode("utf-8").split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path.name}: line {line_number}, column {error.colno}: {error.msg}. "
                             "Use one JSON object per line.") from error
        if not isinstance(row, dict):
            raise ValueError(f"{path.name}:{line_number}: expected an object.")
        if validate_paragraphs and "paragraphs" in row:
            paragraphs = row["paragraphs"]
            if not isinstance(paragraphs, list) or any(not isinstance(text, str) for text in paragraphs):
                raise ValueError(f"{path.name}:{line_number}: paragraphs must be an array of strings.")
        rows.append(row)
    return rows


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, list):
        value = " | ".join(value)
    if isinstance(value, str) and (value.startswith(CSV_LEADING_CONTROLS)
                                  or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def csv_filter_text(value: str) -> str:
    """Interpret escaped leading whitespace for search while leaving the cell intact."""
    if value.startswith("'") and value[1:2] in CSV_LEADING_CONTROLS:
        return value[1:]
    return value


def _write_csv(path: Path, headers: list[str], rows, *, encoding: str = "utf-8") -> None:
    with path.open("w", encoding=encoding, newline="") as handle:
        handle.writelines(_csv_lines(chain((headers,), rows)))


def _csv_lines(rows):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    for row in rows:
        writer.writerow([_cell(cell) for cell in row])
        yield buffer.getvalue().removesuffix("\r\n") + "\n"
        buffer.seek(0)
        buffer.truncate()


def filtered_letters_csv_lines(records: list[dict]):
    """Serialize handoff columns without fingerprints or protected source links."""
    columns = ("company", "letter_date", "category", "cfr", "source_url", "office", "subject", "topics")
    rows = (
        [
            *(_csv_field_values(key, record["fields"][key])[0]
              for key in ("company", "letter_date", "category", "cfr")),
            record["source_url"] if record["source_url"].startswith("https://www.fda.gov/") else "",
            record["fields"]["office"]["value"],
            record.get("subject", ""),
            record["fields"]["topics"]["value"],
        ]
        for record in records
    )
    return _csv_lines(chain((columns,), rows))


def review_queue_rows(records: list[dict]) -> list[list]:
    """Return review rows in the same order as the dashboard queue."""
    empty_notes = [""] * len(REVIEW_NOTE_LIMITS)
    rows = [
        [record["id"], record["source_url"], record["source_sha256"], name,
         field["value"], field["confidence"], field["method"], field["evidence"], "", "", "", "",
         extraction_fingerprint(record, name), *empty_notes]
        for record in records
        for name, field in record["fields"].items()
        if field["review_required"]
    ]
    return sorted(rows, key=lambda row: (row[5], row[0], row[3]))


def review_queue_csv_lines(rows):
    """Serialize a header and complete rows for both full and filtered downloads."""
    return _csv_lines(chain((REVIEW_QUEUE_COLUMNS,), rows))


def export_records(records: list[dict], output: Path) -> int:
    schema = letter_schema()
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    seen = set()
    for record in records:
        errors = list(validator.iter_errors(record))
        if errors:
            first = errors[0]
            raise ValueError(f"{record.get('source_url', 'Record')}: {first.json_path}: {first.message}")
        if record["id"] in seen:
            raise ValueError("Duplicate source URL or output ID collision.")
        seen.add(record["id"])

    write_json(output / "letter.schema.json", schema)
    with (output / "letters.jsonl").open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")

    with (output / "letters.csv").open("w", encoding="utf-8", newline="") as handle:
        handle.writelines(letters_csv_lines(records))
    queue = review_queue_rows(records)
    (output / "review-queue.csv").write_text("".join(review_queue_csv_lines(queue)), encoding="utf-8")
    return len(queue)


def letters_csv_lines(records: list[dict], *, legacy_source_ids: bool = False):
    """Serialize the full letter export, leaving protected source links blank."""
    prefix = ["id", "source_url", "source_sha256", "subject"]
    reviewed = any("analyst_review" in field for record in records for field in record["fields"].values())
    review_columns = ([f"{name}_review_state" for name in FIELDS]
                      + [f"{name}_{key}" for name in FIELDS for key in REVIEW_NOTE_LIMITS]) if reviewed else []
    headers = prefix + [column for name in FIELDS
                        for column in (name, f"{name}_confidence", f"{name}_review_required")] + review_columns
    rows = (
        [record["id"],
         "" if not legacy_source_ids and PROTECTED_SOURCE_ID.fullmatch(record["source_url"]) else record["source_url"],
         record["source_sha256"], record["subject"]]
        + [cell for name in FIELDS for cell in _csv_field_values(name, record["fields"][name])]
        + [_review_state(record["fields"][name]) for name in FIELDS if reviewed]
        + [record["fields"][name].get("analyst_review", {}).get(key, "")
           for name in FIELDS if reviewed for key in REVIEW_NOTE_LIMITS]
        for record in records
    )
    return _csv_lines(chain((headers,), rows))


def _csv_field_values(name: str, field: dict) -> tuple:
    value = field["value"]
    if name == "cfr" and value:
        value = value + [citation for citation in field.get("subsections", ()) if citation.partition("(")[0] in value]
    return value, field["confidence"], field["review_required"]


def _review_state(field: dict) -> str:
    if review := field.get("analyst_review"):
        return REVIEW_STATES[review["decision"]]
    return "unresolved" if field["review_required"] else "not_queued"
