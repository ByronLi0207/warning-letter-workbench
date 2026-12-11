import codecs
import csv
import json
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai.cli import main


def save_page(path, rows):
    path.write_text(json.dumps({"recordsFiltered": len(rows), "data": rows}), encoding="utf-8-sig")


def posted_list(output, *sources, start="2026-12-02", end="2026-12-08"):
    return ["posted-list", *[arg for source in sources for arg in ("--input", str(source))],
            "--start", start, "--end", end, "--output", str(output)]


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader), reader.fieldnames


def test_saved_list_uses_displayed_posted_date_at_window_end(tmp_path):
    page, entries = tmp_path / "list.json", tmp_path / "entries.csv"
    save_page(page, [[
        '<time datetime="2026-12-09T01:30:00Z">12/08/2026</time>',
        "2026-12-01", '<a href="https://example.org/letters/001">Example Lab</a>',
        "CDRH", "Medical Device", "", "",
    ]])

    assert main(posted_list(entries, page)) == 0
    rows, _ = read_csv(entries)
    assert [row["Posted Date"] for row in rows] == ["2026-12-08"]


def test_saved_pages_keep_links_and_produce_a_posted_workbook(tmp_path, capsys):
    first_page, second_page = tmp_path / "first.json", tmp_path / "second.json"
    entries = tmp_path / "entries.csv"
    workbook = tmp_path / "device.xlsx"
    original = "https://example.org/letters/010?case=001&view=full"
    response = "https://www.fda.gov/media/010/download?attachment"
    closeout = "https://example.org/closed/020"
    device = ["<time datetime='2026-12-08T00:00:00Z'>12/8/2026</time>", "10/27/2026",
              '<a href="https://example.org/letters/010?case=001&amp;view=full">Example Élan &amp; Lab, LLC</a>',
              "CDRH", "Medical Device / 1,250 units", '<a href="/media/010/download?attachment">12/9/2026</a>',
              None, "Unused excerpt"]
    boundary = ["Dec 2, 2026", "2026-11-30", '<a href="https://example.org/letters/020">Example Lower Lab</a>',
                "CDER", "Finished Pharmaceuticals", "", f'<a href="{closeout}">Closeout</a>', "Unused excerpt"]
    save_page(first_page, [boundary, ["2026-12-09", "", "", "", "", "", "", ""], []])
    save_page(second_page, [["2026-12-01", "", "", "", "", "", "", ""], device, boundary])

    assert main(posted_list(entries, first_page, second_page)) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Saved 2 letters posted from 2026-12-02 through 2026-12-08 (5 input rows across 2 files).",
        f"Wrote {entries}.",
    ]
    assert entries.read_bytes().startswith(codecs.BOM_UTF8)
    rows, headers = read_csv(entries)
    assert headers == ["Posted Date", "Letter Issue Date", "Company Name", "Issuing Office", "Subject",
                       "Warning Letter URL", "Response Letter URL", "Closeout Letter URL"]
    assert rows[0] == dict(zip(headers, ["2026-12-08", "2026-10-27", "Example Élan & Lab, LLC", "CDRH",
                                         "Medical Device / 1,250 units", original, response, ""]))
    assert rows[1]["Posted Date"] == "2026-12-02"
    assert rows[1]["Closeout Letter URL"] == closeout

    assert main(["posted", "--input", str(entries), "--start", "2026-12-02", "--end", "2026-12-08",
                 "--subject", "Medical Device", "--output", str(workbook)]) == 0
    with ZipFile(workbook) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        relationships = ElementTree.fromstring(book.read("xl/worksheets/_rels/sheet1.xml.rels"))
    assert len(sheet.findall(".//{*}row")) == 2
    assert [cell.text for cell in sheet.findall(".//{*}row[@r='1']/{*}c/{*}is/{*}t")] == [
        "Posted Date", "Letter Issue Date", "Company Name", "Issuing Office", "Subject",
        "Warning Letter URL", "Response Letter URL", "Posting Lag (days)",
    ]
    # Oct 28-31 (4), all of November (30) and Dec 1-8 (8) are 42 calendar days.
    assert sheet.find(".//{*}c[@r='H2']/{*}v").text == "42"
    assert {node.attrib["Target"] for node in relationships} == {original, response}


