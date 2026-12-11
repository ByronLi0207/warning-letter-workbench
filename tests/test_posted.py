import codecs
import csv
import os
import subprocess
import sys
from datetime import date
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai.cli import main
from docai.source import ORIGIN


HEADERS = (
    "Posted Date", "Letter Issue Date", "Company Name", "Issuing Office", "Subject",
    "Response Letter", "Closeout Letter", "Warning Letter URL",
)
OUTPUT_HEADERS = [
    "Posted Date", "Letter Issue Date", "Company Name", "Issuing Office", "Subject",
    "Warning Letter URL", "Response Letter URL", "Closeout Letter URL", "Posting Lag (days)",
]


def write_input(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerows(rows)


def command(source, output, *options):
    return ["posted", "--input", str(source), "--start", "2026-12-01", "--end", "2026-12-08",
            "--output", str(output), *options]


def test_posted_window_filters_by_posting_date_and_keeps_handoff_keys(tmp_path, capsys):
    source = tmp_path / "fda.csv"
    output = tmp_path / "handoff.csv"
    first = "https://example.org/warning-letters/0002?ref=qa#open"
    second = "https://example.org/warning-letters/0001"
    response = "https://example.org/responses/0002"
    closeout = "/media/0001/download"
    subject = "CGMP/Finished Pharmaceuticals"
    write_input(source, [
        [], [" posted  DATE ", " Letter Issue Date ", "Company_Name", *HEADERS[3:], "Excerpt"],
        [" 12/01/2026 ", "11/24/2026", "Example Ridge Lab", "CDER", subject, "", closeout, second, ""],
        ["2026-11-30", "2026-11-28", "Example Outside Lab", "CDER", subject, "", "",
         "https://example.org/warning-letters/0003", ""],
        ["", "", "", "", "", "", "", "", ""],
        ["Dec 8, 2026", "2026-12-03", "Example Aster Lab, QC", "CDER", "cgmp, Finished Pharmaceuticals",
         response, "", first, "1,250 vials"],
        ["2026-12-05", "", "Example River Lab", "CDER", "Finished Pharmaceuticals", "", "",
         "https://example.org/warning-letters/0004", ""],
        ["2026-12-09", "2026-12-01", "Example Late Lab", "CDER", subject, "", "",
         "https://example.org/warning-letters/0005", ""],
    ])

    assert main(command(source, output, "--subject", "CGMP", "--subject", "Finished Pharmaceuticals")) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Selected 2 of 3 letters posted from 2026-12-01 through 2026-12-08 (5 input rows).",
        f"Wrote {output}.",
    ]
    assert output.read_bytes().startswith(codecs.BOM_UTF8)
    with output.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        assert reader.fieldnames == OUTPUT_HEADERS
    assert [row["Warning Letter URL"] for row in rows] == [first, second]
    assert [row["Posted Date"] for row in rows] == ["2026-12-08", "2026-12-01"]
    assert [row["Letter Issue Date"] for row in rows] == ["2026-12-03", "2026-11-24"]
    # Dec 8 - Dec 3 is 5 days. Nov 25 through Dec 1 is 7 calendar days.
    assert [row["Posting Lag (days)"] for row in rows] == ["5", "7"]
    assert [row["Company Name"] for row in rows] == ["Example Aster Lab, QC", "Example Ridge Lab"]
    assert [row["Response Letter URL"] for row in rows] == [response, ""]
    assert [row["Closeout Letter URL"] for row in rows] == ["", ORIGIN + closeout]
    assert main(command(source, output)) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        all_rows = list(csv.DictReader(handle))
    assert len(all_rows) == 3
    assert all_rows[1]["Letter Issue Date"] == all_rows[1]["Posting Lag (days)"] == ""

    assert main(command(source, output, "--subject", "Unlisted subject")) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        assert list(csv.reader(handle)) == [OUTPUT_HEADERS]


