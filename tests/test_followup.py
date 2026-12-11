import csv
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai.cli import main


NEW_KEY = "https://example.org/letters/00123?case=00123&view=qa"
OLD_KEY = "https://example.org/letters/00124-long-warning-letter-address-for-qa-handoff"
OLDEST_KEY = "https://example.org/letters/00125"
REPLY = "https://example.org/responses/00124"
CLOSEOUT = "https://example.org/closeouts/00124"
OLDEST_CLOSEOUT = "https://example.org/closeouts/00125"


def _row(posted, key, *, subject="CGMP / Finished Pharmaceuticals", response="", closeout=""):
    return [posted, "", f'<a href="{key.replace("&", "&amp;")}">Example Fen QA Lab</a>', "CDER", subject,
            f'<a href="{response}">Response</a>' if response else "",
            f'<a href="{closeout}">Closeout</a>' if closeout else "", ""]


def _capture(path, rows, start, end, time):
    source = path.with_suffix(".page.json")
    source.write_text(json.dumps({"recordsFiltered": 20, "recordsTotal": 20, "data": rows}), encoding="utf-8")
    assert main(["posted-snapshot", "--input", str(source), "--offset", "0", "--start", start, "--end", end,
                 "--saved-at", time, "--output", str(path)]) == 0
    return path


@pytest.fixture
def comparison_inputs(tmp_path):
    previous = _capture(tmp_path / "previous.json", [
        _row("11/14/2026", OLD_KEY),
        _row("Nov 11, 2026", "https://example.org/letters/00126", response="https://example.org/responses/original"),
        _row("11/2/2026", OLDEST_KEY),
    ], "2026-11-03", "2026-11-25", "2026-11-25T12:00:00-08:00")
    current_rows = [
        _row("12/3/2026", "https://example.org/letters/outside"),
        _row("Nov 30, 2026", NEW_KEY, subject="CGMP / Finished Pharmaceuticals / New Batch",
             response="https://example.org/responses/00123"),
        _row("11/18/2026", "https://example.org/letters/other", subject="CGMP / Active Ingredients"),
        _row("2026-11-14", OLD_KEY, response=REPLY, closeout=CLOSEOUT),
        _row("11/11/2026", "https://example.org/letters/00126", response="https://example.org/responses/replacement"),
        _row("11/2/2026", OLDEST_KEY, closeout=OLDEST_CLOSEOUT),
        _row("11/2/2026", "https://example.org/letters/date-not-fully-covered"),
        _row("10/28/2026", "https://example.org/letters/before-window"),
    ]
    current = _capture(tmp_path / "current.json", current_rows, "2026-11-01", "2026-11-30", "2026-12-04T20:00:00Z")
    tracking = tmp_path / "tracking.csv"
    with tracking.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows([
            ["  WARNING Letter_URL  ", " Assigned   To ", " STATUS ", "Local ID"],
            [OLD_KEY, " QA Operations – Sterile ", "Review 1,250 vials", "0007"],
            [],
            ["", "", "", ""],
            [OLDEST_KEY, "QA Compliance", "Archive when confirmed", "0009"],
        ])
    return previous, current, tracking, current_rows


def _changes(output, previous, current, tracking, *, subject=("CGMP", "Finished Pharmaceuticals")):
    terms = [argument for term in subject for argument in ("--subject", term)]
    return ["posted-changes", "--previous", str(previous), "--current", str(current), "--tracking", str(tracking),
            *terms, "--output", str(output)]


def test_changes_join_by_original_url_and_keep_late_follow_up_on_old_dates(tmp_path, capsys, comparison_inputs):
    previous, current, tracking, _ = comparison_inputs
    output = tmp_path / "changes.csv"
    capsys.readouterr()
    assert main(_changes(output, previous, current, tracking)) == 0
    summary, skipped, destination = capsys.readouterr().out.splitlines()
    # By inspection of the two source tables: 00123 is absent from the prior list. 00124 gains two links,
    # 00125 gains one link, and replacing 00126's already present response does not add an event.
    assert summary == "Found 1 new letter, 1 new response, 2 new closeouts across 3 letters."
    assert skipped == "Skipped 1 letter without prior coverage."
    assert Path(destination.removeprefix("Wrote ").removesuffix(".")) == output
    assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    with output.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        assert next(reader) == ["Posted Date", "Company Name", "Change", "Warning Letter URL",
                                "Owner", "Disposition", "Response Letter URL", "Closeout Letter URL"]
        assert list(reader) == [
            ["2026-11-30", "Example Fen QA Lab", "New letter", NEW_KEY, "", "",
             "https://example.org/responses/00123", ""],
            ["2026-11-14", "Example Fen QA Lab", "New response, New closeout", OLD_KEY,
             "QA Operations – Sterile", "Review 1,250 vials", REPLY, CLOSEOUT],
            ["2026-11-02", "Example Fen QA Lab", "New closeout", OLDEST_KEY, "QA Compliance",
             "Archive when confirmed", "", OLDEST_CLOSEOUT],
        ]


