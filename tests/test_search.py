import csv
import sqlite3
from contextlib import closing
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai.cli import main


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


def test_search_xlsx_preserves_ids_citations_and_formula_like_text(tmp_path):
    source = tmp_path / "letters.csv"
    source.write_text("id,company,letter_date,category,cfr\n0001,=A1,2026-01-01,Drugs,1271.10\n")
    destination = tmp_path / "screening.xlsx"

    assert main(["search", "--input", str(source), "--output", str(destination)]) == 0

    namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(destination) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        strings = ElementTree.fromstring(workbook.read("xl/sharedStrings.xml"))
    for address, expected in {"A2": "0001", "B2": "=A1", "E2": "1271.10"}.items():
        cell = sheet.find(f".//s:c[@r='{address}']", namespace)
        assert cell is not None
        assert cell.attrib["t"] == "s"
        assert cell.find("s:f", namespace) is None
        index = int(cell.findtext("s:v", namespaces=namespace))
        assert strings[index].findtext("s:t", namespaces=namespace) == expected


def test_search_csv_escapes_formula_like_text(tmp_path):
    source = tmp_path / "letters.csv"
    source.write_text("company,letter_date,category,cfr\n=A1,2026-01-01,Drugs,1271.10\n")
    destination = tmp_path / "screening.csv"

    assert main(["search", "--input", str(source), "--output", str(destination)]) == 0

    with destination.open(newline="") as handle:
        assert next(csv.DictReader(handle))["company"] == "'=A1"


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
