"""Compare saved posting snapshots and join changes to a QA tracking list."""

from __future__ import annotations

import sys
import tempfile
from argparse import Namespace
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .export import _write_csv
from .posted import _link, _subject_terms
from .posted_snapshot import read_posted_snapshot
from .search import _csv_rows, _normalized, _write_xlsx


LETTER_URL = "Warning Letter URL"
FOLLOW_UP = {"Response Letter URL": "New response", "Closeout Letter URL": "New closeout"}
LINK_LABELS = {LETTER_URL: "Letter", "Response Letter URL": "Response", "Closeout Letter URL": "Closeout"}
REQUIRED_COLUMNS = ["Posted Date", "Company Name", "Change", LETTER_URL]
REQUIRED_TRACKING_FIELDS = ("Owner", "Disposition")
TRACKING_FIELDS = (*REQUIRED_TRACKING_FIELDS, "Case ID")
TRACKING_ALIASES = {
    "letter url": LETTER_URL,
    "source url": LETTER_URL,
    "assigned to": "Owner",
    "status": "Disposition",
}


def _tracking_columns(path: Path, line: int, headers: list[str]) -> dict[str, int]:
    normalized_headers = [" ".join(_normalized(header).replace("_", " ").split()) for header in headers]
    header_names = {label.casefold(): label for label in (LETTER_URL, *TRACKING_FIELDS)}
    header_names.update((alias, label) for alias, label in TRACKING_ALIASES.items()
                        if label.casefold() not in normalized_headers)
    columns = {}
    for index, name in enumerate(normalized_headers):
        label = header_names.get(name)
        if label is None:
            continue
        if label in columns:
            raise ValueError(f"{path.name}: line {line}, column {index + 1}: duplicate {label!r}. Keep one column.")
        columns[label] = index
    for label in (LETTER_URL, *REQUIRED_TRACKING_FIELDS):
        if label not in columns:
            raise ValueError(f"{path.name}: line {line}, column {label!r}: required column is missing. "
                             "Add it to the header.")
    return columns


def _read_tracking(path: Path) -> dict[str, tuple[int, dict[str, str]]]:
    tracking = {}
    with closing(_csv_rows(path)) as rows:
        header_line, headers = next(((line, cells) for line, cells in rows if any(cell.strip() for cell in cells)),
                                    (1, []))
        columns = _tracking_columns(path, header_line, headers)
        for line, cells in rows:
            if not any(cell.strip() for cell in cells):
                continue
            where = f"{path.name}: line {line}, column"
            if len(cells) < len(headers):
                raise ValueError(f"{where} {headers[len(cells)].strip()!r}: missing field. "
                                 "Keep the column separator for an empty value.")
            if len(cells) > len(headers):
                raise ValueError(f"{where} {len(headers) + 1}: unexpected field. Quote values containing commas.")
            key = _link(cells[columns[LETTER_URL]].strip(), f"{where} {LETTER_URL!r}")
            if key in tracking:
                raise ValueError(f"{where} {LETTER_URL!r}: duplicate letter from line {tracking[key][0]}. "
                                 "Keep one tracking row per warning letter URL.")
            fields = {label: cells[columns[label]].strip() for label in TRACKING_FIELDS if label in columns}
            tracking[key] = line, fields
    return tracking


def _tracking_url_key(url: str) -> tuple[str, str, str]:
    parts = urlsplit(url)
    # Keep the query and fragment as supplied, including any empty delimiters.
    suffix = url[len("https://") + len(parts.netloc) + len(parts.path):]
    return parts.netloc.lower(), parts.path, suffix


def _match_tracking(path: Path, current_urls: set[str]) -> tuple[dict[str, tuple[int, dict[str, str]]], list[int]]:
    by_key = defaultdict(list)
    for url in current_urls:
        by_key[_tracking_url_key(url)].append(url)

    matched = {}
    unmatched = []
    for url, (line, fields) in _read_tracking(path).items():
        if url not in current_urls:
            host, url_path, suffix = _tracking_url_key(url)
            candidates = by_key.get((host, url_path, suffix), [])
            if not candidates and not url_path.endswith("//"):
                alternate = url_path.removesuffix("/") if url_path.endswith("/") else url_path + "/"
                candidates = by_key.get((host, alternate, suffix), [])
            if len(candidates) != 1:
                unmatched.append(line)
                continue
            url = candidates[0]
        if url in matched:
            raise ValueError(f"{path.name}: line {line}, column {LETTER_URL!r}: duplicate letter from line "
                             f"{matched[url][0]}. Keep one tracking row per warning letter URL.")
        matched[url] = line, fields
    return matched, unmatched


def _event_counts(counts: Counter[str]) -> str:
    return ", ".join(f"{counts[label]} {label.lower()}{'s' if counts[label] != 1 else ''}"
                     for label in ("New letter", *FOLLOW_UP.values()))


def _saved_coverage(metadata: dict) -> str:
    if metadata["reached_end"]:
        return "Full list"
    return f"After {metadata['oldest_posted_date']}"


