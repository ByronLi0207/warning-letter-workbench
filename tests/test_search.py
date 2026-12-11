import csv
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai.cli import main


def test_search_screens_supplier_exports_without_manual_renaming(tmp_path, capsys):
    source = tmp_path / "letters.csv"
    source.write_text(
        "company,letter_date,category,cfr\n"
        "O’Dell Ingredients Inc.,2026-01-01,Food,111.70\n"
        '"North Reach Laboratories, Inc.",2026-01-01,Food,111.70\n'
        "Farnorth Reach Laboratories,2026-01-01,Food,111.70\n",
        encoding="utf-8",
    )
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_bytes(
        b"\xef\xbb\xbf Supplier ID,Supplier Name,Site\r\n"
        b"A-101,O'Dell Ingredients,Main\r\n"
        b"B-202,North-Reach Labs,Main\r\n"
        b"C-303,North Reach Labs Holdings,Main\r\n"
    )
    destination = tmp_path / "screened.csv"
    base = ["search", "--input", str(source)]
    assert main([*base, "--company", "O'Dell Ingredients"]) == 0
    assert "Matched 1 of 3 letters." in capsys.readouterr().out
    assert main([*base, "--company", "North-Reach Labs"]) == 0
    assert "Matched 1 of 3 letters." in capsys.readouterr().out
    assert main([*base, "--companies", str(suppliers), "--output", str(destination)]) == 0
    output = capsys.readouterr().out
    assert "Using supplier column 'Supplier Name'." in output
    assert "Matched 2 of 3 suppliers against 3 letters." in output
    with destination.open(newline="") as handle:
        assert list(csv.reader(handle)) == [
            [" Supplier ID", "Supplier Name", "Site", "match"],
            ["A-101", "O'Dell Ingredients", "Main", "match"],
            ["B-202", "North-Reach Labs", "Main", "match"],
            ["C-303", "North Reach Labs Holdings", "Main", "no match"],
        ]

    suppliers.write_text("Supplier Name,company,Vendor Name\nNorth Reach Labs,Unknown,O'Dell Ingredients\n")
    assert main([*base, "--companies", str(suppliers)]) == 0
    output = capsys.readouterr().out
    assert "Using supplier column 'company'." in output
    assert "Unknown  no match" in output

    suppliers.write_text("Supplier Name,Vendor Name\nNorth Reach Labs,Unknown\n")
    with pytest.raises(SystemExit) as terminated:
        main([*base, "--companies", str(suppliers)])
    assert terminated.value.code == 1
    assert "multiple supplier name columns" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("letter_company", "supplier_company"),
    [
        ("Alder Inlet Co., Ltd.", "Alder Inlet"),
        ("Cairn Reach L.L.C.", "Cairn Reach LLC"),
    ],
)
def test_supplier_screening_recognizes_legal_suffix_variants(tmp_path, capsys, letter_company, supplier_company):
    source = tmp_path / "letters.csv"
    with source.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows([
            ["company", "letter_date", "category", "cfr"],
            [letter_company, "2025-10-02", "Food", "111.70"],
        ])
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_text(
        f"Vendor Name\n{supplier_company}\n{supplier_company} Holdings\n", encoding="utf-8",
    )
    destination = tmp_path / "screened.csv"

    assert main(["search", "--input", str(source), "--companies", str(suppliers), "--output", str(destination)]) == 0
    assert "Matched 1 of 2 suppliers against 1 letters." in capsys.readouterr().out
    with destination.open(encoding="utf-8", newline="") as handle:
        assert [row["match"] for row in csv.DictReader(handle)] == ["match", "no match"]


