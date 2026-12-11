import json
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai import __version__
from docai.cli import main


HEADERS = [
    "Posted Date", "Letter Issue Date", "Company Name", "Issuing Office", "Subject",
    "Warning Letter URL", "Response Letter URL", "Closeout Letter URL", "Posting Lag (days)",
]


def save_page(path, rows):
    page = json.dumps({"recordsFiltered": len(rows), "data": rows}, ensure_ascii=False)
    path.write_text(page, encoding="utf-8-sig")


def handoff(output, *sources, options=()):
    inputs = [arg for source in sources for arg in ("--input", str(source))]
    return ["posted-list", *inputs, "--start", "2026-11-01", "--end", "2026-11-30",
            *options, "--output", str(output)]


def table_and_metadata(sheet):
    rows = sheet.findall(".//{*}sheetData/{*}row")
    header_index = next(
        index for index, row in enumerate(rows)
        if row.findtext("{*}c/{*}is/{*}t") == "Posted Date"
    )
    metadata = {}
    for row in rows[:header_index]:
        entries = [cell.text for cell in row.findall("{*}c/{*}is/{*}t")]
        if entries:
            label, value = entries
            assert label not in metadata
            metadata[label] = value
    return rows[header_index], rows[header_index + 1:], metadata


def cell(row, column):
    return row.find(f"{{*}}c[@r='{column}{row.attrib['r']}']")


def test_posted_list_makes_monthly_workbook_directly_from_saved_pages(tmp_path, capsys):
    recent, older = tmp_path / "nov-first.json", tmp_path / "nov-next.json"
    workbook = tmp_path / "qa-november.xlsx"
    latest_url = "https://example.org/letters/00917?view=qa&case=0917"
    earlier_url = "https://example.org/letters/00381"
    response_url = "https://www.fda.gov/media/00917/download"
    closeout_url = "https://example.org/closeouts/00381"
    company = "Example Élan & Reed Sterile Processing Lab"
    latest = ["11/30/2026", "2026-11-18",
              '<a href="https://example.org/letters/00917?view=qa&amp;case=0917">'
              'Example Élan &amp; Reed Sterile Processing Lab</a>',
              "CDER", "cgmp / Finished Pharmaceuticals (1,250 vials)",
              '<a href="/media/00917/download">Response</a>', "", ""]
    earlier = ['<time datetime="2026-11-01T00:00:00Z">Nov 1, 2026</time>', "10/29/2026",
               f'<a href="{earlier_url}">Example Moss Lab</a>', "CDER",
               "CGMP / Finished Pharmaceuticals", None, f'<a href="{closeout_url}">Closeout</a>', ""]
    save_page(recent, [
        ["2026-12-01", "", "", "", "", "", "", ""],
        latest,
        [None] * 8,
        ["November 18, 2026", "11/12/2026", '<a href="https://example.org/letters/00422">'
         'Example Quartz Lab</a>', "CDER", "CGMP / Active Pharmaceutical Ingredients", "", "", ""],
    ])
    save_page(older, [
        latest,
        earlier,
        ["2026-10-31", "", "", "", "", "", "", ""],
    ])

    before_import = datetime.now(timezone.utc).replace(microsecond=0)
    assert main(handoff(workbook, recent, older, options=(
        "--subject", "CGMP", "--subject", "Finished Pharmaceuticals", "--saved-at", "2026-12-01T10:15:00-08:00",
    ))) == 0
    after_import = datetime.now(timezone.utc)
    summary, destination = capsys.readouterr().out.splitlines()
    # Of six nonblank rows, two are outside November and one repeats a letter. One of the three unique
    # November letters has only the CGMP term, leaving the two boundary-date letters for handoff.
    assert summary == "Selected 2 of 3 letters posted from 2026-11-01 through 2026-11-30 (6 input rows across 2 files)."
    assert destination.startswith("Wrote ") and destination.endswith(".")
    assert Path(destination.removeprefix("Wrote ").removesuffix(".")) == workbook
    assert set(tmp_path.iterdir()) == {recent, older, workbook}

    with ZipFile(workbook) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        relationships = ElementTree.fromstring(book.read("xl/worksheets/_rels/sheet1.xml.rels"))
    header, table, metadata = table_and_metadata(sheet)
    assert [entry.text for entry in header.findall("{*}c/{*}is/{*}t")] == HEADERS
    newest, oldest = table
    assert cell(newest, "C").findtext("{*}is/{*}t") == company
    assert cell(newest, "E").findtext("{*}is/{*}t") == "cgmp / Finished Pharmaceuticals (1,250 vials)"
    assert cell(newest, "F").findtext("{*}is/{*}t") == latest_url
    assert cell(oldest, "F").findtext("{*}is/{*}t") == earlier_url
    assert cell(newest, "H") is None or not cell(newest, "H").findtext("{*}is/{*}t")
    assert cell(oldest, "G") is None or not cell(oldest, "G").findtext("{*}is/{*}t")
    assert {node.attrib["Target"] for node in relationships} == {latest_url, earlier_url, response_url, closeout_url}
    # Both numeric dates are at the window boundary. The shared month then gives a 29-day span.
    assert int(cell(newest, "A").findtext("{*}v")) - int(cell(oldest, "A").findtext("{*}v")) == 29
    # Nov 19-30 is 12 calendar days. Oct 30-31 and Nov 1 sum to 3 calendar days.
    assert [cell(row, "I").findtext("{*}v") for row in table] == ["12", "3"]
    assert metadata.pop("Posting window") == "2026-11-01 through 2026-11-30"
    assert metadata.pop("Subject must contain all") == "CGMP | Finished Pharmaceuticals"
    assert metadata.pop("Input files") == "nov-first.json, nov-next.json"
    assert metadata.pop("Saved at (UTC)") == "2026-12-01T18:15:00Z"
    imported = metadata.pop("Imported at (UTC)")
    assert imported.endswith("Z")
    assert before_import <= datetime.fromisoformat(imported) <= after_import
    assert metadata.pop("Row counts") == "6 input rows, 3 letters in window, 2 exported"
    assert metadata.pop("Workbench version") == __version__
    assert not metadata