def posted_changes(args: Namespace) -> int:
    suffix = args.output.suffix.casefold()
    if suffix not in (".csv", ".xlsx"):
        raise ValueError("--output must end in .csv or .xlsx.")
    if args.output.resolve() in {path.resolve() for path in (args.current, args.previous, args.tracking)}:
        raise ValueError("--output must differ from the input files.")
    terms = _subject_terms(args.subject)
    subject_terms = [_normalized(term) for term in terms]
    current, current_rows = read_posted_snapshot(args.current)
    previous, previous_rows = read_posted_snapshot(args.previous)
    if current["source_url"] != previous["source_url"]:
        raise ValueError(f"{args.current.name} and {args.previous.name}: use snapshots of the same FDA list.")
    if datetime.fromisoformat(current["saved_at"]) <= datetime.fromisoformat(previous["saved_at"]):
        raise ValueError(f"{args.current.name} and {args.previous.name}: use a --current snapshot saved after --previous.")

    tracking, unmatched = _match_tracking(args.tracking, {row[LETTER_URL] for _, row in current_rows})
    before = {row[LETTER_URL]: row for _, row in previous_rows}
    matches = []
    skipped = 0
    counts = Counter()
    start, end = current["posting_start"], current["posting_end"]
    for line, row in current_rows:
        posted = row["Posted Date"]
        subject = _normalized(row["Subject"])
        if posted > end or not all(term in subject for term in subject_terms):
            continue
        key = row[LETTER_URL]
        if args.tracked_only and key not in tracking:
            continue
        old = before.get(key)
        if old is None:
            if posted < start:
                continue
            if not previous["reached_end"] and posted <= previous["oldest_posted_date"]:
                skipped += 1
                continue
            changes = ["New letter"]
        else:
            changes = [event for label, event in FOLLOW_UP.items() if row[label] and not old[label]]
            if not changes:
                continue
        counts.update(changes)

        record = {label: row[label] for label in ("Posted Date", "Company Name", LETTER_URL)}
        record["Change"] = ", ".join(changes)
        for label, event in FOLLOW_UP.items():
            record[label] = row[label] if old is None or event in changes else ""
        tracking_line, tracking_fields = tracking.get(key, (None, {}))
        for label in TRACKING_FIELDS:
            value = tracking_fields.get(label, "")
            if suffix == ".xlsx" and len(value) > 32_767:
                raise ValueError(f"{args.tracking.name}: line {tracking_line}, column {label!r}: "
                                 "cell text exceeds 32,767 characters. Shorten it or export to CSV.")
            record[label] = value
        matches.append((line, record))

    columns = REQUIRED_COLUMNS + [label for label in (*TRACKING_FIELDS, *FOLLOW_UP)
                                  if any(row[label] for _, row in matches)]
    counts_note = _event_counts(counts)
    letter_noun = "letter" if len(matches) == 1 else "letters"
    summary = f"Found {counts_note} across {len(matches)} {letter_noun}."
    skipped_note = f"Skipped {skipped} {'letter' if skipped == 1 else 'letters'} without prior coverage."
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-posted-changes-", dir=args.output.parent) as temporary:
        staged = Path(temporary) / args.output.name
        if suffix == ".xlsx":
            preamble = (
                ("New letters posted", f"{start} through {end}"),
                ("Follow-up links checked", f"Letters present in both snapshots through {end}"),
                ("Subject must contain all", " | ".join(terms) if terms else "No filter"),
                ("FDA list", current["source_url"]),
                ("Previous snapshot", f"{args.previous.name} | {previous['saved_at']} | {_saved_coverage(previous)}"),
                ("Current snapshot", f"{args.current.name} | {current['saved_at']} | {_saved_coverage(current)}"),
                ("Tracking file", args.tracking.name),
                ("Change counts", f"{summary} {skipped_note}" if skipped else summary),
                ("Workbench version", __version__),
            )
            if args.tracked_only:
                preamble += (("Tracking scope", "Matched cases only"),)
            workbook_rows = [(line, {label: row[label] for label in columns}) for line, row in matches]
            locations = {index: f"{args.current.name}: data row {line}" for index, (line, _) in enumerate(matches)}
            _write_xlsx(staged, args.current, 1, columns, workbook_rows, dates=("Posted Date",),
                        links=LINK_LABELS, link_labels=LINK_LABELS, layout=True, preamble=preamble, locations=locations)
        else:
            _write_csv(staged, columns, ([row[label] for label in columns] for _, row in matches), encoding="utf-8-sig")
        staged.replace(args.output)

    print(summary)
    if skipped:
        print(skipped_note)
    if unmatched:
        count = len(unmatched)
        row_noun = "row" if count == 1 else "rows"
        line_noun = "line" if count == 1 else "lines"
        line_numbers = ", ".join(str(line) for line in unmatched)
        print(f"{args.tracking.name}: {count} tracking {row_noun} without a match in {args.current.name} "
              f"({line_noun} {line_numbers}, column {LETTER_URL!r}). Check the snapshot coverage. "
              "Copy the exact URL from the FDA list into the tracking CSV.", file=sys.stderr)
    print(f"Wrote {args.output}.")
    return 0