@pytest.mark.parametrize(
    ("payload", "location", "repair"),
    [
        (
            b'\xef\xbb\xbf\r\nSupplier ID," VENDOR_name ",Supplier-Name,Site\r\nA-140,One,Two,Central\r\n',
            "line 2, column 2 ('VENDOR_name'), column 3 ('Supplier-Name')",
            "Rename the intended column to 'company'",
        ),
        (
            b"\xef\xbb\xbfSupplier ID;Supplier Name;Site\r\n00140;Alder Inlet;Central\r\n",
            "line 1, column 1",
            "Re-export the file as comma-delimited UTF-8 CSV",
        ),
    ],
)
def test_supplier_screening_header_errors_identify_columns(tmp_path, capsys, payload, location, repair):
    source = tmp_path / "letters.csv"
    source.write_text("company,letter_date,category,cfr\n", encoding="utf-8")
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_bytes(payload)

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source), "--companies", str(suppliers)])

    assert terminated.value.code == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert f"suppliers.csv: {location}:" in result.err
    assert repair in result.err


def test_supplier_screening_exports_unknown_subsections(tmp_path, capsys):
    source = tmp_path / "letters.csv"
    source.write_text(
        "company,letter_date,category,cfr\n"
        "Lumen Reach Supply,2025-10-02,Food,111.70\n"
        "Pine Harbor Supply,2025-10-03,Food,111.70\n"
        "Pine Harbor Supply,2025-10-05,Food,111.70(e)\n",
        encoding="utf-8",
    )
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_text(
        "Supplier\nLumen Reach Supply\nPine Harbor Supply\nUnknown Vendor\n",
        encoding="utf-8",
    )
    destination = tmp_path / "screened.csv"

    assert main([
        "search", "--input", str(source), "--companies", str(suppliers),
        "--cfr", "111.70(e)", "--output", str(destination),
    ]) == 0
    result = capsys.readouterr()
    assert "Matched 1 of 3 suppliers against 3 letters." in result.out
    assert "Subsection unknown for 111.70(e) in 2 section-level candidates." in result.err
    with destination.open(encoding="utf-8", newline="") as handle:
        assert [row["match"] for row in csv.DictReader(handle)] == ["subsection unknown", "match", "no match"]


