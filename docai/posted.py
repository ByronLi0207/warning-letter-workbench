"""Prepare a saved FDA list and make a weekly posting-date handoff."""

from __future__ import annotations

import re
import tempfile
from argparse import Namespace
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .export import _write_csv
from .search import _csv_rows, _issue_date, _normalized, _write_xlsx
from .source import ORIGIN, read_saved_archive_page, read_saved_archive_response


INPUT_COLUMNS = {
    "Posted Date": ("posting date",),
    "Letter Issue Date": ("letter date", "issue date"),
    "Company Name": ("company",),
    "Issuing Office": ("office",),
    "Subject": (),
    "Warning Letter URL": ("source url", "letter url", "original letter url"),
    "Response Letter URL": ("response letter", "response url"),
    "Closeout Letter URL": ("closeout letter", "closeout url"),
}
REQUIRED_COLUMNS = ("Posted Date", "Company Name", "Warning Letter URL")
OPTIONAL_LINK_COLUMNS = ("Response Letter URL", "Closeout Letter URL")
LINK_COLUMNS = ("Warning Letter URL", *OPTIONAL_LINK_COLUMNS)
DATE_COLUMNS = ("Posted Date", "Letter Issue Date")
EXACT_FIRST_COLUMNS = (*DATE_COLUMNS, "Issuing Office")
OUTPUT_COLUMNS = [
    *DATE_COLUMNS, "Company Name", "Issuing Office", "Subject", *LINK_COLUMNS, "Posting Lag (days)",
]
HEADER_NAMES = {
    name: label
    for label, aliases in INPUT_COLUMNS.items()
    for name in (label.casefold(), *(aliases if label not in EXACT_FIRST_COLUMNS else ()))
}
FALLBACK_HEADERS = {
    alias: label
    for label in EXACT_FIRST_COLUMNS
    for alias in INPUT_COLUMNS[label]
} | {
    "date posted": "Posted Date",
    "date issued": "Letter Issue Date",
    "warning letter link": "Warning Letter URL",
}


def _header_columns(source: Path, line: int, headers: list[str]) -> dict[str, int]:
    normalized_headers = [" ".join(_normalized(header).replace("_", " ").split()) for header in headers]
    header_names = HEADER_NAMES | {
        alias: label for alias, label in FALLBACK_HEADERS.items()
        if label.casefold() not in normalized_headers
    }
    columns = {}
    for index, name in enumerate(normalized_headers):
        label = header_names.get(name)
        if label is None:
            continue
        if label in columns:
            raise ValueError(f"{source.name}: line {line}, column {index + 1}: duplicate {label!r}. Keep one column.")
        columns[label] = index
    missing = [label for label in REQUIRED_COLUMNS if label not in columns]
    if len(missing) == 1:
        raise ValueError(f"{source.name}: line {line}, column {missing[0]!r}: required column is missing. "
                         "Rename the corresponding column or add it to the header.")
    if missing:
        names = ", ".join(repr(label) for label in missing)
        raise ValueError(f"{source.name}: line {line}: missing required columns {names}. "
                         "Rename the corresponding columns or add them to the header.")
    return columns


