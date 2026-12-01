"""Validate the public archive frame and its acquisition manifest."""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .privacy import PROTECTED_DIGEST_METHOD, PROTECTED_SOURCE_ID, protected_source_digest

ACQUISITION_SEED = 17439
PUBLIC_ACQUISITION_ORDER = "public-id-order-v1"
HISTORICAL_ACQUISITION_ORDER = "historical-membership-v2"

_FRAME_FILES = {"population_file", "population_sha256"}
_ACQUISITION_KEYS = {
    "acquisition_order", "attempted", "failed", "population_size", "sample_seed", "selected_urls",
}
_ACQUISITION_REQUIRED = _FRAME_FILES | _ACQUISITION_KEYS | {
    "documents", "end_date", "snapshot_sha256", "start_date",
}
_FDA_IDENTIFIER = re.compile(r"https://www[.]fda[.]gov/[^\s?#\\\x00-\x1f\x7f]+")


@dataclass(frozen=True)
class SourceFrame:
    payload: bytes
    rows: list[dict]


def select_sample(rows: list[dict], limit: int | None) -> list[dict]:
    ordered = sorted(rows, key=lambda row: row["source_url"])
    if limit is None:
        return ordered
    if limit < 1:
        raise ValueError("limit must be positive")
    size = min(limit, len(ordered))
    chosen = random.Random(ACQUISITION_SEED).sample(ordered, size)
    return sorted(chosen, key=lambda row: row["source_url"])


def _canonical_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD date.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a YYYY-MM-DD date.") from None
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a YYYY-MM-DD date.")
    return parsed