def test_search_defaults_to_packaged_archive_and_finds_non_sample_citations(tmp_path, monkeypatch, capsys):
    root = Path(__file__).resolve().parents[1]
    sample = root / "docs" / "letters.csv"
    monkeypatch.chdir(tmp_path)
    query = ["search", "--start", "2025-01-01", "--end", "2025-12-31", "--cfr", "111"]
    assert main(query) == 0
    output = capsys.readouterr().out
    assert "Time Challenger Labs International" in output
    assert "of 1875 letters." in output
    assert "Archive dates 2023-12-01 to 2026-11-30." in output
    assert main([*query, "--input", str(sample)]) == 0
    assert "Matched 0 of 119 letters." in capsys.readouterr().out
    with (root / "data" / "source_population.jsonl").open(encoding="utf-8") as handle:
        frame = {(row["source_url"], row["letter_date"]) for row in map(json.loads, handle)}
    snapshot = root / "docai" / "archive"
    index = snapshot / "letters.csv"
    with index.open(encoding="utf-8", newline="") as handle:
        archive = [(row["source_url"], row["letter_date"]) for row in csv.DictReader(handle)]
    assert len(archive) == len(set(archive)) == len(frame) == 1875
    coverage = json.loads((snapshot / "coverage.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(index.read_bytes()).hexdigest() == coverage["index"]["sha256"]
    added = set(archive) - frame
    removed = frame - set(archive)
    assert len(added) == len(removed) == coverage["replaced_source_ids"]
    assert all(url.startswith("urn:docai:source:") for url, _ in added)
    assert sorted(day for _, day in added) == sorted(day for _, day in removed)


def test_search_exports_the_same_matches_as_an_independent_sqlite_query(tmp_path, capsys):
    source = tmp_path / "letters.csv"
    source.write_bytes(
        b"\xef\xbb\xbf ID ,Company,LETTER_DATE,Category,CfR,Source_URL\r\n"
        b'0001,"North Reach Labs, Inc.",2026-01-01,Drugs,"1,271.10",https://example.com/1\r\n'
        b"\r\n"
        b"0002,North Reach Distribution,2026-03-31,Drugs,1271.3 | 1271.10,https://example.com/2\r\n"
        b"0003,North Reach Pharmacy,2026-03-31,drugs,1271.10,https://example.com/3\r\n"
        b"0004,North Reach Holdings,2026-03-15,Drugs,1271.1,https://example.com/4\r\n"
        b"0005,North Reach Biologics,2026-03-15,Drugs and biologics,1271.10,https://example.com/5\r\n"
        b"0006,East Reach Supplies,2026-03-15,Drugs,1271.10,https://example.com/6\r\n"
        b"0007,North Reach Imports,2026-04-01,Drugs,1271.10,https://example.com/7\r\n"
        b"0008,North Reach Packaging,,Drugs,1271.10,https://example.com/8\r\n"
    )
    destination = tmp_path / "screening.csv"
    with source.open(encoding="utf-8-sig", newline="") as handle, closing(
        sqlite3.connect(":memory:")
    ) as database:
        source_rows = csv.reader(handle)
        next(source_rows)
        database.execute("CREATE TABLE letters (id, company, letter_date, category, cfr, source_url)")
        database.executemany("INSERT INTO letters VALUES (?, ?, ?, ?, ?, ?)", filter(None, source_rows))
        expected = database.execute(
            """
            SELECT id, cfr, source_url FROM letters
            WHERE company LIKE '%north reach%' AND category = 'Drugs' COLLATE NOCASE
              AND INSTR(' | ' || REPLACE(cfr, ',', '') || ' | ', ' | 1271.10 | ') > 0
              AND DATE(letter_date) BETWEEN '2026-01-01' AND '2026-03-31'
            ORDER BY letter_date DESC, rowid
            """
        ).fetchall()
        total = database.execute("SELECT COUNT(*) FROM letters").fetchone()[0]

    assert main([
        "search", "--input", str(source), "--company", "NORTH reach", "--category", "dRuGs",
        "--cfr", "21 CFR 1,271.10", "--start", "2026-01-01", "--end", "2026-03-31",
        "--output", str(destination),
    ]) == 0
    with destination.open(newline="") as handle:
        exported = csv.DictReader(handle)
        assert exported.fieldnames == ["id", "company", "letter_date", "category", "cfr", "source_url"]
        assert [(row["id"], row["cfr"], row["source_url"]) for row in exported] == expected
    assert capsys.readouterr().out.splitlines() == [
        f"Matched {len(expected)} of {total} letters.",
        f"Wrote {destination}.",
    ]


@pytest.mark.parametrize("managed", [False, True], ids=["static", "managed"])
def test_search_reads_bundles_and_matches_cfr_part_boundaries(tmp_path, capsys, managed):
    bundle = tmp_path / "bundle"
    source_dir = bundle
    if managed:
        state = bundle / ".docai-bundles"
        source_dir = state / "version-test"
        source_dir.mkdir(parents=True)
        (state / "current").symlink_to(source_dir.name, target_is_directory=True)
        (bundle / "letters.csv").write_text("stale alias\n")
    else:
        bundle.mkdir()
    (source_dir / "letters.csv").write_text(
        "company,letter_date,category,cfr\n"
        "Cedar Reach Labs,2026-02-01,Drugs,1271.10\n"
        "Harbor Reach Labs,2026-03-31,Drugs,1271\n"
        "Cove Reach Labs,2026-03-31,Drugs,12710.3\n"
    )

    assert main(["search", "--input", str(bundle), "--cfr", "21 CFR part 1271"]) == 0
    output = capsys.readouterr().out
    assert all(heading in output for heading in ("Issue date", "Company", "Category", "21 CFR"))
    assert output.index("Harbor Reach Labs") < output.index("Cedar Reach Labs")
    assert "Cove Reach Labs" not in output
    assert "Matched 2 of 3 letters." in output


def test_search_matches_cfr_subsections_without_matching_siblings(tmp_path, capsys):
    source = tmp_path / "supplier-review.csv"
    source.write_text(
        "company,letter_date,category,cfr,reference,review_owner\n"
        "Example Supply,2026-01-02,Food,21 CFR 111.70(e)|111.75(a)(1),R-01,Quality\n"
        "Example Trading,2026-01-01,Food,21 CFR 111.70(b)(1)|111.75,R-02,Procurement\n"
        "Example Farm,2026-01-03,Food,117.135,R-03,Operations\n"
    )
    destination = tmp_path / "matches.csv"

    assert main([
        "search", "--input", str(source), "--cfr", "21 CFR 111.70(e)", "--output", str(destination),
    ]) == 0
    with destination.open(newline="") as handle:
        assert [(row["reference"], row["review_owner"]) for row in csv.DictReader(handle)] == [("R-01", "Quality")]
    result = capsys.readouterr()
    assert "Matched 1 of 3 letters." in result.out
    assert result.err == ""

    assert main(["search", "--input", str(source), "--cfr", "111.70(b)"]) == 0
    result = capsys.readouterr()
    assert "Example Trading" in result.out
    assert "Example Supply" not in result.out


def test_search_lists_section_only_rows_as_subsection_candidates(tmp_path, capsys):
    source = tmp_path / "letters.csv"
    source.write_text(
        "company,letter_date,category,cfr\n"
        "Example Supply,2026-01-02,Food,111.70|111.75(a)(1)\n"
        "Example Farm,2026-01-03,Food,117.135\n"
    )

    assert main(["search", "--input", str(source), "--cfr", "21 C.F.R. § 111.70(e)"]) == 0
    result = capsys.readouterr()
    assert "Matched 0 of 2 letters." in result.out
    assert "Example Supply" in result.out and "subsection unknown" in result.out
    assert "Example Farm" not in result.out
    assert "Subsection unknown for 111.70(e) in 1 section-level candidate." in result.err


@pytest.mark.parametrize("suffix", [".csv", ".xlsx"])
def test_search_exports_section_candidates_alongside_confirmed_matches(tmp_path, capsys, suffix):
    source = tmp_path / "mixed.csv"
    source.write_text(
        "company,letter_date,category,cfr\n"
        "Supply West,2026-01-01,Food,111.70(b)(2)\n"
        "Supply North,2026-01-02,Food,111.70 | 111.75(a)\n"
        "Supply East,2026-01-03,Food,111.70(e)(1)\n"
        "Supply South,2026-01-04,Food,111.70 | 111.70(b)\n"
        "Cove Farms,2026-01-05,Food,111.70\n"
    )
    destination = tmp_path / f"matches{suffix}"

    assert main([
        "search", "--input", str(source), "--company", "Supply", "--cfr", "111.70(e)",
        "--output", str(destination),
    ]) == 0
    result = capsys.readouterr()
    assert "Matched 1 of 5 letters." in result.out
    assert "Subsection unknown for 111.70(e) in 1 section-level candidate." in result.err

    if suffix == ".csv":
        with destination.open(newline="") as handle:
            rows = list(csv.reader(handle))
    else:
        namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        with ZipFile(destination) as workbook:
            sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        rows = [[cell.findtext("s:is/s:t", namespaces=namespace) for cell in row]
                for row in sheet.findall("s:sheetData/s:row", namespace)]
    assert rows == [
        ["company", "letter_date", "category", "cfr", "cfr_match_status"],
        ["Supply East", "2026-01-03", "Food", "111.70(e)(1)", "matched"],
        ["Supply North", "2026-01-02", "Food", "111.70 | 111.75(a)", "subsection unknown"],
    ]


@pytest.mark.parametrize(
    ("payload", "location"),
    [
        (b"company,letter_date,category\r\n", "line 1, column 'cfr':"),
        (
            b'company,letter_date,category,cfr\r\n"Harbor\r\nLabs",2026-01-01,Drugs,1271.10\r\n'
            b"\r\nCove Labs,2026-02-01,Drugs\r\n",
            "line 5, column 'cfr':",
        ),
        (
            b'company,letter_date,category,cfr\r\nCove Labs,2026-01-01,Drugs,"12,71.10"\r\n',
            "line 2, column 'cfr':",
        ),
        (
            b"company,letter_date,category,cfr\r\nCove Labs,2026-02-30,Drugs,1271.10\r\n",
            "line 2, column 'letter_date':",
        ),
    ],
)
def test_search_reports_csv_line_and_column_without_replacing_export(tmp_path, capsys, payload, location):
    source = tmp_path / "letters.csv"
    source.write_bytes(payload)
    destination = tmp_path / "screening.csv"
    destination.write_bytes(b"previous export\n")

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source), "--output", str(destination)])

    assert terminated.value.code == 1
    assert f"docai: letters.csv: {location}" in capsys.readouterr().err
    assert destination.read_bytes() == b"previous export\n"


