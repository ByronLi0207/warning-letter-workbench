"""Check coverage and save the raw rows from locally saved FDA list pages."""

from __future__ import annotations

import re
import tempfile
from argparse import Namespace
from datetime import date
from pathlib import Path

from . import __version__
from .export import write_json
from .posted import LINK_COLUMNS, _link, _list_date, _posting_window, _saved_timestamp
from .source import ARCHIVE_URL, read_saved_archive_response, saved_archive_rows


def _row_count(value, where: str) -> int:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value.strip()):
        return int(value.replace(",", ""))
    raise ValueError(f"{where}: expected a nonnegative whole number, such as 1250 or 1,250.")


def _archive_count(source: Path, response: dict) -> int:
    counts = {}
    for key in ("recordsTotal", "recordsFiltered"):
        counts[key] = _row_count(response.get(key), f"{source.name}: line 1, column {key!r}")
    if counts["recordsTotal"] != counts["recordsFiltered"]:
        raise ValueError(f"{source.name}: line 1, column 'recordsFiltered': the list is filtered. "
                         "Clear all FDA list filters and save the pages again.")
    return counts["recordsTotal"]


def _source_url(value: str) -> str:
    if value.strip().rstrip("/") != ARCHIVE_URL:
        raise ValueError("--list-url: use the public FDA Warning Letters list address shown in the runbook.")
    return ARCHIVE_URL


def _checked_rows(pages: list[tuple[Path, list]]) -> list[tuple[int, dict[str, str]]]:
    newest_first = []
    last_date = None
    keys = set()
    for source, data in pages:
        for line, row in saved_archive_rows(source, data, require_records=True):
            where = f"{source.name}: data row {line}, column"
            posted = _list_date(row["Posted Date"], f"{where} 'Posted Date'").isoformat()
            if last_date is not None and posted > last_date:
                raise ValueError(f"{where} 'Posted Date': dates are out of order. "
                                 "Sort the FDA list by Posted Date newest first and save the pages in order.")
            issued = _list_date(row["Letter Issue Date"], f"{where} 'Letter Issue Date'", allow_blank=True)
            row["Posted Date"] = posted
            row["Letter Issue Date"] = issued.isoformat() if issued else ""
            for label in LINK_COLUMNS:
                row[label] = _link(row[label], f"{where} {label!r}", allow_blank=label != LINK_COLUMNS[0])
            key = row["Warning Letter URL"]
            if key in keys:
                raise ValueError(f"{where} 'Warning Letter URL': this letter appears more than once. "
                                 "Check for repeated pages and save them again from the same session.")
            keys.add(key)
            last_date = posted
            newest_first.append((line, row))
    return newest_first


def _coverage(rows: list, total: int, start: date, end: date, saved_at: str, where: str) -> dict:
    if end.isoformat() > saved_at[:10]:
        raise ValueError(f"{where} 'Posted Date': the requested end is after the UTC save date. "
                         "Use a date on or before the save date.")
    newest = rows[0][1]["Posted Date"] if rows else None
    oldest = rows[-1][1]["Posted Date"] if rows else None
    if newest and newest > saved_at[:10]:
        raise ValueError(f"{where} 'Posted Date': a posting is after the UTC save date. "
                         "Check when the pages were saved and enter that timestamp.")
    reached_end = len(rows) == total
    if len(rows) > total:
        raise ValueError(f"{where} 'recordsFiltered': there are more rows than the list count. Save the pages again.")
    if not reached_end and (oldest is None or oldest >= start.isoformat()):
        raise ValueError(f"{where} 'Posted Date': the oldest saved posting ({oldest or 'none'}) "
                         f"does not precede {start}. Add the next page and its offset until an older date "
                         "appears or the list ends.")
    return {"newest_posted_date": newest, "oldest_posted_date": oldest, "reached_end": reached_end}


