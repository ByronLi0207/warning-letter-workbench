import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai.cli import main


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LIST_URL = ("https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/"
            "compliance-actions-and-activities/warning-letters")


def capture(output, *pages, start="2026-11-01", end="2026-11-30"):
    inputs = [arg for path, offset in pages for arg in ("--input", str(path), "--offset", str(offset))]
    return ["posted-snapshot", *inputs, "--list-url", LIST_URL, "--start", start, "--end", end,
            "--saved-at", "2026-12-09T10:00:00-08:00", "--output", str(output)]


def save_page(path, posted_dates, total="1,250", filtered="1,250"):
    rows = [
        [posted, "10/13/2026", f'<a href="https://example.org/{path.stem}/{index}">Example QA Lab</a>',
         "CDER", "CGMP / Finished Pharmaceuticals, 1,250 vials", "", ""]
        for index, posted in enumerate(posted_dates, 1)
    ]
    path.write_text(json.dumps({"recordsTotal": total, "recordsFiltered": filtered, "data": rows}),
                    encoding="utf-8-sig")


def test_two_page_capture_feeds_monthly_qa_handoff(tmp_path, capsys):
    first = EXAMPLES / "fda-november-page-1-example.json"
    second = EXAMPLES / "fda-november-page-2-example.json"
    snapshot = tmp_path / "nov-snapshot.json"
    assert main(capture(snapshot, (first, 0), (second, 26), start="October 25, 2026")) == 0
    summary, destination = capsys.readouterr().out.splitlines()
    assert summary == ("Covered postings from 2026-10-25 through 2026-11-30 (52 raw rows across 2 pages). "
                       "Oldest posting: 2026-10-24. Reached the end of the list.")
    assert Path(destination.removeprefix("Wrote ").removesuffix(".")) == snapshot

    result = json.loads(snapshot.read_text(encoding="utf-8"))
    assert result["data"] == [
        row for source in (first, second) for row in json.loads(source.read_text(encoding="utf-8"))["data"]
    ]
    assert result["recordsFiltered"] == 52
    assert result["snapshot"]["saved_at"] == "2026-12-09T18:00:00Z"
    assert result["snapshot"]["page_offsets"] == [0, 26]
    assert result["snapshot"]["newest_posted_date"] == "2026-12-05"
    assert result["snapshot"]["oldest_posted_date"] == "2026-10-24"
    assert result["snapshot"]["source_url"] == LIST_URL

    output = tmp_path / "nov-qa.xlsx"
    assert main(["posted-list", "--input", str(snapshot), "--start", "2026-11-01", "--end", "2026-11-30",
                 "--subject", "CGMP", "--subject", "Finished Pharmaceuticals", "--output", str(output)]) == 0
    summary, destination = capsys.readouterr().out.splitlines()
    assert summary == "Selected 8 of 42 letters posted from 2026-11-01 through 2026-11-30 (52 input rows across 1 file)."
    assert Path(destination.removeprefix("Wrote ").removesuffix(".")) == output
    with ZipFile(output) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        links = ElementTree.fromstring(workbook.read("xl/worksheets/_rels/sheet1.xml.rels"))
    assert "2026-12-09T18:00:00Z" in [cell.text for cell in sheet.findall(".//{*}t")]
    # Hand count for the first match: Nov 30 minus Nov 18 is 12 calendar days.
    # The last match was issued Oct 27 and posted Nov 3: 4 October days plus 3 November days.
    table_rows = sheet.findall(".//{*}sheetData/{*}row")[-8:]
    assert table_rows[0].findall("{*}c")[-1].findtext("{*}v") == str(30 - 18)
    assert table_rows[-1].findall("{*}c")[-1].findtext("{*}v") == str((31 - 27) + 3)
    targets = {item.attrib["Target"] for item in links}
    assert "https://example.org/letters/930006" in targets
    assert "https://example.org/letters/930043" in targets


def test_oldest_must_pass_start_if_more_rows_exist(tmp_path, capsys):
    first = tmp_path / "first.json"
    next_page = tmp_path / "next.json"
    output = tmp_path / "snapshot.json"
    # The first date also checks the difference between FDA's display and UTC.
    save_page(first, ['<time datetime="2026-12-01T00:10:00Z">11/30/2026</time>', "11/1/2026"])
    with pytest.raises(SystemExit):
        main(capture(output, (first, 0)))
    assert "first.json: data row 2, column 'Posted Date'" in capsys.readouterr().err
    assert not output.exists()

    save_page(next_page, ["October 31, 2026"])
    assert main(capture(output, (first, 0), (next_page, 2))) == 0
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["recordsFiltered"] == 1250
    assert result["snapshot"]["newest_posted_date"] == "2026-11-30"
    assert result["snapshot"]["oldest_posted_date"] == "2026-10-31"
    assert result["snapshot"]["reached_end"] is False