def test_search_reports_all_missing_required_columns(tmp_path, capsys):
    source = tmp_path / "supplier-review.csv"
    source.write_bytes(b"\xef\xbb\xbf\r\n Company ,Export Date,Reference\r\n")

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source)])

    assert terminated.value.code == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert result.err.splitlines() == [
        "docai: supplier-review.csv: line 2: missing required columns 'letter_date', 'category', 'cfr'. "
        "Rename the corresponding columns or add them to the comma-separated header."
    ]


@pytest.mark.parametrize(
    ("canonical", "alias"),
    [("company", "Company Name"), ("letter_date", "Issue Date"),
     ("category", "Product Category"), ("cfr", "CFR Citations")],
)
def test_search_accepts_report_header_aliases(tmp_path, capsys, canonical, alias):
    source = tmp_path / "supplier-index.csv"
    headers = ["company", "letter_date", "category", "cfr"]
    headers[headers.index(canonical)] = alias
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([*headers, "Audit Note"])
        writer.writerow(["Example Device, Ltd.", "2025-10-01", "Medical devices", "820.30(g)", ""])
        writer.writerow(["Example Supply", "2025-09-30", "Medical devices", "820.30(g)", "Earlier quarter"])

    assert main([
        "search", "--input", str(source), "--company", "Device", "--cfr", "820.30(g)",
        "--category", "Medical devices", "--start", "2025-10-01",
    ]) == 0
    result = capsys.readouterr()
    assert "Example Device, Ltd." in result.out
    assert "Example Supply" not in result.out
    assert "Matched 1 of 2 letters." in result.out