def manifest_window(manifest: dict) -> tuple[date | None, date | None]:
    start = _canonical_date(manifest["start_date"], "Source manifest start_date") if "start_date" in manifest else None
    end = _canonical_date(manifest["end_date"], "Source manifest end_date") if "end_date" in manifest else None
    if start is not None and end is not None and start > end:
        raise ValueError("Source manifest start_date must not follow end_date.")
    return start, end


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _read_frame(manifest: dict, folder: Path) -> SourceFrame:
    name = manifest.get("population_file")
    expected = manifest.get("population_sha256")
    if (not isinstance(name, str) or Path(name).name != name or "\\" in name
            or not name.endswith(".jsonl") or not isinstance(expected, str)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", expected)):
        raise ValueError("Population frame requires a local JSONL population_file and SHA-256 population_sha256.")
    path = folder / name
    if not path.is_file():
        raise ValueError(f"Population frame {name} is missing beside the source manifest.")
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected.lower():
        raise ValueError("Population frame digest disagrees with its manifest.")
    start, end = manifest_window(manifest)
    rows = []
    for number, line in enumerate(payload.decode("utf-8").split("\n"), 1):
        if not line.strip():
            continue
        location = f"{name}:{number}"
        try:
            row = json.loads(line, object_pairs_hook=_unique_object)
        except json.JSONDecodeError as error:
            raise ValueError(f"{location}: invalid JSON.") from error
        except ValueError as error:
            raise ValueError(f"{location}: {error}.") from error
        if not isinstance(row, dict) or row.keys() != {"source_url", "letter_date"}:
            raise ValueError(f"{location}: a frame row must contain only source_url and letter_date.")
        identifier = row["source_url"]
        if not isinstance(identifier, str) or not (
            _FDA_IDENTIFIER.fullmatch(identifier) or PROTECTED_SOURCE_ID.fullmatch(identifier)
        ):
            raise ValueError(f"{location}: invalid public source identifier.")
        issue = _canonical_date(row["letter_date"], f"{location}: letter_date")
        if (start is not None and issue < start) or (end is not None and issue > end):
            raise ValueError(f"{location}: an archive row is outside the issue-date window.")
        rows.append(row)
    identifiers = [row["source_url"] for row in rows]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Population frame identifiers must be unique.")
    if identifiers != sorted(identifiers):
        raise ValueError("Population frame rows must follow public identifier order.")
    return SourceFrame(payload, rows)


def _check_count(manifest: dict, key: str, count: int) -> None:
    if type(manifest[key]) is not int or manifest[key] != count:
        raise ValueError(f"Source manifest {key} count must equal {count}.")


def _validate_accounts(manifest: dict, frame: SourceFrame, corpus: list[dict], frame_dates: dict[str, str]) -> None:
    _check_count(manifest, "population_size", len(frame.rows))
    _check_count(manifest, "documents", len(corpus))
    snapshot_digest = manifest["snapshot_sha256"]
    if not isinstance(snapshot_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", snapshot_digest):
        raise ValueError("Source manifest snapshot_sha256 must be a SHA-256 digest.")

    selected = manifest["selected_urls"]
    if not isinstance(selected, list) or any(not isinstance(identifier, str) for identifier in selected):
        raise ValueError("Source manifest selected_urls must be an array of public source identifiers.")
    selected_ids = set(selected)
    if selected != sorted(selected_ids) or not selected_ids <= frame_dates.keys():
        raise ValueError("Acquisition members must be unique frame identifiers in public identifier order.")
    _check_count(manifest, "attempted", len(selected))

    order = manifest["acquisition_order"]
    if order not in (HISTORICAL_ACQUISITION_ORDER, PUBLIC_ACQUISITION_ORDER):
        raise ValueError("Unknown acquisition order.")
    if order == PUBLIC_ACQUISITION_ORDER:
        seed = manifest["sample_seed"]
        if seed is not None and (type(seed) is not int or seed != ACQUISITION_SEED):
            raise ValueError("Acquisition seed does not match public-id-order-v1.")
        limit = len(selected) if seed is not None else None
        if limit == 0 or selected != [row["source_url"] for row in select_sample(frame.rows, limit)]:
            raise ValueError("The public acquisition draw cannot be reproduced.")

    successful = [row["source_url"] for row in corpus]
    if successful != sorted(successful):
        raise ValueError("Corpus rows must follow public identifier order.")
    failures = manifest["failed"]
    if not isinstance(failures, list) or any(
        not isinstance(row, dict) or row.keys() != {"source_url", "reason"}
        or not isinstance(row["source_url"], str) or not isinstance(row["reason"], str)
        or not row["reason"].strip()
        for row in failures
    ):
        raise ValueError("Source manifest failed entries must contain a source_url and a nonempty reason.")
    failed = {row["source_url"] for row in failures}
    if len(failed) != len(failures):
        raise ValueError("Failed acquisition identifiers must be unique.")
    successful_ids = set(successful)
    if successful_ids & failed or selected_ids != successful_ids | failed:
        raise ValueError("Acquisition accounts do not reconcile.")

    protected = [row for row in corpus if PROTECTED_SOURCE_ID.fullmatch(row["source_url"])]
    if protected or "protected_source_sha256" in manifest:
        if manifest.get("protected_source_sha256") != PROTECTED_DIGEST_METHOD:
            raise ValueError("Unknown protected record digest method.")
        if any(row.get("source_sha256") != protected_source_digest(row) for row in protected):
            raise ValueError("A protected record digest differs.")


def validate_source_frame(manifest: dict, folder: Path, corpus: list[dict], *,
                          require_acquisition: bool = False) -> SourceFrame | None:
    """Return the exact frame bytes checked against the manifest and digest-verified corpus rows."""
    if {"reference_rank_overrides", "reference_rank_seed"} & manifest.keys():
        raise ValueError("The public manifest must omit private reference ranks.")
    acquisition = require_acquisition or bool(_ACQUISITION_KEYS & manifest.keys())
    if acquisition and (missing := _ACQUISITION_REQUIRED - manifest.keys()):
        raise ValueError(f"Source acquisition manifest is missing {', '.join(sorted(missing))}.")
    if not (_FRAME_FILES & manifest.keys()):
        return None
    frame = _read_frame(manifest, folder)
    frame_dates = {row["source_url"]: row["letter_date"] for row in frame.rows}
    seen: set[str] = set()
    for row in corpus:
        identifier = row.get("source_url")
        if not isinstance(identifier, str) or identifier not in frame_dates:
            raise ValueError("A corpus identifier is missing from the population frame.")
        if identifier in seen:
            raise ValueError("Corpus identifiers must be unique.")
        if (acquisition or row.get("letter_date") is not None) and row.get("letter_date") != frame_dates[identifier]:
            raise ValueError("A corpus issue date disagrees with its population frame row.")
        seen.add(identifier)
    if acquisition:
        _validate_accounts(manifest, frame, corpus, frame_dates)
    return frame