@pytest.mark.parametrize(("offset", "dates", "total", "filtered", "message"), [
    (3, ["2026-10-31"], 5, 5, "'--offset': expected 2"),
    (1, ["2026-10-31"], 5, 5, "'--offset': expected 2"),
    (2, ["2026-11-03"], 5, 5, "'Posted Date': dates are out of order"),
    (2, ["2026-10-31"], 6, 6, "'recordsFiltered': the list count changed"),
    (2, ["2026-10-31"], 6, 5, "'recordsFiltered': the list is filtered"),
])
def test_bad_page_sequence_does_not_replace_a_snapshot(tmp_path, capsys, offset, dates, total, filtered, message):
    first = tmp_path / "first.json"
    save_page(first, ["2026-11-03", "2026-11-01"], total=5, filtered=5)
    second = tmp_path / "second.json"
    save_page(second, dates, total=total, filtered=filtered)
    output = tmp_path / "snapshot.json"
    output.write_text("prior snapshot", encoding="utf-8")
    with pytest.raises(SystemExit):
        main(capture(output, (first, 0), (second, offset)))
    error = capsys.readouterr().err
    assert "second.json:" in error
    assert message in error
    assert output.read_text(encoding="utf-8") == "prior snapshot"


def test_capture_rejects_a_page_saved_twice(tmp_path, capsys):
    page = tmp_path / "page.json"
    save_page(page, ["2026-10-31"])
    snapshot = tmp_path / "snapshot.json"
    with pytest.raises(SystemExit):
        main(capture(snapshot, (page, 0), (page, 1)))
    assert "page.json: data row 1, column 'Warning Letter URL': this letter appears more than once" in capsys.readouterr().err
    assert not snapshot.exists()


def test_exhausted_list_covers_dates_before_its_first_posting(tmp_path, capsys):
    page = tmp_path / "page.json"
    save_page(page, ["2026-11-30"], total=1, filtered=1)
    output = tmp_path / "snapshot.json"
    assert main(capture(output, (page, 0), end="2026-11-02")) == 0
    assert "Reached the end of the list." in capsys.readouterr().out

    report = tmp_path / "report.csv"
    with pytest.raises(SystemExit):
        main(["posted-list", "--input", str(output), "--start", "2026-11-01", "--end", "2026-11-03",
              "--output", str(report)])
    assert "snapshot.json: the requested dates fall outside its checked posting window" in capsys.readouterr().err
    assert not report.exists()


def test_readback_checks_coverage_fields_against_the_raw_rows(tmp_path, capsys):
    page = tmp_path / "page.json"
    save_page(page, ["2026-10-31"])
    snapshot = tmp_path / "snapshot.json"
    assert main(capture(snapshot, (page, 0))) == 0
    payload = json.loads(snapshot.read_text(encoding="utf-8"))
    payload["snapshot"]["oldest_posted_date"] = "2026-10-25"
    snapshot.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "report.csv"

    with pytest.raises(SystemExit):
        main(["posted-list", "--input", str(snapshot), "--start", "2026-11-01", "--end", "2026-11-30",
              "--output", str(output)])
    assert "snapshot.json: line 1, column 'snapshot': page counts or posting boundaries disagree" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize(("option", "value", "message"), [
    ("--list-url", "https://example.org/letters", "use the public FDA Warning Letters list address"),
    ("--saved-at", "2026-11-30T18:00:00", "timestamp with a time zone"),
    ("--saved-at", "2026-11-29T18:00:00Z", "the requested end is after the UTC save date"),
])
def test_capture_validates_source_and_time(tmp_path, capsys, option, value, message):
    page = tmp_path / "page.json"
    save_page(page, ["2026-10-31"])
    output = tmp_path / "snapshot.json"
    args = capture(output, (page, 0))
    args[args.index(option) + 1] = value
    with pytest.raises(SystemExit):
        main(args)
    assert message in capsys.readouterr().err
    assert not output.exists()
