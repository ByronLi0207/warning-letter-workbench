"""Filter warning letters from the flat bundle export."""

from __future__ import annotations

import csv
import json
import re
import sys
import tempfile
import unicodedata
from argparse import Namespace
from collections import defaultdict
from collections.abc import Iterable
from contextlib import closing
from datetime import date
from itertools import chain
from pathlib import Path
from textwrap import wrap
from urllib.parse import urlsplit

from .bundle import pin_bundle
from .export import _write_csv, csv_filter_text

REQUIRED_COLUMNS = ("company", "letter_date", "category", "cfr")
COLUMN_ALIASES = {
    "company": "company name",
    "letter_date": "issue date",
    "category": "product category",
    "cfr": "cfr citations",
    "source_url": "source url",
}
ARCHIVE_CSV = Path(__file__).with_name("archive") / "letters.csv"
SUPPLIER_ALIASES = {"company name", "supplier", "supplier name", "vendor", "vendor name"}
COMPANY_WORDS = {"lab": "laboratory", "labs": "laboratories"}
LEGAL_SUFFIXES = {"inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "plc", "llp"}
APOSTROPHES = str.maketrans("", "", "'‘’ʻʼ‛")
CFR_NUMBER = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+[a-z]?(?:-[0-9]+)?)?(?:\([a-z0-9]+\))*")
INVALID_UTF8 = re.compile(r"[\udc80-\udcff]")
POSTED_WIDTHS = {
    "Posted Date": 13,
    "Letter Issue Date": 13,
    "Company Name": 32,
    "Issuing Office": 21,
    "Subject": 38,
    "Warning Letter URL": 20,
    "Response Letter URL": 20,
    "Closeout Letter URL": 20,
    "Posting Lag (days)": 13,
}


def _normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _company_words(value: str) -> list[str]:
    name = _normalized(value).translate(APOSTROPHES)
    words = "".join(
        char if char.isalnum() or unicodedata.category(char).startswith("M") else " "
        for char in name
    ).split()
    return [COMPANY_WORDS.get(word, word) for word in words if any(char.isalnum() for char in word)]


def _supplier_key(value: str) -> tuple[str, ...]:
    words = _company_words(value)
    if len(words) > 2 and words[-2] == "co" and words[-1] in {"ltd", "limited"}:
        return tuple(words[:-2])
    if len(words) > 3 and words[-3:] == ["l", "l", "c"]:
        return tuple(words[:-3])
    if len(words) > 1 and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    return tuple(words)


def _citation(value: str, location: str) -> str:
    citation = re.sub(r"^(?:21\s*)?c\.?\s*f\.?\s*r\.?\s*", "", unicodedata.normalize("NFKC", value).strip().lower())
    citation = re.sub(r"^[\s,:]*(?:parts?|sections?|§{1,2})\s*", "", citation)
    split_digits = re.search(r"[0-9]\s+[0-9]", citation)
    citation = re.sub(r"\s+", "", citation)
    if split_digits or not CFR_NUMBER.fullmatch(citation):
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
    raise ValueError(
        f"{location}: Remove the time and enter a calendar date as YYYY-MM-DD, for example 2025-10-02."
    )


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


def _checked_headers(path: Path, line: int, cells: list[str]) -> list[str]:
    headers = [cell.strip().casefold() for cell in cells]
    seen = set()
    for position, name in enumerate(headers, 1):
        where = f"{path.name}: line {line}, column {position}"
        if not name:
            raise ValueError(f"{where}: column name is empty. Add a name or remove the column.")
        if name in seen:
            raise ValueError(f"{where}: duplicate column name {name!r}. Give each column a unique name.")
        seen.add(name)
    return headers


def _headers(path: Path, line: int, cells: list[str]) -> tuple[list[str], dict[str, str]]:
    headers = _checked_headers(path, line, cells)
    seen = set(headers)
    columns = {
        name: name if name in seen else alias
        for name, alias in COLUMN_ALIASES.items()
        if name in seen or alias in seen
    }
    missing = [name for name in REQUIRED_COLUMNS if name not in columns]
    if len(missing) == 1:
        raise ValueError(
            f"{path.name}: line {line}, column {missing[0]!r}: required column is missing. Add it to the header."
        )
    if missing:
        names = ", ".join(repr(name) for name in missing)
        raise ValueError(
            f"{path.name}: line {line}: missing required columns {names}. "
            "Rename the corresponding columns or add them to the comma-separated header."
        )
    return headers, columns


def _check_row(path: Path, line: int, headers: list[str], cells: list[str]) -> None:
    where = f"{path.name}: line {line}, column"
    if len(cells) < len(headers):
        raise ValueError(f"{where} {headers[len(cells)]!r}: missing field. Use an empty cell for a missing value.")
    if len(cells) > len(headers):
        raise ValueError(f"{where} {len(headers) + 1}: unexpected field. Quote values containing commas.")