def _list_date(raw: str, where: str, *, allow_blank: bool = False, day_first: bool = False) -> date | None:
    if allow_blank and not raw:
        return None
    slash_date = "%d/%m/%Y" if day_first else "%m/%d/%Y"
    for pattern in ("%Y-%m-%d", slash_date, "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(raw, pattern).date()
        except ValueError:
            continue
    if day_first:
        raise ValueError(f"{where}: enter a valid date as YYYY-MM-DD, day/month/year, or an English month name "
                         "with day and year.")
    raise ValueError(f"{where}: enter a valid date as YYYY-MM-DD, U.S. month/day/year, or an English month name "
                     "with day and year. Convert day/month/year dates to YYYY-MM-DD before retrying.")


def _link(raw: str, where: str, *, allow_blank: bool = False) -> str:
    if allow_blank and not raw:
        return ""
    if raw.startswith("/") and not raw.startswith("//"):
        raw = ORIGIN + raw
    try:
        url = urlsplit(raw)
        if (url.scheme == "https" and url.hostname and url.username is None
                and not re.search(r"[\s\\\x00-\x1f]", raw)):
            return raw
    except ValueError:
        pass
    raise ValueError(f"{where}: Copy the link address from the FDA list. Use HTTPS or an FDA path starting with /.")


def _posting_window(args: Namespace, *, iso_only: bool = False) -> tuple[date, date]:
    parse_date = _issue_date if iso_only else _list_date
    start = parse_date(args.start.strip(), "--start")
    end = parse_date(args.end.strip(), "--end")
    if start > end:
        raise ValueError("--start must be on or before --end.")
    return start, end


def _subject_terms(subjects: list[str]) -> list[str]:
    terms = [term.strip() for term in subjects]
    if "" in terms:
        raise ValueError("--subject must contain text.")
    return terms


def _saved_timestamp(raw: str | None) -> str:
    if raw is None:
        return "Not supplied"
    try:
        value = datetime.fromisoformat(raw.strip())
        if value.utcoffset() is not None:
            return value.astimezone(UTC).isoformat().removesuffix("+00:00") + "Z"
    except (ValueError, OverflowError):
        pass
    raise ValueError("--saved-at must be an ISO 8601 timestamp with a time zone, such as 2026-12-09T18:00:00Z.")


def posted_letters(args: Namespace) -> int:
    start, end = _posting_window(args, iso_only=args.day_first)
    terms = _subject_terms(args.subject)
    subject_terms = [_normalized(term) for term in terms]
    office = args.office.strip() if args.office is not None else None
    if office == "":
        raise ValueError("--office must contain an issuing office name.")
    office_key = _normalized(office) if office is not None else None
    source, output = args.input, args.output
    suffix = output.suffix.casefold()
    if suffix not in (".csv", ".xlsx"):
        raise ValueError("--output must end in .csv or .xlsx.")
    fixed_columns = OPTIONAL_LINK_COLUMNS if args.keep_link_columns else ()
    if output.resolve() == source.resolve():
        raise ValueError("--output must differ from the input CSV.")

    matches = []
    total = 0
    in_window = 0
    with closing(_csv_rows(source)) as rows:
        header_line, headers = next(((line, cells) for line, cells in rows if any(cell.strip() for cell in cells)),
                                    (1, []))
        columns = _header_columns(source, header_line, headers)
        if office_key is not None and "Issuing Office" not in columns:
            raise ValueError(f"{source.name}: line {header_line}: --office requires an 'Issuing Office' or 'Office' column.")
        named_width = max(index for index, header in enumerate(headers, 1) if header.strip())
        for line, cells in rows:
            if not any(cell.strip() for cell in cells):
                continue
            total += 1
            where = f"{source.name}: line {line}, column"
            if len(cells) < named_width:
                missing = next(header.strip() for header in headers[len(cells):] if header.strip())
                raise ValueError(f"{where} {missing!r}: missing field. "
                                 "Keep the column separator for an empty value.")
            if len(cells) > len(headers):
                raise ValueError(f"{where} {len(headers) + 1}: unexpected field. Quote values containing commas.")
            row = {label: "" for label in INPUT_COLUMNS}
            row.update((label, cells[index].strip()) for label, index in columns.items())
            posted = _list_date(row["Posted Date"], f"{where} 'Posted Date'", day_first=args.day_first)
            if not start <= posted <= end:
                continue
            in_window += 1
            if office_key is not None and _normalized(row["Issuing Office"]) != office_key:
                continue
            subject = _normalized(row["Subject"])
            if not all(term in subject for term in subject_terms):
                continue
            issued = _list_date(row["Letter Issue Date"], f"{where} 'Letter Issue Date'",
                                allow_blank=True, day_first=args.day_first)
            row["Posted Date"] = posted.isoformat()
            row["Letter Issue Date"] = issued.isoformat() if issued else None
            row["Posting Lag (days)"] = (posted - issued).days if issued else None
            for label in LINK_COLUMNS:
                row[label] = _link(row[label], f"{where} {label!r}", allow_blank=label != "Warning Letter URL")
            matches.append((line, row))

    matches.sort(key=lambda match: match[1]["Posted Date"], reverse=True)
    output_columns = [label for label in OUTPUT_COLUMNS
                      if label in fixed_columns or not matches or any(row[label] not in (None, "") for _, row in matches)]
    matches = [(line, {label: row[label] for label in output_columns}) for line, row in matches]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-posted-", dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        if suffix == ".xlsx":
            notes = (
                ("Posting window", f"{start} through {end}"),
                ("Subject must contain all", " | ".join(terms) if terms else "No filter"),
            )
            if office is not None:
                notes += (("Issuing office", office),)
            if args.day_first:
                notes += (("CSV slash dates", "Day/month/year"),)
            _write_xlsx(staged, source, header_line, output_columns, matches,
                        links=LINK_COLUMNS, dates=DATE_COLUMNS, notes=notes, layout=True)
        else:
            _write_csv(staged, output_columns, (row.values() for _, row in matches), encoding="utf-8-sig")
        staged.replace(output)

    letter_noun = "letter" if in_window == 1 else "letters"
    input_noun = "row" if total == 1 else "rows"
    print(f"Selected {len(matches)} of {in_window} {letter_noun} posted from {start} through {end} "
          f"({total} input {input_noun}).")
    print(f"Wrote {output}.")
    return 0


def posted_list(args: Namespace) -> int:
    start, end = _posting_window(args)
    terms = _subject_terms(args.subject)
    subject_terms = [_normalized(term) for term in terms]
    sources, output = args.input, args.output
    suffix = output.suffix.casefold()
    if suffix not in (".csv", ".xlsx"):
        raise ValueError("--output must end in .csv or .xlsx.")
    fixed_columns = OPTIONAL_LINK_COLUMNS if args.keep_link_columns else ()
    if args.saved_at is not None and suffix != ".xlsx":
        raise ValueError("--saved-at requires XLSX output. Use --output with an .xlsx filename.")
    saved_at = _saved_timestamp(args.saved_at)
    if any(output.resolve() == source.resolve() for source in sources):
        raise ValueError("--output must differ from the input files.")

    imported_at = datetime.now(UTC).isoformat(timespec="seconds").removesuffix("+00:00") + "Z"
    capture_notes = ()
    by_url = {}
    total = 0
    for source in sources:
        response = read_saved_archive_response(source)
        if "snapshot" in response:
            from .posted_snapshot import read_posted_snapshot

            if len(sources) != 1:
                raise ValueError("Pass one checked snapshot by itself, or pass the original FDA list pages.")
            capture, rows = read_posted_snapshot(source, response)
            if start.isoformat() < capture["posting_start"] or end.isoformat() > capture["posting_end"]:
                raise ValueError(f"{source.name}: the requested dates fall outside its checked posting window "
                                 f"({capture['posting_start']} through {capture['posting_end']}). "
                                 "Use dates within that window or prepare a new snapshot.")
            if args.saved_at is not None and saved_at != capture["saved_at"]:
                raise ValueError(f"{source.name}: --saved-at differs from the snapshot save time. Omit --saved-at.")
            saved_at = capture["saved_at"]
            capture_notes = (("Saved FDA pages", str(capture["page_count"])),)
        else:
            rows = read_saved_archive_page(source, response)
        for line, row in rows:
            total += 1
            where = f"{source.name}: data row {line}, column"
            posted = _list_date(row["Posted Date"], f"{where} 'Posted Date'")
            if not start <= posted <= end:
                continue
            issued = _list_date(row["Letter Issue Date"], f"{where} 'Letter Issue Date'", allow_blank=True)
            row["Posted Date"] = posted.isoformat()
            row["Letter Issue Date"] = issued.isoformat() if issued else ""
            for label in LINK_COLUMNS:
                row[label] = _link(row[label], f"{where} {label!r}", allow_blank=label != "Warning Letter URL")
            key = row["Warning Letter URL"]
            if key in by_url and by_url[key][2] != row:
                raise ValueError(f"{where} 'Warning Letter URL': the saved pages disagree about this letter. "
                                 "Save the pages again from the same FDA list view.")
            by_url.setdefault(key, (source, line, row))

    matches = []
    for source, line, row in by_url.values():
        subject = _normalized(row["Subject"])
        if all(term in subject for term in subject_terms):
            matches.append((source, line, row))
    matches.sort(key=lambda match: match[2]["Posted Date"], reverse=True)
    window_noun = "letter" if len(by_url) == 1 else "letters"
    input_noun = "row" if total == 1 else "rows"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-posted-list-", dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        if suffix == ".xlsx":
            for _, _, row in matches:
                issued = row["Letter Issue Date"]
                row["Posting Lag (days)"] = (
                    (date.fromisoformat(row["Posted Date"]) - date.fromisoformat(issued)).days if issued else None
                )
            columns = [label for label in OUTPUT_COLUMNS
                       if label in fixed_columns or not matches
                       or any(row[label] not in (None, "") for _, _, row in matches)]
            workbook_rows = [(line, {label: row[label] for label in columns}) for _, line, row in matches]
            locations = {index: f"{source.name}: data row {line}"
                         for index, (source, line, _) in enumerate(matches)}
            preamble = (
                ("Posting window", f"{start} through {end}"),
                ("Subject must contain all", " | ".join(terms) if terms else "No filter"),
                ("Input files", ", ".join(source.name for source in sources)),
                ("Saved at (UTC)", saved_at),
                *capture_notes,
                ("Imported at (UTC)", imported_at),
                ("Row counts", f"{total} input {input_noun}, {len(by_url)} {window_noun} in window, "
                               f"{len(matches)} exported"),
                ("Workbench version", __version__),
            )
            _write_xlsx(staged, sources[0], 1, columns, workbook_rows, links=LINK_COLUMNS,
                        dates=DATE_COLUMNS, layout=True, preamble=preamble, locations=locations)
        else:
            columns = [label for label in INPUT_COLUMNS if label in REQUIRED_COLUMNS or label in fixed_columns
                       or not matches or any(row[label] for _, _, row in matches)]
            _write_csv(staged, columns, ([row[label] for label in columns] for _, _, row in matches),
                       encoding="utf-8-sig")
        staged.replace(output)

    if suffix == ".xlsx" or terms:
        summary = f"Selected {len(matches)} of {len(by_url)} {window_noun}"
    else:
        letter_noun = "letter" if len(matches) == 1 else "letters"
        summary = f"Saved {len(matches)} {letter_noun}"
    file_noun = "file" if len(sources) == 1 else "files"
    print(f"{summary} posted from {start} through {end} "
          f"({total} input {input_noun} across {len(sources)} {file_noun}).")
    print(f"Wrote {output}.")
    return 0