def test_search_xlsx_links_a_spaced_source_url_header(tmp_path):
    source = tmp_path / "supplier-index.csv"
    source.write_text(
        "company,letter_date,category,cfr,Source URL,Audit Note\n"
        "Example Device,2025-10-01,Medical devices,820.30(g),https://example.org/letters/1,Check evidence\n"
    )
    destination = tmp_path / "handoff.xlsx"

    assert main(["search", "--input", str(source), "--output", str(destination)]) == 0

    namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(destination) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        assert sheet.findtext(".//s:c[@r='E1']/s:is/s:t", namespaces=namespace) == "source url"
        assert sheet.findtext(".//s:c[@r='F2']/s:is/s:t", namespaces=namespace) == "Check evidence"
        links = sheet.findall(".//s:hyperlink", namespace)
        assert [link.get("ref") for link in links] == ["E2"]
        relationships = ElementTree.fromstring(workbook.read("xl/worksheets/_rels/sheet1.xml.rels"))
        assert [item.get("Target") for item in relationships] == ["https://example.org/letters/1"]


def test_search_xlsx_preserves_ids_citations_and_formula_like_text(tmp_path):
    source = tmp_path / "letters.csv"
    source.write_text("id,company,letter_date,category,cfr\n0001,=A1,2026-01-01,Drugs,1271.10\n")
    destination = tmp_path / "screening.xlsx"

    assert main(["search", "--input", str(source), "--output", str(destination)]) == 0

    namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(destination) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        assert "xl/sharedStrings.xml" not in workbook.namelist()
    for address, expected in {"A2": "0001", "B2": "=A1", "E2": "1271.10"}.items():
        cell = sheet.find(f".//s:c[@r='{address}']", namespace)
        assert cell is not None
        assert cell.attrib["t"] == "inlineStr"
        assert cell.find("s:f", namespace) is None
        assert cell.findtext("s:is/s:t", namespaces=namespace) == expected