def test_posted_csv_omits_empty_columns_and_preserves_zero_lag(tmp_path):
    source = tmp_path / "fda.csv"
    output = tmp_path / "handoff.csv"
    write_input(source, [HEADERS, ["2026-12-04", "2026-12-04", "Example Lab", "", "", "", "",
                                   "https://example.org/letter/001"]])

    assert main(command(source, output)) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        assert list(csv.reader(handle)) == [
            ["Posted Date", "Letter Issue Date", "Company Name", "Warning Letter URL", "Posting Lag (days)"],
            ["2026-12-04", "2026-12-04", "Example Lab", "https://example.org/letter/001", "0"],
        ]


def test_posted_filters_by_exact_issuing_office_and_records_the_scope(tmp_path, capsys):
    source = tmp_path / "office-monitoring.csv"
    output = tmp_path / "handoff.xlsx"
    office = "Center for Devices and Radiological Health"
    link = "https://example.org/letters/001"
    write_input(source, [
        ["Office", *HEADERS],
        ["Pacific Receiving", "2026-12-08", "2026-11-20", "Example Optics", office, "Laser Products", "", "", link],
        [office, "2026-12-07", "", "Example Lab", "CDER", "Medical Device", "", "", link + "-other"],
        [office, "2026-12-06", "", "Example Diagnostics", "", "Medical Device", "", "", link + "-blank"],
        [office, "2026-12-05", "", "Example Imaging", office + " Annex", "Medical Device", "", "", link + "-similar"],
    ])

    assert main(command(source, output, "--office", office.lower())) == 0
    assert "Selected 1 of 4 letters" in capsys.readouterr().out
    with ZipFile(output) as book:
        notes = ElementTree.fromstring(book.read("xl/worksheets/sheet2.xml"))
        relationships = ElementTree.fromstring(book.read("xl/worksheets/_rels/sheet1.xml.rels"))
    assert {"Issuing office", office.lower()} <= {cell.text for cell in notes.iter() if cell.text}
    assert [relation.get("Target") for relation in relationships] == [link]

    write_input(source, [
        [*HEADERS[:3], "Office", *HEADERS[4:]],
        ["2026-12-08", "", "Example Optics", office, "Laser Products", "", "", link],
    ])
    assert main(command(source, output, "--office", office, "--subject", "Laser")) == 0
    assert "Selected 1 of 1 letter" in capsys.readouterr().out
    assert main(command(source, output, "--office", office, "--subject", "Medical Device")) == 0
    assert "Selected 0 of 1 letter" in capsys.readouterr().out

    prior_report = output.read_bytes()
    write_input(source, [
        ["Posted Date", "Company Name", "Warning Letter URL"],
        ["2026-12-08", "Example Optics", link],
    ])
    with pytest.raises(SystemExit) as stopped:
        main(command(source, output, "--office", office))
    assert stopped.value.code == 1
    assert "--office requires an 'Issuing Office' or 'Office' column" in capsys.readouterr().err
    assert output.read_bytes() == prior_report


def test_posted_reads_uk_spreadsheet_dates_without_reformatting(tmp_path, capsys):
    source = tmp_path / "vet-postings.csv"
    output = tmp_path / "handoff.csv"
    link = "https://example.org/letters/952008"
    write_input(source, [
        HEADERS,
        ["09/12/2026", "04/12/2026", "Example Late Lab", "", "", "", "", link + "-late"],
        ["08/12/2026", "03/12/2026", "Example Animal Health", "", "", "", "", link],
        ["05/12/2026", "05/11/2026", "Example Pet Remedies", "", "", "", "", link + "-earlier"],
    ])

    assert main(command(source, output, "--day-first")) == 0
    assert "Selected 2 of 2 letters" in capsys.readouterr().out
    with output.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [(row["Posted Date"], row["Letter Issue Date"], row["Posting Lag (days)"]) for row in rows] == [
        ("2026-12-08", "2026-12-03", "5"),
        ("2026-12-05", "2026-11-05", "30"),
    ]