@pytest.mark.parametrize("day", ["2026-12-02", "2026-12-01"])
def test_saved_csv_is_reusable_when_columns_or_rows_are_empty(tmp_path, day):
    page, entries, handoff = [tmp_path / name for name in ("list.json", "entries.csv", "handoff.csv")]
    link = "https://example.org/letters/001"
    save_page(page, [[day, None, f'<a href="{link}">Example Lab</a>', "", " ", "", "", ""]])

    assert main(posted_list(entries, page)) == 0
    rows, headers = read_csv(entries)
    if day == "2026-12-02":
        assert headers == ["Posted Date", "Company Name", "Warning Letter URL"]
        assert rows == [{"Posted Date": day, "Company Name": "Example Lab", "Warning Letter URL": link}]
    else:
        assert not rows
        assert len(headers) == 8
    assert main(["posted", "--input", str(entries), "--start", "2026-12-02", "--end", "2026-12-08",
                 "--output", str(handoff)]) == 0
    result, _ = read_csv(handoff)
    assert result == rows


def test_keep_link_columns_preserves_blank_link_fields_across_csv_exports(tmp_path):
    page, entries, handoff = [tmp_path / name for name in ("list.json", "entries.csv", "handoff.csv")]
    link = "https://example.org/letters/001"
    save_page(page, [["2026-12-02", None, f'<a href="{link}">Example Élan Lab</a>', "", "", "", "", ""]])

    assert main(posted_list(entries, page) + ["--keep-link-columns"]) == 0
    base_headers = ["Posted Date", "Company Name", "Warning Letter URL"]
    expected_headers = base_headers + ["Response Letter URL", "Closeout Letter URL"]
    expected_rows = [dict(zip(expected_headers, ["2026-12-02", "Example Élan Lab", link, "", ""]))]
    assert entries.read_bytes().startswith(codecs.BOM_UTF8)
    assert read_csv(entries) == (expected_rows, expected_headers)

    command = ["posted", "--input", str(entries), "--start", "2026-12-02", "--end", "2026-12-08",
               "--output", str(handoff)]
    assert main(command + ["--keep-link-columns"]) == 0
    assert read_csv(handoff) == (expected_rows, expected_headers)
    assert main(command) == 0
    assert read_csv(handoff)[1] == base_headers


@pytest.mark.parametrize(("cells", "column", "help_text"), [
    (["2026-12-04", "", "Company"], "'Issuing Office'", "Save the FDA table response again"),
    (["13/4/2026", "", "", "", "", "", "", ""], "'Posted Date'", "enter a valid date"),
    (["2026-12-04", "", "Company", "", "", "", "", ""], "'Warning Letter URL'", "Copy the link address"),
    (["2026-12-04", "", '<a href="https://example.org/001">Example Lab</a>', "", "", "", 15, ""],
     "'Closeout Letter URL'", "Save the FDA table response again"),
])
def test_saved_list_errors_name_the_file_row_and_column(tmp_path, capsys, cells, column, help_text):
    page, entries = tmp_path / "list.json", tmp_path / "entries.csv"
    save_page(page, [[], cells])
    entries.write_text("prior export", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        main(posted_list(entries, page))
    assert stopped.value.code == 1
    error = capsys.readouterr().err
    assert f"list.json: data row 2, column {column}:" in error
    assert help_text in error
    assert entries.read_text(encoding="utf-8") == "prior export"


@pytest.mark.parametrize(("contents", "location"), [
    ('{\n  "data": [}', "line 2, column 12"),
    ('{"results": []}', "line 1, column 'data'"),
])
def test_wrong_json_points_to_the_saved_response(tmp_path, capsys, contents, location):
    page, entries = tmp_path / "list.json", tmp_path / "entries.csv"
    page.write_text(contents, encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        main(posted_list(entries, page))
    assert stopped.value.code == 1
    error = capsys.readouterr().err
    assert f"list.json: {location}:" in error
    assert "Save the FDA table response again" in error
    assert not entries.exists()


def test_saved_list_rejects_overlapping_pages_that_disagree(tmp_path, capsys):
    before, after = tmp_path / "before.json", tmp_path / "after.json"
    entries = tmp_path / "entries.csv"
    row = ["2026-12-08", "2026-12-01", '<a href="https://example.org/letter/1">Example Lab</a>',
           "CDRH", "Medical Device", "", "", ""]
    save_page(before, [row])
    row[6] = '<a href="https://example.org/closed/1">Closeout Letter</a>'
    save_page(after, [row])

    with pytest.raises(SystemExit) as stopped:
        main(posted_list(entries, before, after))
    assert stopped.value.code == 1
    error = capsys.readouterr().err
    assert "after.json: data row 1, column 'Warning Letter URL':" in error
    assert "Save the pages again from the same FDA list view" in error
    assert not entries.exists()
