import csv
from xml.etree import ElementTree
from zipfile import ZipFile

from docai.cli import main


def test_posted_workbook_wraps_long_fields_on_screen_and_on_paper(tmp_path):
    source = tmp_path / "posting-list.csv"
    output = tmp_path / "handoff.xlsx"
    company = "Example Calico Bridge Sterile Manufacturing and Distribution Laboratory"
    office = "Office of Pharmaceutical Quality Operations, Division of Regional Inspections"
    subject = "CGMP/Finished Pharmaceuticals / Sterile Vials / 1,250 units / Environmental Monitoring"
    url = "https://example.org/letters/example-calico-bridge-sterile-manufacturing-00019"
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows([
            ["Posted Date", "Letter Issue Date", "Company Name", "Issuing Office", "Subject", "Warning Letter URL"],
            ["2026-11-08", "2026-11-01", company, office, subject, url],
        ])
    assert main(["posted", "--input", str(source), "--start", "2026-11-01", "--end", "2026-11-30",
                 "--output", str(output)]) == 0

    with ZipFile(output) as workbook:
        sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
        styles = ElementTree.fromstring(workbook.read("xl/styles.xml"))
        workbook_xml = ElementTree.fromstring(workbook.read("xl/workbook.xml"))

    widths = {
        index: float(col.get("width"))
        for col in sheet.findall(".//{*}col")
        for index in range(int(col.get("min")), int(col.get("max")) + 1)
    }
    for index, minimum in [(3, 28), (4, 19), (5, 32)]:
        assert widths[index] >= minimum
    for column, text in (("C", company), ("D", office), ("E", subject)):
        cell = sheet.find(f".//{{*}}c[@r='{column}2']")
        assert cell.findtext("{*}is/{*}t") == text
        style = styles.find("{*}cellXfs")[int(cell.get("s"))]
        assert style.find("{*}alignment").get("wrapText") == "1"
    assert float(sheet.find(".//{*}row[@r='2']").get("ht")) >= 45
    print_setup = sheet.find("{*}pageSetup")
    assert print_setup.get("orientation") == "landscape"
    assert print_setup.get("fitToWidth", "1") == "1" and print_setup.get("fitToHeight") == "0"
    assert workbook_xml.find(".//{*}definedName[@name='_xlnm.Print_Titles']").text == "Letters!$1:$1"