def test_day_first_uses_standard_date_columns_even_when_aliases_disagree(tmp_path):
    source = tmp_path / "uk.csv"
    output = tmp_path / "handoff.csv"
    write_input(source, [
        ["Posting Date", "Issue Date", "Warning Letter Link", *HEADERS],
        ["12/07/2026", "12/06/2026", "https://example.org/letter/other",
         "8/12/2026", "", "Example Vallée Vet", "CVM", "", "", "", "https://example.org/letter/007"],
    ])

    assert main(command(source, output, "--day-first")) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        [row] = csv.DictReader(handle)
    assert row == {
        "Posted Date": "2026-12-08",
        "Company Name": "Example Vallée Vet",
        "Issuing Office": "CVM",
        "Warning Letter URL": "https://example.org/letter/007",
    }


def test_day_first_keeps_text_dates_and_records_date_order_in_workbook(tmp_path):
    source = tmp_path / "uk.csv"
    output = tmp_path / "handoff.xlsx"
    write_input(source, [
        HEADERS,
        ["2026-12-08", "29/11/2026", "Example Animal Health", "", "", "", "", "https://example.org/letter/008"],
        ["December 7, 2026", "Dec 7, 2026", "Example Vet", "", "", "", "", "https://example.org/letter/007"],
    ])

    assert main(command(source, output, "--day-first")) == 0
    with ZipFile(output) as book:
        letters = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        notes = ElementTree.fromstring(book.read("xl/worksheets/sheet2.xml"))
    assert [letters.findtext(f".//{{*}}c[@r='E{row}']/{{*}}v") for row in (2, 3)] == ["9", "0"]
    assert {"CSV slash dates", "Day/month/year"} <= {cell.text for cell in notes.iter() if cell.text}


@pytest.mark.parametrize("bad_date", ["12/31/2026", "31/11/2026", "1.234,50"])
def test_day_first_rejects_invalid_issue_dates_without_replacing_output(tmp_path, capsys, bad_date):
    source = tmp_path / "uk.csv"
    output = tmp_path / "handoff.csv"
    output.write_bytes(b"previous report")
    write_input(source, [
        HEADERS,
        ["08/12/2026", bad_date, "Example Vet", "", "", "", "", "https://example.org/letter/008"],
    ])

    with pytest.raises(SystemExit) as stopped:
        main(command(source, output, "--day-first"))
    assert stopped.value.code == 1
    message = capsys.readouterr().err
    assert "line 2, column 'Letter Issue Date'" in message
    assert "day/month/year" in message
    assert output.read_bytes() == b"previous report"


def test_day_first_rejects_ambiguous_slash_dates_in_cli_window(tmp_path, capsys):
    source = tmp_path / "uk.csv"
    output = tmp_path / "handoff.csv"
    output.write_bytes(b"previous report")
    write_input(source, [
        HEADERS,
        ["08/12/2026", "", "Example Vet", "", "", "", "", "https://example.org/letter/008"],
    ])
    arguments = command(source, output, "--day-first")
    arguments[arguments.index("--start") + 1] = "02/12/2026"
    arguments[arguments.index("--end") + 1] = "08/12/2026"

    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code == 1
    assert "--start" in capsys.readouterr().err
    assert output.read_bytes() == b"previous report"