def test_changes_can_export_only_cases_on_the_docket(tmp_path, capsys, comparison_inputs):
    previous, current, tracking, _ = comparison_inputs
    tracking.write_text(f"Warning Letter URL,Owner,Disposition,Case ID\n{OLD_KEY},Docket,Route response,000217\n",
                        encoding="utf-8")
    output = tmp_path / "docket.csv"
    capsys.readouterr()

    assert main([*_changes(output, previous, current, tracking), "--tracked-only"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Found 0 new letters, 1 new response, 1 new closeout across 1 letter."
    assert len(lines) == 2
    with output.open(encoding="utf-8-sig", newline="") as handle:
        [row] = csv.DictReader(handle)
    assert row["Case ID"] == "000217"
    assert row["Warning Letter URL"] == OLD_KEY
    assert (row["Response Letter URL"], row["Closeout Letter URL"]) == (REPLY, CLOSEOUT)


def test_tracked_only_uses_resolved_exact_url_when_alias_points_to_another_letter(
        tmp_path, capsys, comparison_inputs):
    previous, current, tracking, _ = comparison_inputs
    variant = OLD_KEY.replace("example.org", "Example.ORG") + "/"
    tracking.write_bytes((
        "Letter URL,Warning Letter URL,Assigned To,Owner,Status,Disposition,Case ID,Review Budget\r\n"
        f'{NEW_KEY},{variant},Intake,,Open,Révision,000217,"1.234,50"\r\n'
    ).encode("utf-8-sig"))
    output = tmp_path / "tracked.xlsx"
    capsys.readouterr()

    assert main([*_changes(output, previous, current, tracking), "--tracked-only"]) == 0
    stdout, stderr = capsys.readouterr()
    assert not stderr
    assert stdout.startswith("Found 0 new letters, 1 new response, 1 new closeout across 1 letter.")
    with ZipFile(output) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        links = ElementTree.fromstring(book.read("xl/worksheets/_rels/sheet1.xml.rels"))
    text = {cell.findtext("{*}is/{*}t") for cell in sheet.findall(".//{*}c") if cell.get("t") == "inlineStr"}
    assert {"Révision", "000217", "Tracking scope", "Matched cases only"} <= text
    assert not {"Owner", "Intake", "Open", "1.234,50"} & text
    assert {link.get("Target") for link in links} == {OLD_KEY, REPLY, CLOSEOUT}


def test_tracked_only_warns_and_exports_no_rows_for_unmatched_case(tmp_path, capsys, comparison_inputs):
    previous, current, tracking, _ = comparison_inputs
    tracking.write_text(f"Source URL,Assigned To,Status,Case ID\n{NEW_KEY.replace('view=qa', 'view=QA')},,,000217\n",
                        encoding="utf-8")
    output = tmp_path / "tracked.csv"
    capsys.readouterr()

    assert main([*_changes(output, previous, current, tracking), "--tracked-only"]) == 0
    stdout, stderr = capsys.readouterr()
    assert stdout.startswith("Found 0 new letters, 0 new responses, 0 new closeouts across 0 letters.")
    assert "1 tracking row without a match" in stderr
    with output.open(encoding="utf-8-sig", newline="") as handle:
        assert list(csv.reader(handle)) == [["Posted Date", "Company Name", "Change", "Warning Letter URL"]]


@pytest.mark.parametrize("alias_first", [True, False])
def test_changes_prefers_exact_tracking_headers(tmp_path, comparison_inputs, alias_first):
    previous, current, tracking, _ = comparison_inputs
    canonical = [
        ["Warning Letter URL", "Owner", "Disposition"],
        [OLD_KEY, "Device Quality", "Review response"],
        [OLDEST_KEY, "", ""],
    ]
    aliases = [
        ["Letter URL", "Source URL", "Assigned To", "Status"],
        ["https://example.org/cases/001045", "https://example.org/import/001045", "Intake Queue", "Open"],
        ["https://example.org/cases/001046", "https://example.org/import/001046", "Intake Queue", "Open"],
    ]
    with tracking.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows(alias + exact if alias_first else exact + alias
                                     for exact, alias in zip(canonical, aliases))
    output = tmp_path / "changes.csv"
    assert main(_changes(output, previous, current, tracking)) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        by_url = {row["Warning Letter URL"]: (row["Owner"], row["Disposition"]) for row in csv.DictReader(handle)}
    assert by_url[OLD_KEY] == ("Device Quality", "Review response")
    assert by_url[OLDEST_KEY] == ("", "")


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_changes_carries_case_id_as_text_in_handoff(tmp_path, comparison_inputs, extension):
    previous, current, tracking, _ = comparison_inputs
    tracking.write_text(f"Warning Letter URL,Owner,Disposition,Case ID\n{OLD_KEY},QA,Review,001045\n",
                        encoding="utf-8-sig")
    output = tmp_path / f"changes.{extension}"
    assert main(_changes(output, previous, current, tracking)) == 0
    if extension == "csv":
        with output.open(encoding="utf-8-sig", newline="") as handle:
            case_ids = {row["Warning Letter URL"]: row["Case ID"] for row in csv.DictReader(handle)}
        assert case_ids == {NEW_KEY: "", OLD_KEY: "001045", OLDEST_KEY: ""}
    else:
        with ZipFile(output) as book:
            sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        text_cells = {cell.findtext("{*}is/{*}t") for cell in sheet.findall(".//{*}c")
                      if cell.attrib.get("t") == "inlineStr"}
        assert {"Case ID", "001045"} <= text_cells


@pytest.mark.parametrize(("snapshot_url", "tracking_url"), [
    (OLD_KEY, OLD_KEY.replace("example.org", "Example.ORG")),
    (OLD_KEY, OLD_KEY + "/"),
    (NEW_KEY, NEW_KEY.replace("?", "/?")),
], ids=["host-case", "trailing-slash", "slash-before-query"])
def test_changes_matches_tracking_url_variants(tmp_path, capsys, comparison_inputs, snapshot_url, tracking_url):
    previous, current, tracking, _ = comparison_inputs
    tracking.write_text(f"Warning Letter URL,Owner,Disposition\n{tracking_url},QA,Review\n", encoding="utf-8-sig")
    output = tmp_path / "changes.csv"
    capsys.readouterr()
    assert main(_changes(output, previous, current, tracking)) == 0
    assert capsys.readouterr().err == ""
    with output.open(encoding="utf-8-sig", newline="") as handle:
        row = next(row for row in csv.DictReader(handle) if row["Warning Letter URL"] == snapshot_url)
    assert (row.get("Owner"), row.get("Disposition")) == ("QA", "Review")


def test_changes_reports_tracking_rows_missing_from_current_snapshot(tmp_path, capsys, comparison_inputs):
    previous, current, tracking, _ = comparison_inputs
    tracking.write_text("Warning Letter URL,Owner,Disposition\n"
                        "https://Example.org/letters/outside/,QA,Outside window\n"
                        "https://example.org/letters/other,QA,Other subject\n"
                        "https://example.org/letters/00126,QA,Unchanged\n"
                        f"{OLD_KEY.replace('/letters/', '/Letters/')},QA,Different path\n"
                        f"{NEW_KEY.replace('view=qa', 'view=QA')},QA,Different query\n",
                        encoding="utf-8-sig")
    output = tmp_path / "changes.csv"
    capsys.readouterr()
    assert main(_changes(output, previous, current, tracking)) == 0
    warning = capsys.readouterr().err
    assert "tracking.csv: 2 tracking rows without a match in current.json" in warning
    assert "lines 5, 6, column 'Warning Letter URL'" in warning
    assert "Copy the exact URL" in warning
    with output.open(encoding="utf-8-sig", newline="") as handle:
        assert "Owner" not in next(csv.reader(handle))


def test_changes_prefers_matching_path_when_both_slash_forms_are_present(tmp_path, comparison_inputs):
    previous, _, tracking, current_rows = comparison_inputs
    current_rows.insert(4, _row("11/14/2026", OLD_KEY + "/"))
    current = _capture(tmp_path / "current-with-both-paths.json", current_rows, "2026-11-01", "2026-11-30",
                       "2026-12-04T20:00:00Z")
    tracking.write_text(f"Warning Letter URL,Owner,Disposition\n{OLD_KEY.replace('example.org', 'Example.org')},QA,Review\n"
                        f"{OLD_KEY}/,Operations,Archive\n", encoding="utf-8-sig")
    output = tmp_path / "changes.csv"
    assert main(_changes(output, previous, current, tracking)) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        owners = {row["Warning Letter URL"]: row["Owner"] for row in csv.DictReader(handle)}
    assert owners[OLD_KEY] == "QA"
    assert owners[OLD_KEY + "/"] == "Operations"


def test_changes_workbook_has_clickable_short_links_and_includes_earlier_changes(tmp_path, comparison_inputs):
    previous, _, tracking, current_rows = comparison_inputs
    current = _capture(tmp_path / "current-short-window.json", current_rows, "2026-11-15", "2026-11-30",
                       "2026-12-04T20:00:00Z")
    output = tmp_path / "changes.xlsx"
    assert main(_changes(output, previous, current, tracking)) == 0
    with ZipFile(output) as book:
        sheet = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        relationships = ElementTree.fromstring(book.read("xl/worksheets/_rels/sheet1.xml.rels"))
    rows = sheet.findall(".//{*}sheetData/{*}row")
    text_rows = [[part.text for part in row.findall("{*}c/{*}is/{*}t")] for row in rows]
    assert ["New letters posted", "2026-11-15 through 2026-11-30"] in text_rows
    assert ["Previous snapshot", "previous.json | 2026-11-25T20:00:00Z | After 2026-11-02"] in text_rows
    assert ["Tracking file", "tracking.csv"] in text_rows
    assert ["Example Fen QA Lab", "New response, New closeout", "Letter", "QA Operations – Sterile", "Review 1,250 vials",
            "Response", "Closeout"] in text_rows
    assert {node.attrib["Target"] for node in relationships} == {
        NEW_KEY, OLD_KEY, OLDEST_KEY, "https://example.org/responses/00123", REPLY, CLOSEOUT, OLDEST_CLOSEOUT,
    }
    data_rows = [row for row in rows if row.find("{*}c/{*}v") is not None]
    # November 14 precedes November 30 by 16 calendar days and follows November 2 by 12.
    dates = [int(row.findtext("{*}c/{*}v")) for row in data_rows]
    assert [dates[0] - dates[1], dates[1] - dates[2]] == [16, 12]


@pytest.mark.parametrize(("subject", "extra_header"), [("No matching subject", []), ("New Batch", ["Response Letter URL"])])
def test_changes_omits_empty_optional_columns(tmp_path, comparison_inputs, subject, extra_header):
    previous, current, tracking, _ = comparison_inputs
    output = tmp_path / "changes.csv"
    assert main(_changes(output, previous, current, tracking, subject=(subject,))) == 0
    with output.open(encoding="utf-8-sig", newline="") as handle:
        assert next(csv.reader(handle)) == ["Posted Date", "Company Name", "Change", "Warning Letter URL", *extra_header]


@pytest.mark.parametrize(("data", "message"), [
    ("Warning Letter URL,Owner\n", "line 1, column 'Disposition': required column is missing"),
    ("Warning Letter URL,Owner,Disposition,Owner\n", "line 1, column 4: duplicate 'Owner'"),
    ("Letter URL,Owner,Disposition,Source URL\n", "line 1, column 4: duplicate 'Warning Letter URL'"),
    (f"Warning Letter URL,Owner,Disposition\n{OLD_KEY},QA\n", "line 2, column 'Disposition': missing field"),
    (f"Warning Letter URL,Owner,Disposition\n{OLD_KEY},QA,Review\n{OLD_KEY},Operations,Archive\n",
     "line 3, column 'Warning Letter URL': duplicate letter from line 2"),
    (f"Warning Letter URL,Owner,Disposition\n{OLD_KEY},QA,Review\n{OLD_KEY}/,Operations,Archive\n",
     "line 3, column 'Warning Letter URL': duplicate letter from line 2"),
])
def test_changes_reports_bad_tracking_rows_without_replacing_output(tmp_path, capsys, comparison_inputs, data, message):
    previous, current, tracking, _ = comparison_inputs
    tracking.write_text(data, encoding="utf-8-sig")
    output = tmp_path / "changes.csv"
    output.write_bytes(b"existing output")
    with pytest.raises(SystemExit) as stopped:
        main(_changes(output, previous, current, tracking))
    assert stopped.value.code == 1
    assert f"tracking.csv: {message}" in capsys.readouterr().err
    assert output.read_bytes() == b"existing output"


def test_changes_rejects_swapped_snapshots(tmp_path, capsys, comparison_inputs):
    previous, current, tracking, _ = comparison_inputs
    output = tmp_path / "changes.csv"
    with pytest.raises(SystemExit) as stopped:
        main(_changes(output, current, previous, tracking))
    assert stopped.value.code == 1
    assert "use a --current snapshot saved after --previous" in capsys.readouterr().err
    assert not output.exists()