def _table(rows: Iterable[dict[str, str]], source_columns: dict[str, str], status_column: str | None) -> None:
    columns = tuple(source_columns[name] for name in ("letter_date", "company", "category", "cfr"))
    headings = ("Issue date", "Company", "Category", "21 CFR")
    if status_column:
        columns += (status_column,)
        headings += ("CFR match status",)
    _print_table(headings, (tuple(row[key] for key in columns) for row in rows))


def _print_table(headings, rows) -> None:
    table = [headings]
    for row in rows:
        table.append(tuple(
            "".join(char if char.isprintable() else " " for char in csv_filter_text(cell)).strip()
            for cell in row
        ))
    widths = [max(map(len, column)) for column in zip(*table)]
    for cells in table:
        print("  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip())


def _wrapped_lines(text: str, width: int) -> int:
    # Leave room for wide letters and for differences in how spreadsheets break words.
    return sum(max(1, len(wrap(line, width=max(1, int(width * 0.83))))) for line in text.split("\n"))


def _is_xlsx_https_link(value: str) -> bool:
    if re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return False
    try:
        url = urlsplit(value)
    except ValueError:
        return False
    if url.scheme != "https" or not url.hostname or url.username is not None:
        return False
    # Excel limits the address and the fragment separately, in UTF-16 units.
    return all(len(part.encode("utf-16-le")) <= 2 * 2079 for part in value.split("#", 1))


def _write_xlsx(path: Path, source: Path, header_line: int, headers: list[str], matches, *,
                links=(), dates=(), notes=(), layout=False, preamble=(), locations=None, link_labels=None,
                https_links=()) -> None:
    from xlsxwriter import Workbook
    from xlsxwriter.exceptions import XlsxWriterException

    link_labels = link_labels or {}
    try:
        options = {"tmpdir": str(path.parent), "constant_memory": True, "default_date_format": "yyyy-mm-dd"}
        with Workbook(path, options) as workbook:
            sheet = workbook.add_worksheet("Letters")
            wrap_format = workbook.add_format({"text_wrap": True, "valign": "top"}) if layout else None
            header_format = workbook.add_format({"text_wrap": True, "valign": "top", "bold": True}) if layout else None
            url_format = workbook.add_format({"text_wrap": True, "valign": "top", "hyperlink": True}) if layout else None
            date_format = workbook.add_format({"valign": "top", "num_format": "yyyy-mm-dd"}) if layout else None
            widths = [POSTED_WIDTHS.get(header, len(header) + 2) for header in headers]
            for column, header in enumerate(headers):
                if layout:
                    sheet.set_column(column, column, widths[column])
                elif header in dates:
                    sheet.set_column(column, column, len(header) + 2)
            for index, (label, value) in enumerate(preamble):
                sheet.set_row(index, min(409, 15 * max(
                    _wrapped_lines(label, sum(widths[:2])),
                    _wrapped_lines(value, sum(widths[2:])),
                )))
                sheet.merge_range(index, 0, index, 1, "", header_format)
                sheet.write_string(index, 0, label, header_format)
                if len(headers) > 3:
                    sheet.merge_range(index, 2, index, len(headers) - 1, "", wrap_format)
                if sheet.write_string(index, 2, value, wrap_format):
                    raise ValueError(f"XLSX note {label!r} exceeds 32,767 characters. "
                                     "Shorten the input or export to CSV.")
            header_index = len(preamble) + 1 if preamble else 0
            if layout:
                sheet.set_landscape()
                sheet.fit_to_pages(1, 0)
                sheet.set_margins(0.35, 0.35, 0.45, 0.45)
                sheet.repeat_rows(header_index)
                sheet.freeze_panes(header_index + 1, 0)
            rows = chain(((header_line, headers),), ((line, row.values()) for line, row in matches))
            link_count = 0
            for index, (line, cells) in enumerate(rows):
                row_index = header_index + index
                row_lines = 1
                for column, value in enumerate(cells):
                    if value is None:
                        continue
                    header = headers[column]
                    is_link = index and value and (
                        header in links
                        or (header in https_links and link_count < 65_530 and _is_xlsx_https_link(value))
                    )
                    display = link_labels.get(header, value) if is_link else value
                    if layout and isinstance(display, str):
                        row_lines = max(row_lines, _wrapped_lines(display, widths[column]))
                    if is_link:
                        status = sheet.write_url(row_index, column, value, url_format,
                                                 string=display if layout or header in link_labels else None)
                        link_count += 1
                    elif index and header in dates and value >= "1900-01-01":
                        status = sheet.write_datetime(row_index, column, date.fromisoformat(value), date_format)
                    elif isinstance(value, int):
                        status = sheet.write_number(row_index, column, value, wrap_format)
                    else:
                        status = sheet.write_string(row_index, column, value, wrap_format if index else header_format)
                    if status:
                        reason = {
                            -2: "cell text exceeds 32,767 characters",
                            -3: "link exceeds 2,079 characters",
                            -4: "sheet exceeds 65,530 links",
                        }.get(status, "outside XLSX limits")
                        location = f"{source.name}: line {line}"
                        if index and locations is not None:
                            location = locations.get(index - 1, location)
                        raise ValueError(f"{location}, column {header!r}: {reason}. Shorten the input or export to CSV.")
                if layout and row_lines > 1:
                    sheet.set_row(row_index, min(409, row_lines * 15))
            if layout:
                sheet.autofilter(header_index, 0, row_index, len(headers) - 1)
            if notes:
                note_sheet = workbook.add_worksheet("Notes")
                note_sheet.set_column(0, 0, max(len(label) for label, _ in notes) + 2)
                for row, (label, value) in enumerate(notes):
                    note_sheet.write_string(row, 0, label)
                    if note_sheet.write_string(row, 1, value):
                        raise ValueError(f"XLSX note {label!r} exceeds 32,767 characters. "
                                         "Shorten the input or export to CSV.")
    except XlsxWriterException as error:
        raise ValueError(f"Could not write XLSX: {error}") from error


def _export_search(output, source, header_line, headers, matches, *, https_links=()):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-search-", dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        if output.suffix.casefold() == ".xlsx":
            _write_xlsx(staged, source, header_line, headers, matches, https_links=https_links)
        else:
            _write_csv(staged, headers, (row.values() for _, row in matches))
        staged.replace(output)


def _unused_supplier_header(name: str, keys: set[str]) -> str:
    header = name
    suffix = 2
    while header.casefold() in keys:
        header = f"{name}_{suffix}"
        suffix += 1
    keys.add(header.casefold())
    return header


def _screen_suppliers(path: Path, output: Path | None, company_statuses: dict[tuple[str, ...], str],
                      letter_count: int, *, evidence=None) -> None:
    with closing(_csv_rows(path)) as rows:
        header_line, headers = next(rows, (1, []))
        keys = _checked_headers(path, header_line, headers)
        if "company" in keys:
            index = keys.index("company")
        else:
            aliases = [index for index, key in enumerate(keys)
                       if re.sub(r"[\s_-]+", " ", key) in SUPPLIER_ALIASES]
            if len(aliases) > 1:
                locations = ", ".join(f"column {index + 1} ({headers[index].strip()!r})" for index in aliases)
                raise ValueError(f"{path.name}: line {header_line}, {locations}: multiple supplier name columns. "
                                 "Rename the intended column to 'company'.")
            if not aliases:
                if len(headers) == 1 and (";" in headers[0] or "\t" in headers[0]):
                    raise ValueError(f"{path.name}: line {header_line}, column 1: expected a comma-separated header. "
                                     "Re-export the file as comma-delimited UTF-8 CSV.")
                raise ValueError(f"{path.name}: line {header_line}, column 'company': missing supplier name column. "
                                 "Use 'company', 'Company Name', 'Supplier Name', or 'Vendor Name'.")
            index = aliases[0]
        used_headers = set(keys)
        status_column = _unused_supplier_header("match", used_headers)
        evidence_columns = []
        if evidence is not None:
            evidence_columns = [
                _unused_supplier_header(name, used_headers)
                for name in ("Letter Company", "Letter Issue Date", "Warning Letter URL")
            ]
        output_headers = [*headers, status_column, *evidence_columns]
        screened = []
        matched = 0
        supplier_count = 0
        selected_header = headers[index].strip()
        for line, cells in rows:
            if not any(cell.strip() for cell in cells):
                continue
            _check_row(path, line, headers, cells)
            key = _supplier_key(csv_filter_text(cells[index]))
            if not key:
                raise ValueError(f"{path.name}: line {line}, column {selected_header!r}: enter a supplier name.")
            status = company_statuses.get(key, "no match")
            matched += status == "match"
            supplier_count += 1
            if evidence is None:
                screened.append((line, dict(zip(output_headers, [*cells, status]))))
            else:
                for entry in evidence.get(key, [(status, "", "", "")]):
                    screened.append((line, dict(zip(output_headers, [*cells, *entry]))))
    if output:
        _export_search(output, path, header_line, output_headers, screened, https_links=evidence_columns[-1:])
    else:
        _print_table((" ".join(selected_header.split()), status_column),
                     ((row[headers[index]], row[status_column]) for _, row in screened))
    print(f"Using supplier column {selected_header!r}.")
    print(f"Matched {matched} of {supplier_count} suppliers against {letter_count} letters.")


def search_letters(args: Namespace) -> int:
    if args.supplier_evidence and (not args.companies or not args.output):
        raise ValueError("--supplier-evidence requires both --companies and --output.")
    company, category = _normalized(args.company or ""), _normalized(args.category or "")
    company_words = " ".join(_company_words(company))
    citation = _citation(args.cfr, "--cfr") if args.cfr is not None else ""
    section, subsection, _ = citation.partition("(")
    start = _issue_date(args.start, "--start") if args.start is not None else None
    end = _issue_date(args.end, "--end") if args.end is not None else None
    if start and end and start > end:
        raise ValueError("--start must be on or before --end.")

    source = args.input or ARCHIVE_CSV
    if source.is_dir():
        source = pin_bundle(source) / "letters.csv"
    coverage = None
    if source.resolve() == ARCHIVE_CSV.resolve():
        coverage = json.loads(ARCHIVE_CSV.with_name("coverage.json").read_text(encoding="utf-8"))
    output = args.output
    if output:
        if output.suffix.casefold() not in (".csv", ".xlsx"):
            raise ValueError("--output must end in .csv or .xlsx.")
        if output.resolve() == source.resolve():
            raise ValueError("--output must differ from the input CSV.")
        if args.companies and output.resolve() == args.companies.resolve():
            raise ValueError("--output must differ from the supplier CSV.")

    matches = []
    candidates = []
    total = 0
    with closing(_csv_rows(source)) as rows:
        header_line, cells = next(rows, (1, []))
        headers, columns = _headers(source, header_line, cells)
        company_column, date_column, category_column, cfr_column = (columns[name] for name in REQUIRED_COLUMNS)
        for line, cells in rows:
            if not any(cell.strip() for cell in cells):
                continue
            total += 1
            where = f"{source.name}: line {line}, column"
            _check_row(source, line, headers, cells)
            row = dict(zip(headers, cells))
            raw_date = csv_filter_text(row[date_column]).strip()
            issued = _issue_date(raw_date, f"{where} {date_column!r}") if raw_date else None
            citations = [
                _citation(value, f"{where} {cfr_column!r}")
                for value in re.split(r"[|;]", csv_filter_text(row[cfr_column])) if value.strip()
            ]
            if company and company not in _normalized(csv_filter_text(row[company_column])):
                name_words = " ".join(_company_words(csv_filter_text(row[company_column])))
                if not company_words or f" {company_words} " not in f" {name_words} ":
                    continue
            if (
                (category and category != (_normalized(csv_filter_text(row[category_column])) or "unclassified"))
                or (start and (issued is None or issued < start))
                or (end and (issued is None or issued > end))
            ):
                continue
            if citation and not any(_matches_citation(value, citation) for value in citations):
                if subsection and section in citations and not any(value.startswith(section + "(") for value in citations):
                    candidates.append((line, row))
                continue
            matches.append((line, row))

    matched_count = len(matches)
    status_column = None
    if candidates and not args.companies:
        status_column = "cfr_match_status"
        index = 2
        while status_column in headers:
            status_column = f"cfr_match_status_{index}"
            index += 1
        headers.append(status_column)
        for _, row in matches:
            row[status_column] = "matched"
        for _, row in candidates:
            row[status_column] = "subsection unknown"
        matches.extend(candidates)
    if args.companies:
        company_statuses = {}
        evidence = defaultdict(list) if args.supplier_evidence else None
        for status, letter_rows in (("subsection unknown", candidates), ("match", matches)):
            for _, row in letter_rows:
                name = csv_filter_text(row[company_column])
                key = _supplier_key(name)
                company_statuses[key] = status
                if evidence is not None:
                    issue_date = csv_filter_text(row[date_column]).strip()
                    evidence[key].append((status, name, issue_date, row.get(columns.get("source_url", ""), "")))
        if evidence is not None:
            for entries in evidence.values():
                entries.sort(key=lambda entry: entry[2], reverse=True)
        _screen_suppliers(args.companies, output, company_statuses, total, evidence=evidence)
    else:
        matches.sort(key=lambda match: (csv_filter_text(match[1][date_column]).strip(), -match[0]), reverse=True)
        if output:
            https_links = (columns["source_url"],) if "source_url" in columns else ()
            _export_search(output, source, header_line, headers, matches, https_links=https_links)
        else:
            _table((row for _, row in matches), columns, status_column)
        print(f"Matched {matched_count} of {total} letters.")
    if candidates:
        unit = "candidate" if len(candidates) == 1 else "candidates"
        print(f"Subsection unknown for {citation} in {len(candidates)} section-level {unit}.", file=sys.stderr)
    if coverage is not None:
        print(f"Archive dates {coverage['start_date']} to {coverage['end_date']}. "
              f"{coverage['protected_rows']} recipients withheld. "
              f"{len(coverage['missing_body_ids'])} letters lack citation source text.")
    if output:
        print(f"Wrote {output}.")
    return 0