def test_search_xlsx_links_https_sources_and_keeps_other_values_as_text(tmp_path):
    source = tmp_path / "notices.csv"
    link = "https://example.org/notices/001?ref=qa"
    sources = [
        link, "urn:docai:source:002", "file:///share/report.xlsx", "=A1",
        "https://[", "https://example.org/" + "x" * 2079,
    ]
    with source.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["company", "letter_date", "category", "cfr", "source_url", "reference"])
        for url in sources:
            writer.writerow(["Example Supply", "2025-10-02", "Refund", "", url, link])
    destination = tmp_path / "handoff.xlsx"

    assert main(["search", "--input", str(source), "--output", str(destination)]) == 0

    namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(destination) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        relationships = ElementTree.fromstring(workbook.read("xl/worksheets/_rels/sheet1.xml.rels"))

    hyperlinks = sheet.findall(".//s:hyperlink", namespace)
    assert [item.attrib["ref"] for item in hyperlinks] == ["E2"]
    relationship_id = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    assert [(item.attrib["Id"], item.attrib["Target"], item.attrib["TargetMode"]) for item in relationships] == [
        (hyperlinks[0].attrib[relationship_id], link, "External"),
    ]
    for row, url in enumerate(sources, 2):
        cell = sheet.find(f".//s:c[@r='E{row}']", namespace)
        assert cell.findtext("s:is/s:t", namespaces=namespace) == url
        assert cell.find("s:f", namespace) is None


def test_search_csv_escapes_formula_like_text(tmp_path):
    source = tmp_path / "letters.csv"
    source.write_text("company,letter_date,category,cfr\n=A1,2026-01-01,Drugs,1271.10\n")
    destination = tmp_path / "screening.csv"

    assert main(["search", "--input", str(source), "--output", str(destination)]) == 0

    with destination.open(newline="") as handle:
        assert next(csv.DictReader(handle))["company"] == "'=A1"


def test_search_csv_can_be_searched_again_by_category_after_export(tmp_path, capsys):
    source = tmp_path / "tabs.csv"
    source.write_text("company,letter_date,category,cfr\n\t=A1,2026-09-04,\tFood,117.135\n")
    destination = tmp_path / "pass.csv"

    assert main(["search", "--input", str(source), "--category", "Food", "--output", str(destination)]) == 0
    assert "Matched 1 of 1 letters." in capsys.readouterr().out
    with destination.open(newline="") as handle:
        row = next(csv.DictReader(handle))
        assert row["category"] == "'\tFood"
        assert row["company"] == "'\t=A1"
    assert main(["search", "--input", str(destination), "--category", "Food"]) == 0
    result = capsys.readouterr().out
    assert "Matched 1 of 1 letters." in result
    assert "' Food" not in result


@pytest.mark.parametrize(
    ("option", "repeated"),
    [
        ("--input", ["--input", "missing.csv"]),
        ("--company", ["--company=", "--company=Cove"]),
        ("--cfr", ["--cfr", "111.70", "--cf=117.135"]),
        ("--category", ["--category", "Drugs", "--category", "Food"]),
        ("--start", ["--start", "2026-01-01", "--start", "2026-02-01"]),
        ("--end", ["--end", "2026-01-31", "--end", "2026-02-28"]),
        ("--output", ["--out=second.csv"]),
    ],
)
def test_search_rejects_repeated_single_value_options(tmp_path, capsys, option, repeated, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "letters.csv"
    source.write_text("company,letter_date,category,cfr\nCove,2026-01-01,Food,117.135\n")
    destination = tmp_path / "matches.csv"
    destination.write_bytes(b"previous export\n")

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source), "--output", str(destination), *repeated])

    assert terminated.value.code == 2
    result = capsys.readouterr()
    assert f"argument {option}: can only be specified once" in result.err
    assert not result.out
    assert destination.read_bytes() == b"previous export\n"
    assert not (tmp_path / "second.csv").exists()


