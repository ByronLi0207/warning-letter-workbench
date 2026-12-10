"""Prepare a saved FDA list and make a weekly posting-date handoff."""

from __future__ import annotations

import re
import tempfile
from argparse import Namespace
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .export import _write_csv
from .search import _csv_rows, _normalized, _write_xlsx
from .source import ORIGIN, read_saved_archive_page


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
LINK_COLUMNS = ("Warning Letter URL", "Response Letter URL", "Closeout Letter URL")
DATE_COLUMNS = ("Posted Date", "Letter Issue Date")
OUTPUT_COLUMNS = [
    *DATE_COLUMNS, "Company Name", "Issuing Office", "Subject", *LINK_COLUMNS, "Posting Lag (days)",
]
HEADER_NAMES = {
    name: label
    for label, aliases in INPUT_COLUMNS.items()
    for name in (label.casefold(), *aliases)
}


def _header_columns(source: Path, line: int, headers: list[str]) -> dict[str, int]:
    columns = {}
    for index, header in enumerate(headers):
        name = " ".join(_normalized(header).replace("_", " ").split())
        label = HEADER_NAMES.get(name)
        if label is None:
            continue
        if label in columns:
            raise ValueError(f"{source.name}: line {line}, column {index + 1}: duplicate {label!r}. Keep one column.")
        columns[label] = index
    for label in REQUIRED_COLUMNS:
        if label not in columns:
            raise ValueError(f"{source.name}: line {line}, column {label!r}: required column is missing. "
                             "Add it to the header.")
    return columns


def _list_date(raw: str, where: str, *, allow_blank: bool = False) -> date | None:
    if allow_blank and not raw:
        return None
    for pattern in ("%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(raw, pattern).date()
        except ValueError:
            continue
    raise ValueError(f"{where}: enter a valid date as YYYY-MM-DD, M/D/YYYY, or an English month name with day and year.")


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


def posted_letters(args: Namespace) -> int:
    start = _list_date(args.start.strip(), "--start")
    end = _list_date(args.end.strip(), "--end")
    if start > end:
        raise ValueError("--start must be on or before --end.")
    terms = [term.strip() for term in args.subject]
    if "" in terms:
        raise ValueError("--subject must contain text.")
    subject_terms = [_normalized(term) for term in terms]
    source, output = args.input, args.output
    suffix = output.suffix.casefold()
    if suffix not in (".csv", ".xlsx"):
        raise ValueError("--output must end in .csv or .xlsx.")
    if output.resolve() == source.resolve():
        raise ValueError("--output must differ from the input CSV.")

    matches = []
    total = 0
    in_window = 0
    with closing(_csv_rows(source)) as rows:
        header_line, headers = next(rows, (1, []))
        columns = _header_columns(source, header_line, headers)
        for line, cells in rows:
            if not any(cell.strip() for cell in cells):
                continue
            total += 1
            where = f"{source.name}: line {line}, column"
            if len(cells) < len(headers):
                raise ValueError(f"{where} {headers[len(cells)].strip()!r}: missing field. "
                                 "Keep the column separator for an empty value.")
            if len(cells) > len(headers):
                raise ValueError(f"{where} {len(headers) + 1}: unexpected field. Quote values containing commas.")
            row = {label: "" for label in INPUT_COLUMNS}
            row.update((label, cells[index].strip()) for label, index in columns.items())
            posted = _list_date(row["Posted Date"], f"{where} 'Posted Date'")
            if not start <= posted <= end:
                continue
            in_window += 1
            subject = _normalized(row["Subject"])
            if not all(term in subject for term in subject_terms):
                continue
            issued = _list_date(row["Letter Issue Date"], f"{where} 'Letter Issue Date'", allow_blank=True)
            row["Posted Date"] = posted.isoformat()
            row["Letter Issue Date"] = issued.isoformat() if issued else None
            row["Posting Lag (days)"] = (posted - issued).days if issued else None
            for label in LINK_COLUMNS:
                row[label] = _link(row[label], f"{where} {label!r}", allow_blank=label != "Warning Letter URL")
            matches.append((line, row))

    matches.sort(key=lambda match: match[1]["Posted Date"], reverse=True)
    output_columns = [label for label in OUTPUT_COLUMNS
                      if not matches or any(row[label] not in (None, "") for _, row in matches)]
    matches = [(line, {label: row[label] for label in output_columns}) for line, row in matches]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-posted-", dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        if suffix == ".xlsx":
            notes = (
                ("Posting window", f"{start} through {end}"),
                ("Subject must contain all", " | ".join(terms) if terms else "No filter"),
            )
            _write_xlsx(staged, source, header_line, output_columns, matches,
                        links=LINK_COLUMNS, dates=DATE_COLUMNS, notes=notes)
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
    start = _list_date(args.start.strip(), "--start")
    end = _list_date(args.end.strip(), "--end")
    if start > end:
        raise ValueError("--start must be on or before --end.")
    sources, output = args.input, args.output
    if output.suffix.casefold() != ".csv":
        raise ValueError("--output must end in .csv.")
    if any(output.resolve() == source.resolve() for source in sources):
        raise ValueError("--output must differ from the input files.")

    by_url = {}
    total = 0
    for source in sources:
        for line, row in read_saved_archive_page(source):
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
            if key in by_url and by_url[key] != row:
                raise ValueError(f"{where} 'Warning Letter URL': the saved pages disagree about this letter. "
                                 "Save the pages again from the same FDA list view.")
            by_url[key] = row

    rows = sorted(by_url.values(), key=lambda row: row["Posted Date"], reverse=True)
    columns = [label for label in INPUT_COLUMNS
               if label in REQUIRED_COLUMNS or not rows or any(row[label] for row in rows)]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-posted-list-", dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        _write_csv(staged, columns, ([row[label] for label in columns] for row in rows), encoding="utf-8-sig")
        staged.replace(output)

    letter_noun = "letter" if len(rows) == 1 else "letters"
    input_noun = "row" if total == 1 else "rows"
    file_noun = "file" if len(sources) == 1 else "files"
    print(f"Saved {len(rows)} {letter_noun} posted from {start} through {end} "
          f"({total} input {input_noun} across {len(sources)} {file_noun}).")
    print(f"Wrote {output}.")
    return 0
