import csv
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest

from docai.cli import main


def test_supplier_evidence_keeps_exact_vendor_rows_and_linked_letters(tmp_path, capsys):
    letters = tmp_path / "letters.csv"
    letters.write_text(
        "company,letter_date,category,cfr,source_url\n"
        "Reefline Seafoods LLC,2024-01-01,Food,123.6,https://example.org/old\n"
        "Reefline Seafoods LLC,2025-01-01,Food,123.6,https://example.org/first\n"
        "Reefline Seafoods Inc.,2025-01-02,Food,123.11,https://example.org/second\n"
        "Reefline Seafoods LLC,2025-01-03,Food,117,https://example.org/other-citation\n"
        "Reefline Seafoods Holdings,2025-01-04,Food,123,https://example.org/other-company\n",
        encoding="utf-8",
    )
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_text(
        "Supplier ID,Supplier Name,company\n"
        "0001,Store label,Reefline Seafoods\n"
        "0002,Reefline Seafoods,Shorebank Distribution\n",
        encoding="utf-8",
    )
    output = tmp_path / "handoff.csv"

    assert main([
        "search", "--input", str(letters), "--companies", str(suppliers), "--cfr", "123",
        "--start", "2025-01-01", "--supplier-evidence", "--output", str(output),
    ]) == 0

    captured = capsys.readouterr()
    assert "Matched 1 of 2 suppliers against 5 letters." in captured.out
    with output.open(encoding="utf-8", newline="") as handle:
        assert list(csv.reader(handle)) == [
            ["Supplier ID", "Supplier Name", "company", "match", "Letter Company", "Letter Issue Date",
             "Warning Letter URL"],
            ["0001", "Store label", "Reefline Seafoods", "match", "Reefline Seafoods Inc.", "2025-01-02",
             "https://example.org/second"],
            ["0001", "Store label", "Reefline Seafoods", "match", "Reefline Seafoods LLC", "2025-01-01",
             "https://example.org/first"],
            ["0002", "Reefline Seafoods", "Shorebank Distribution", "no match", "", "", ""],
        ]


def test_supplier_evidence_preserves_xlsx_cells_and_uncertain_evidence(tmp_path, capsys):
    letters = tmp_path / "letters.csv"
    letters.write_bytes(
        "\ufeffCompany Name,Issue Date,Product Category,CFR Citations,Source URL\r\n"
        "Cøast Supply LLC,2026-01-30,Food,123.6(a),https://example.org/confirmed\r\n"
        "Cøast Supply,2026-01-29,Food,123.6,\r\n"
        "Coast Supply,2026-01-29,Food,123.6(a),https://example.org/near-name\r\n".encode("utf-8")
    )
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_bytes(
        '\ufeffSupplier ID,Vendor Name,Match,Warning Letter URL,warning letter url_2,Annual Spend\r\n'
        '00042,Cøast Supply,Internal task,https://example.org/internal,Keep me,"1.234,50"\r\n'.encode("utf-8")
    )
    output = tmp_path / "handoff.xlsx"

    assert main([
        "search", "--input", str(letters), "--companies", str(suppliers), "--cfr", "123.6(a)",
        "--supplier-evidence", "--output", str(output),
    ]) == 0

    assert "Matched 1 of 1 suppliers against 3 letters." in capsys.readouterr().out
    with ZipFile(output) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        relationships = ElementTree.fromstring(workbook.read("xl/worksheets/_rels/sheet1.xml.rels"))
    cells = {cell.get("r"): cell for cell in sheet.findall(".//{*}c")}
    assert cells["A2"].get("t") == "inlineStr"
    assert "".join(cells["A2"].itertext()) == "00042"
    assert "".join(cells["D2"].itertext()) == "https://example.org/internal"
    assert "".join(cells["F2"].itertext()) == "1.234,50"
    assert "".join(cells["G1"].itertext()) == "match_2"
    assert "".join(cells["J1"].itertext()) == "Warning Letter URL_3"
    assert "".join(cells["G2"].itertext()) == "match"
    assert "".join(cells["G3"].itertext()) == "subsection unknown"
    assert [link.get("ref") for link in sheet.findall(".//{*}hyperlink")] == ["J2"]
    assert [link.get("Target") for link in relationships] == ["https://example.org/confirmed"]


def test_supplier_evidence_leaves_blank_exact_source_link_blank(tmp_path):
    letters = tmp_path / "letters.csv"
    letters.write_text(
        "company,letter_date,category,cfr,Source URL,source_url\n"
        "Narrows Foods,,Food,123,https://example.org/internal,\n",
        encoding="utf-8",
    )
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_text("Vendor Name\nNarrows Foods\n", encoding="utf-8")
    output = tmp_path / "handoff.csv"

    assert main([
        "search", "--input", str(letters), "--companies", str(suppliers),
        "--supplier-evidence", "--output", str(output),
    ]) == 0

    with output.open(encoding="utf-8", newline="") as handle:
        assert list(csv.DictReader(handle)) == [{
            "Vendor Name": "Narrows Foods", "match": "match", "Letter Company": "Narrows Foods",
            "Letter Issue Date": "", "Warning Letter URL": "",
        }]


@pytest.mark.parametrize("extra", [[], ["--output", "results.csv"]])
def test_supplier_evidence_needs_supplier_input_and_file_output(tmp_path, monkeypatch, capsys, extra):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as terminated:
        main(["search", "--supplier-evidence", *extra])

    assert terminated.value.code == 1
    assert "--supplier-evidence requires both --companies and --output." in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_supplier_evidence_reports_match_without_source_header(tmp_path, capsys):
    letters = tmp_path / "letters.csv"
    letters.write_text("company,letter_date,category,cfr\nTern Reach Foods,2025-02-01,Food,123\n", encoding="utf-8")
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_text("Vendor Name\nTern Reach Foods\n", encoding="utf-8")
    output = tmp_path / "handoff.csv"

    assert main([
        "search", "--input", str(letters), "--companies", str(suppliers),
        "--supplier-evidence", "--output", str(output),
    ]) == 0

    assert "Matched 1 of 1 suppliers against 1 letters." in capsys.readouterr().out
    with output.open(encoding="utf-8", newline="") as handle:
        assert next(csv.DictReader(handle))["Warning Letter URL"] == ""


def test_supplier_evidence_rejects_blank_exact_company_even_if_alias_matches(tmp_path, capsys):
    letters = tmp_path / "letters.csv"
    letters.write_text("company,letter_date,category,cfr\nTern Reach Foods,2025-02-01,Food,123\n", encoding="utf-8")
    suppliers = tmp_path / "suppliers.csv"
    suppliers.write_bytes(b"\xef\xbb\xbfVendor Name,company\r\nTern Reach Foods,\r\n")
    output = tmp_path / "handoff.csv"
    output.write_bytes(b"Prior handoff\n")

    with pytest.raises(SystemExit) as terminated:
        main([
            "search", "--input", str(letters), "--companies", str(suppliers),
            "--supplier-evidence", "--output", str(output),
        ])

    assert terminated.value.code == 1
    assert "suppliers.csv: line 2, column 'company': enter a supplier name." in capsys.readouterr().err
    assert output.read_bytes() == b"Prior handoff\n"