def test_day_first_unicode_handoff_path_on_ascii_console(tmp_path):
    source = tmp_path / "uk.csv"
    output = tmp_path / "synthèse.csv"
    write_input(source, [
        HEADERS,
        ["08/12/2026", "", "Example Vet", "", "", "", "", "https://example.org/letter/008"],
    ])

    result = subprocess.run([sys.executable, "-m", "docai.cli", *command(source, output, "--day-first")],
                            env={**os.environ, "PYTHONIOENCODING": "ascii"}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert r"synth\xe8se.csv" in result.stdout
    with output.open(encoding="utf-8-sig", newline="") as handle:
        [row] = csv.DictReader(handle)
    assert row["Posted Date"] == "2026-12-08"


@pytest.mark.parametrize(("index", "alias"), [
    (0, "Date Posted"),
    (1, "Date Issued"),
    (7, "Warning Letter Link"),
])
def test_posted_recognizes_tracker_headers(tmp_path, index, alias):
    source = tmp_path / "tracker.csv"
    output = tmp_path / "handoff.csv"
    headers = list(HEADERS)
    headers[index] = alias
    letter = "https://example.org/letter/001"
    write_input(source, [headers, ["2026-12-03", "2026-11-30", "Example Lab", "", "", "", "", letter]])

    assert main(command(source, output)) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        [row] = csv.DictReader(handle)
    assert row["Posted Date"] == "2026-12-03"
    assert row["Warning Letter URL"] == letter
    assert row["Letter Issue Date"] == "2026-11-30"
    assert row["Posting Lag (days)"] == "3"


@pytest.mark.parametrize(("label", "alias", "expected"), [
    ("Posted Date", "Date Posted", "2026-12-03"),
    ("Letter Issue Date", "Date Issued", "2026-11-30"),
    ("Warning Letter URL", "Warning Letter Link", "https://example.org/letter/001"),
])
@pytest.mark.parametrize("alias_first", [False, True])
def test_posted_prefers_standard_headers_to_tracker_aliases(tmp_path, label, alias, expected, alias_first):
    source = tmp_path / "tracker.csv"
    output = tmp_path / "handoff.csv"
    headers = list(HEADERS)
    cells = ["2026-12-03", "2026-11-30", "Example Lab", "", "", "", "", "https://example.org/letter/001"]
    position = 0 if alias_first else len(headers)
    headers.insert(position, alias)
    cells.insert(position, "see list")
    write_input(source, [headers, cells])

    assert main(command(source, output)) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        [row] = csv.DictReader(handle)
    assert row[label] == expected


def test_posted_ignores_leading_empty_spreadsheet_rows(tmp_path, capsys):
    source = tmp_path / "tracker.csv"
    output = tmp_path / "handoff.csv"
    write_input(source, [
        [""] * len(HEADERS), HEADERS,
        ["2026-12-03", "", "Example Lab", "", "", "", "", "https://example.org/letter/001"],
    ])

    assert main(command(source, output)) == 0
    assert "Selected 1 of 1 letter" in capsys.readouterr().out


def test_posted_accepts_omitted_unnamed_trailing_cells(tmp_path):
    source = tmp_path / "tracker.csv"
    output = tmp_path / "handoff.csv"
    letter = "https://example.org/letter/001"
    write_input(source, [
        [*HEADERS, "", ""],
        ["2026-12-03", "", "Example Lab", "", "", "", "", letter],
        ["2026-12-04", "", "Second Example Lab", "", "", "", "", letter + "2", "", ""],
    ])

    assert main(command(source, output)) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        assert [row["Warning Letter URL"] for row in csv.DictReader(handle)] == [letter + "2", letter]


def test_posted_lists_all_missing_required_headers(tmp_path, capsys):
    source = tmp_path / "tracker.csv"
    output = tmp_path / "handoff.csv"
    write_input(source, [["Date Published", "Organization", "Document Link"]])

    with pytest.raises(SystemExit) as terminated:
        main(command(source, output))

    assert terminated.value.code == 1
    error = capsys.readouterr().err
    assert "line 1: missing required columns 'Posted Date', 'Company Name', 'Warning Letter URL'" in error
    assert "Rename the corresponding columns" in error


def test_posted_workbook_has_links_typed_dates_and_notes(tmp_path, capsys):
    source = tmp_path / "fda.csv"
    output = tmp_path / "handoff.xlsx"
    letter = "https://example.org/letter/001"
    response = "https://example.org/response/001"
    closeout = "https://example.org/closeout/001"
    headers = ["posted_date", "letter_date", "company", "issuing_office", "subject", "response_letter",
               "closeout_letter", "source_url"]
    write_input(source, [
        headers,
        ["2026-12-02", "2026-12-02", "=1+1", "CDER", "Sample QA", response, closeout, letter],
        ["2026-12-01", "", "Example Lab", "CDER", "Sample QA", "", "", letter],
    ])
    assert main(command(source, output, "--subject", "Sample", "--subject", "QA")) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Selected 2 of 2 letters posted from 2026-12-01 through 2026-12-08 (2 input rows).",
        f"Wrote {output}.",
    ]
    with ZipFile(output) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        relationships = ElementTree.fromstring(workbook.read("xl/worksheets/_rels/sheet1.xml.rels"))
        styles = ElementTree.fromstring(workbook.read("xl/styles.xml"))
        notes = ElementTree.fromstring(workbook.read("xl/worksheets/sheet2.xml"))
    assert {node.attrib["Target"] for node in relationships} == {letter, response, closeout}
    assert [cell.text for cell in sheet.findall(".//{*}row[@r='1']/{*}c/{*}is/{*}t")] == OUTPUT_HEADERS
    assert not sheet.findall(".//{*}f")
    for position in ("A2", "B2"):
        cell = sheet.find(f".//{{*}}c[@r='{position}']")
        serial = (date(2026, 12, 2) - date(1899, 12, 30)).days
        assert int(cell.find("{*}v").text) == serial
        style = styles.find("{*}cellXfs")[int(cell.attrib["s"])]
        date_format = styles.find(f".//{{*}}numFmt[@numFmtId='{style.attrib['numFmtId']}']")
        assert date_format.attrib["formatCode"] == "yyyy-mm-dd"
    assert sheet.find(".//{*}c[@r='C2']/{*}is/{*}t").text == "=1+1"
    assert sheet.find(".//{*}c[@r='I2']/{*}v").text == "0"
    assert sheet.find(".//{*}c[@r='B3']") is None
    assert sheet.find(".//{*}c[@r='I3']") is None
    assert [cell.text for cell in notes.findall(".//{*}t")] == [
        "Posting window", "2026-12-01 through 2026-12-08",
        "Subject must contain all", "Sample | QA",
    ]