def posted_snapshot(args: Namespace) -> int:
    start, end = _posting_window(args)
    saved_at = _saved_timestamp(args.saved_at)
    source_url = ARCHIVE_URL if args.list_url is None else _source_url(args.list_url)
    sources, output = args.input, args.output
    if output.suffix.casefold() != ".json":
        raise ValueError("--output must end in .json.")
    if any(output.resolve() == source.resolve() for source in sources):
        raise ValueError("--output must differ from the input pages.")
    if len(args.offset) != len(sources):
        raise ValueError("Give one --offset for each --input, in the same order. Start at offset 0.")

    total = None
    pages = []
    data = []
    offsets = []
    for source, raw_offset in zip(sources, args.offset):
        where = f"{source.name}: line 1, column"
        offset = _row_count(raw_offset, f"{where} '--offset'")
        if offset != len(data):
            raise ValueError(f"{where} '--offset': expected {len(data)} after the earlier pages, got {offset}. "
                             "Supply the pages in order, starting at offset 0, with none skipped or repeated.")
        response = read_saved_archive_response(source)
        if "snapshot" in response:
            raise ValueError(f"{where} 'snapshot': use an original FDA response page as input.")
        count = _archive_count(source, response)
        if total is not None and total != count:
            raise ValueError(f"{where} 'recordsFiltered': the list count changed between pages. "
                             "Save the pages again in one session.")
        total = count
        cells = response["data"]
        if not cells and (offset or count):
            raise ValueError(f"{where} 'data': this page is empty. Save the expected FDA response page again.")
        offsets.append(offset)
        pages.append((source, cells))
        data.extend(cells)

    rows = _checked_rows(pages)
    last_source = sources[-1]
    boundary = _coverage(rows, total, start, end, saved_at, f"{last_source.name}: data row {len(pages[-1][1])}, column")
    metadata = {
        "schema_version": 1,
        "source_url": source_url,
        "saved_at": saved_at,
        "posting_start": start.isoformat(),
        "posting_end": end.isoformat(),
        "page_count": len(pages),
        "page_offsets": offsets,
        "input_files": [source.name for source in sources],
        **boundary,
        "workbench_version": __version__,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-posted-snapshot-", dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        write_json(staged, {"snapshot": metadata, "recordsTotal": total, "recordsFiltered": total, "data": data})
        staged.replace(output)

    page_noun = "page" if len(pages) == 1 else "pages"
    row_noun = "row" if len(data) == 1 else "rows"
    edge = f"Oldest posting: {boundary['oldest_posted_date'] or 'none'}."
    if boundary["reached_end"]:
        edge += " Reached the end of the list."
    print(f"Covered postings from {start} through {end} ({len(data)} raw {row_noun} across "
          f"{len(pages)} {page_noun}). {edge}")
    print(f"Wrote {output}.")
    return 0


def read_posted_snapshot(source: Path, response: dict | None = None) -> tuple[dict, list]:
    """Read a checked snapshot for list exports and comparisons."""
    if response is None:
        response = read_saved_archive_response(source)
    meta = response.get("snapshot")
    where = f"{source.name}: line 1, column 'snapshot'"
    repair = "Build a new snapshot with docai posted-snapshot."
    if not isinstance(meta, dict) or type(meta.get("schema_version")) is not int or meta["schema_version"] != 1:
        raise ValueError(f"{where}: expected a version 1 posted snapshot. {repair}")
    try:
        source_url = _source_url(meta["source_url"])
        saved_at = _saved_timestamp(meta["saved_at"])
        start = date.fromisoformat(meta["posting_start"])
        end = date.fromisoformat(meta["posting_end"])
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"{where}: invalid list address, save time or posting window. {repair}") from error
    if (start > end or meta["posting_start"] != start.isoformat() or meta["posting_end"] != end.isoformat()
            or meta["saved_at"] != saved_at or meta["source_url"] != source_url):
        raise ValueError(f"{where}: invalid list address, save time or posting window. {repair}")

    data = response["data"]
    rows = _checked_rows([(source, data)])
    total = _archive_count(source, response)
    boundary = _coverage(rows, total, start, end, saved_at, f"{source.name}: line 1, column")
    offsets = meta.get("page_offsets")
    if (not isinstance(offsets, list) or not offsets
            or any(type(offset) is not int for offset in offsets)
            or offsets[0] != 0 or offsets != sorted(set(offsets)) or offsets[-1] >= max(1, len(data))
            or type(meta.get("page_count")) is not int or meta["page_count"] != len(offsets)
            or type(meta.get("reached_end")) is not bool
            or any(meta.get(key) != value for key, value in boundary.items())):
        raise ValueError(f"{where}: page counts or posting boundaries disagree with the saved rows. {repair}")
    return meta, rows