@pytest.mark.parametrize("stamp", ["2026-12-01T10:15:00", "2026-12-01", "2026-13-01T10:15:00Z"])
def test_posted_list_rejects_an_invalid_saved_time(tmp_path, capsys, stamp):
    source = tmp_path / "november.json"
    workbook = tmp_path / "qa-november.xlsx"
    save_page(source, [])
    workbook.write_bytes(b"prior workbook")

    with pytest.raises(SystemExit) as stopped:
        main(handoff(workbook, source, options=("--saved-at", stamp)))

    assert stopped.value.code == 1
    error = capsys.readouterr().err
    assert "--saved-at" in error and "time zone" in error
    assert workbook.read_bytes() == b"prior workbook"


def test_posted_list_writes_a_handoff_when_no_letters_match(tmp_path):
    source = tmp_path / "november.json"
    workbook = tmp_path / "qa-november.xlsx"
    save_page(source, [["11/21/2026", "", '<a href="https://example.org/letters/00381">Example Moss Lab</a>',
                        "CDER", "Finished Pharmaceuticals", "", "", ""]])

    assert main(handoff(workbook, source, options=("--subject", "CGMP"))) == 0

    with ZipFile(workbook) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
    header, table, metadata = table_and_metadata(sheet)
    assert [entry.text for entry in header.findall("{*}c/{*}is/{*}t")] == HEADERS
    assert not table
    assert metadata["Saved at (UTC)"] == "Not supplied"
    assert metadata["Row counts"] == "1 input row, 1 letter in window, 0 exported"


def test_posted_list_can_keep_empty_follow_up_link_columns_in_workbook(tmp_path):
    source = tmp_path / "device-postings.json"
    default_workbook = tmp_path / "device-default.xlsx"
    fixed_workbook = tmp_path / "device-fixed.xlsx"
    letter = "https://example.org/letters/00381"
    save_page(source, [["11/21/2026", "11/18/2026", f'<a href="{letter}">Example Moss Device Lab</a>',
                        "CDRH", "Medical Device", "", "", ""]])

    assert main(handoff(default_workbook, source)) == 0
    with ZipFile(default_workbook) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
    header, _, _ = table_and_metadata(sheet)
    assert [entry.text for entry in header.findall("{*}c/{*}is/{*}t")] == HEADERS[:6] + HEADERS[8:]

    assert main(handoff(fixed_workbook, source, options=("--keep-link-columns",))) == 0
    with ZipFile(fixed_workbook) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        relationships = ElementTree.fromstring(book.read("xl/worksheets/_rels/sheet1.xml.rels"))
    header, (record,), _ = table_and_metadata(sheet)
    assert [entry.text for entry in header.findall("{*}c/{*}is/{*}t")] == HEADERS
    assert all(cell(record, column) is None or not cell(record, column).findtext("{*}is/{*}t")
               for column in ("G", "H"))
    assert [link.attrib["ref"] for link in sheet.findall(".//{*}hyperlink")] == [f"F{record.attrib['r']}"]
    assert [link.attrib["Target"] for link in relationships] == [letter]


def test_xlsx_limits_report_the_original_saved_page_and_keep_the_prior_report(tmp_path, capsys):
    first, second = tmp_path / "first.json", tmp_path / "second.json"
    workbook = tmp_path / "qa-november.xlsx"
    long_company = "Example Fen Lab " + "x" * 32768
    save_page(first, [["11/21/2026", "", '<a href="https://example.org/letters/00381">Example Moss Lab</a>',
                       "CDER", "Finished Pharmaceuticals", "", "", ""]])
    save_page(second, [[], ["11/22/2026", "", f'<a href="https://example.org/letters/00382">{long_company}</a>',
                            "CDER", "Finished Pharmaceuticals", "", "", ""]])
    workbook.write_bytes(b"prior workbook")

    with pytest.raises(SystemExit) as stopped:
        main(handoff(workbook, first, second))

    assert stopped.value.code == 1
    error = capsys.readouterr().err
    assert "second.json: data row 2, column 'Company Name'" in error
    assert "Shorten the input or export to CSV" in error
    assert workbook.read_bytes() == b"prior workbook"