def test_search_cannot_replace_its_input_through_a_link(tmp_path):
    source = tmp_path / "letters.csv"
    contents = b"company,letter_date,category,cfr\nCove Labs,2026-01-01,Drugs,1271.10\n"
    source.write_bytes(contents)
    link = tmp_path / "alias.csv"
    link.symlink_to(source)

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source), "--output", str(link)])

    assert terminated.value.code == 1
    assert link.is_symlink()
    assert source.read_bytes() == contents


def test_search_skips_blank_spreadsheet_rows(tmp_path, capsys):
    source = tmp_path / "letters.csv"
    source.write_bytes(
        b"\xef\xbb\xbf COMPANY ,LETTER_DATE,Category,CfR,Review Notes\r\n"
        b'"Cedar Inlet Tissue, LLC",2026-11-01,Biologics,"1,271.10",\r\n'
        b"\r\n"
        b",, , ,\r\n"
        b"Cedar Inlet West,,,,Follow up\r\n"
    )
    destination = tmp_path / "matches.csv"

    assert main(["search", "--input", str(source), "--output", str(destination)]) == 0

    with destination.open(newline="") as handle:
        assert [(row["company"], row["review notes"]) for row in csv.DictReader(handle)] == [
            ("Cedar Inlet Tissue, LLC", ""),
            ("Cedar Inlet West", "Follow up"),
        ]
    assert "Matched 2 of 2 letters." in capsys.readouterr().out


def test_search_reads_semicolon_citations_in_qa_export(tmp_path, capsys):
    source = Path(__file__).resolve().parents[1] / "examples" / "supplement-qa-export.csv"
    destination = tmp_path / "specification-review.csv"

    assert main([
        "search", "--input", str(source), "--cfr", "21 CFR 111.70(e)",
        "--category", "Dietary supplements", "--start", "2026-12-02", "--end", "2026-12-08",
        "--output", str(destination),
    ]) == 0
    result = capsys.readouterr()
    assert "Matched 2 of 7 letters." in result.out
    assert "Subsection unknown for 111.70(e) in 1 section-level candidate." in result.err
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [(row["review id"], row["cfr_match_status"]) for row in rows] == [
        ("000401", "matched"), ("000402", "subsection unknown"), ("000407", "matched"),
    ]
    assert rows[0]["cfr citations"] == "21 CFR 111.70(e); 21 CFR 111.75(a)(1)"


@pytest.mark.parametrize(
    ("citation", "fallback", "expected"),
    [
        ("21 CFR \u00a7 \uff11\uff11\uff11.\uff17\uff10(e); ; | 21 CFR 111.75(a)(1)", "voice-note", 1),
        ("", "21 CFR 111.70(e); 21 CFR 111.75(a)(1)", 0),
    ],
)
def test_search_uses_exact_citation_cell_in_single_row_export(tmp_path, capsys, citation, fallback, expected):
    source = tmp_path / "one.csv"
    company = "Example C\u00f4tefen Nutrition"
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows([
            ["Review ID", "company", "letter_date", "category", "cfr", "CFR Citations"],
            ["000081", company, "2026-12-02", "Dietary supplements", citation, fallback],
        ])
    destination = tmp_path / "one-output.csv"

    assert main([
        "search", "--input", str(source), "--cfr", "111.70(e)", "--output", str(destination),
    ]) == 0
    assert f"Matched {expected} of 1 letters." in capsys.readouterr().out
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == expected
    if expected:
        assert rows[0]["review id"] == "000081"
        assert rows[0]["company"] == company
        assert rows[0]["cfr"] == citation