@pytest.mark.parametrize(("header", "row", "location", "repair"), [
    (HEADERS[:-1], None, "line 1, column 'Warning Letter URL'", "Rename the corresponding column"),
    ((*HEADERS, "source_url"), None, "line 1, column 9", "one column"),
    (HEADERS, ["02/30/2026", "", "Example Lab", "CDER", "QA", "", "", "https://example.org/1"],
     "line 3, column 'Posted Date'", "YYYY-MM-DD"),
    (HEADERS, ["2026-12-05", "27/11/2026", "Example Lab", "CDER", "QA", "", "", "https://example.org/1"],
     "line 3, column 'Letter Issue Date'", "Convert day/month/year dates to YYYY-MM-DD before retrying"),
    (HEADERS, ["2026-12-05", "", "Example Lab", "CDER", "QA", "", ""],
     "line 3, column 'Warning Letter URL'", "Keep the column separator"),
    ((*HEADERS, "", "Excerpt", ""), ["2026-12-05", "", "Example Lab", "CDER", "QA", "", "", "https://example.org/1"],
     "line 3, column 'Excerpt'", "Keep the column separator"),
    (HEADERS, ["2026-12-05", "", "Example Lab", "CDER", "QA", "12/08/2026", "", "https://example.org/1"],
     "line 3, column 'Response Letter URL'", "Copy the link address"),
    (HEADERS, ["2026-12-05", "", "Example Lab", "CDER", "QA", "", "", ""],
     "line 3, column 'Warning Letter URL'", "Copy the link address"),
])
def test_posted_reports_repairable_csv_locations(tmp_path, capsys, header, row, location, repair):
    source = tmp_path / "fda.csv"
    output = tmp_path / "handoff.csv"
    write_input(source, [header, [], row] if row else [header])
    output.write_text("prior report", encoding="utf-8")
    with pytest.raises(SystemExit) as terminated:
        main(command(source, output))
    assert terminated.value.code == 1
    error = capsys.readouterr().err
    assert f"fda.csv: {location}:" in error
    assert repair in error
    assert output.read_text(encoding="utf-8") == "prior report"

