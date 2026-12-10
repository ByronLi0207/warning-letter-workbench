"""Filter warning letters from the flat bundle export."""

from __future__ import annotations

import csv
import re
import sys
import tempfile
import unicodedata
from argparse import Namespace
from collections.abc import Iterable
from contextlib import closing
from datetime import date
from itertools import chain
from pathlib import Path

from .bundle import pin_bundle
from .export import _write_csv

REQUIRED_COLUMNS = ("company", "letter_date", "category", "cfr")
CFR_NUMBER = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+[a-z]?(?:-[0-9]+)?)?(?:\([a-z0-9]+\))*")
INVALID_UTF8 = re.compile(r"[\udc80-\udcff]")


def _normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _citation(value: str, location: str) -> str:
    citation = re.sub(r"^(?:21\s*)?c\.?\s*f\.?\s*r\.?\s*", "", unicodedata.normalize("NFKC", value).strip().lower())
    citation = re.sub(r"^[\s,:]*(?:parts?|sections?|§{1,2})\s*", "", citation)
    citation = re.sub(r"\s+", "", citation)
    if not CFR_NUMBER.fullmatch(citation):
        raise ValueError(f"{location}: expected a 21 CFR part or section such as 1271.10, got {value!r}.")
    return citation.replace(",", "")


def _matches_citation(value: str, query: str) -> bool:
    return value == query or value.startswith((query + ".", query + "("))


def _issue_date(value: str, location: str) -> date:
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return parsed
    except ValueError:
        pass
    raise ValueError(f"{location}: expected a valid date in YYYY-MM-DD format.")


def _csv_rows(path: Path):
    # Keep undecodable bytes in their cells so errors can identify the CSV record.
    with path.open(encoding="utf-8-sig", errors="surrogateescape", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        while True:
            line = reader.line_num + 1
            try:
                cells = next(reader)
            except StopIteration:
                return
            except csv.Error as error:
                repair = (
                    "Shorten the field before retrying."
                    if "field larger than field limit" in str(error)
                    else "Check for unclosed quotes and double any quotes inside quoted fields."
                )
                raise ValueError(f"{path.name}: line {line}: invalid CSV record ({error}). {repair}") from error
            for column, cell in enumerate(cells, 1):
                if not cell.isascii() and INVALID_UTF8.search(cell):
                    raise ValueError(f"{path.name}: line {line}, column {column}: save the CSV as UTF-8.")
            if cells and (len(cells) > 1 or cells[0].strip()):
                yield line, cells


def _headers(path: Path, line: int, cells: list[str]) -> list[str]:
    headers = [cell.strip().casefold() for cell in cells]
    seen = set()
    for position, name in enumerate(headers, 1):
        where = f"{path.name}: line {line}, column {position}"
        if not name:
            raise ValueError(f"{where}: column name is empty. Add a name or remove the column.")
        if name in seen:
            raise ValueError(f"{where}: duplicate column name {name!r}. Give each column a unique name.")
        seen.add(name)
    for name in REQUIRED_COLUMNS:
        if name not in seen:
            raise ValueError(
                f"{path.name}: line {line}, column {name!r}: required column is missing. Add it to the header."
            )
    return headers


def _table(rows: Iterable[dict[str, str]]) -> None:
    columns = ("letter_date", "company", "category", "cfr")
    table = [("Issue date", "Company", "Category", "21 CFR")]
    for row in rows:
        table.append(tuple(
            "".join(char if char.isprintable() else " " for char in row[key]).strip()
            for key in columns
        ))
    widths = [max(map(len, column)) for column in zip(*table)]
    for cells in table:
        print("  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip())


def _write_xlsx(path: Path, source: Path, header_line: int, headers: list[str], matches) -> None:
    from xlsxwriter import Workbook
    from xlsxwriter.exceptions import XlsxWriterException

    try:
        with Workbook(path, {"tmpdir": str(path.parent), "constant_memory": True}) as workbook:
            sheet = workbook.add_worksheet("Letters")
            rows = chain(((header_line, headers),), ((line, row.values()) for line, row in matches))
            for index, (line, cells) in enumerate(rows):
                for column, value in enumerate(cells):
                    status = sheet.write_string(index, column, value)
                    if status:
                        reason = "cell text exceeds 32,767 characters" if status == -2 else "outside XLSX limits"
                        raise ValueError(
                            f"{source.name}: line {line}, column {headers[column]!r}: {reason}. "
                            "Shorten the input or export to CSV."
                        )
    except XlsxWriterException as error:
        raise ValueError(f"Could not write XLSX: {error}") from error


def search_letters(args: Namespace) -> int:
    company, category = _normalized(args.company), _normalized(args.category)
    citation = _citation(args.cfr, "--cfr") if args.cfr is not None else ""
    section, subsection, _ = citation.partition("(")
    start = _issue_date(args.start, "--start") if args.start is not None else None
    end = _issue_date(args.end, "--end") if args.end is not None else None
    if start and end and start > end:
        raise ValueError("--start must be on or before --end.")

    source = pin_bundle(args.input) / "letters.csv" if args.input.is_dir() else args.input
    output = args.output
    if output:
        suffix = output.suffix.casefold()
        if suffix not in (".csv", ".xlsx"):
            raise ValueError("--output must end in .csv or .xlsx.")
        if output.resolve() == source.resolve():
            raise ValueError("--output must differ from the input CSV.")

    matches = []
    section_matches = []
    has_subsections = False
    total = 0
    with closing(_csv_rows(source)) as rows:
        header_line, cells = next(rows, (1, []))
        headers = _headers(source, header_line, cells)
        for line, cells in rows:
            if not any(cell.strip() for cell in cells):
                continue
            total += 1
            where = f"{source.name}: line {line}, column"
            if len(cells) < len(headers):
                raise ValueError(f"{where} {headers[len(cells)]!r}: missing field. Use an empty cell for a missing value.")
            if len(cells) > len(headers):
                raise ValueError(f"{where} {len(headers) + 1}: unexpected field. Quote values containing commas.")
            row = dict(zip(headers, cells))
            raw_date = row["letter_date"].strip()
            issued = _issue_date(raw_date, f"{where} 'letter_date'") if raw_date else None
            citations = [
                _citation(value, f"{where} 'cfr'") for value in row["cfr"].split("|") if value.strip()
            ]
            if subsection and not has_subsections:
                has_subsections = any(value.startswith(section + "(") for value in citations)
            if (
                (company and company not in _normalized(row["company"]))
                or (category and category != (_normalized(row["category"]) or "unclassified"))
                or (section and not any(_matches_citation(value, section) for value in citations))
                or (start and (issued is None or issued < start))
                or (end and (issued is None or issued > end))
            ):
                continue
            if subsection and not any(_matches_citation(value, citation) for value in citations):
                section_matches.append((line, row))
            else:
                matches.append((line, row))

    if subsection and not has_subsections:
        matches = section_matches
        unit = "section" if "." in section else "part"
        print(f"Searched by {unit} {section}. This input has no subsection citations for that {unit}.", file=sys.stderr)
    matches.sort(key=lambda match: match[1]["letter_date"].strip(), reverse=True)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".docai-search-", dir=output.parent) as temporary:
            staged = Path(temporary) / output.name
            if suffix == ".xlsx":
                _write_xlsx(staged, source, header_line, headers, matches)
            else:
                _write_csv(staged, headers, (row.values() for _, row in matches))
            staged.replace(output)
    else:
        _table(row for _, row in matches)
    print(f"Matched {len(matches)} of {total} letters.")
    if output:
        print(f"Wrote {output}.")
    return 0