@pytest.mark.parametrize("invalid_citation", ["111,70(e)", "111.7 0(e)", "1 271.10"])
def test_search_rejects_invalid_numbers_inside_semicolon_citations(tmp_path, capsys, invalid_citation):
    source = tmp_path / "wrong-number.csv"
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows([
            ["company", "letter_date", "category", "cfr"],
            ["Example Alderfen Nutrition", "", "Dietary supplements", f"111.75(a)(1); {invalid_citation}"],
        ])
    destination = tmp_path / "existing.csv"
    destination.write_text("existing output\n", encoding="utf-8")

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source), "--cfr", "111.70(e)", "--output", str(destination)])
    assert terminated.value.code == 1
    result = capsys.readouterr()
    assert "wrong-number.csv: line 2, column 'cfr': expected a 21 CFR part or section" in result.err
    assert invalid_citation in result.err
    assert result.out == ""
    assert destination.read_text(encoding="utf-8") == "existing output\n"


def test_search_ignores_blank_citation_list_items_and_keeps_original_cell(tmp_path, capsys):
    source = tmp_path / "letters.csv"
    source.write_text(
        'company,letter_date,category,cfr\n'
        'Cedar Inlet Tissue,,Biologics,"21 CFR § 1,271.10(a) | | "\n'
    )
    destination = tmp_path / "matches.csv"

    assert main([
        "search", "--input", str(source), "--cfr", "1271.10", "--output", str(destination),
    ]) == 0

    with destination.open(newline="") as handle:
        assert next(csv.DictReader(handle))["cfr"] == "21 CFR § 1,271.10(a) | | "
    assert "Matched 1 of 1 letters." in capsys.readouterr().out


@pytest.mark.parametrize(
    ("record", "location", "repair"),
    [
        (
            b"Cedar\x96Inlet,2026-01-01,Drugs,1271.10\n",
            "line 3, column 1",
            "save the CSV as UTF-8",
        ),
        (
            b'"Cedar Inlet,2026-01-01,Drugs,1271.10\n',
            "line 3",
            "Check for unclosed quotes",
        ),
        (
            b"Cedar Inlet,2026-01-01,Drugs\n",
            "line 3, column 'cfr'",
            "Use an empty cell for a missing value",
        ),
        (
            b"Cedar Inlet,2025-10-02 00:00:00,Drugs,1271.10\n",
            "line 3, column 'letter_date'",
            "Remove the time and enter a calendar date as YYYY-MM-DD",
        ),
    ],
)
def test_search_input_error_names_the_record_and_suggests_a_repair(tmp_path, capsys, record, location, repair):
    source = tmp_path / "letters.csv"
    source.write_bytes(b"company,letter_date,category,cfr\n\n" + record)

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source)])

    assert terminated.value.code == 1
    error = capsys.readouterr().err
    assert f"letters.csv: {location}:" in error
    assert repair in error


def test_search_xlsx_limit_reports_the_source_line_after_sorting(tmp_path, capsys):
    source = tmp_path / "letters.csv"
    source.write_text(
        "company,letter_date,category,cfr,notes\n"
        f"Cedar Inlet Old,0001-01-01,Drugs,0,{'x' * 32768}\n"
        "\n"
        "Cedar Inlet New,9999-12-31,Drugs,1271.10,Follow up\n"
    )
    destination = tmp_path / "matches.xlsx"
    destination.write_bytes(b"previous export\n")

    with pytest.raises(SystemExit) as terminated:
        main(["search", "--input", str(source), "--output", str(destination)])

    assert terminated.value.code == 1
    error = capsys.readouterr().err
    assert "letters.csv: line 2, column 'notes':" in error
    assert "32,767" in error and "export to CSV" in error
    assert destination.read_bytes() == b"previous export\n"
