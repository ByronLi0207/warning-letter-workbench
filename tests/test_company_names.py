import csv

import pytest

from docai.cli import main


LETTER_NAME = "\u0915\u093e\u092e\u093e"
DIFFERENT_NAME = "\u0915\u0942\u092e\u093e"


@pytest.fixture
def letters(tmp_path):
    source = tmp_path / "letters.csv"
    source.write_text(
        "company,letter_date,category,cfr\n"
        f'"{LETTER_NAME} Laboratories, Inc.",2025-10-02,Food,111.70\n',
        encoding="utf-8",
    )
    return ["search", "--input", str(source)]


def test_company_search_preserves_vowel_marks(letters, capsys):
    assert main([*letters, "--company", f"{DIFFERENT_NAME} Labs"]) == 0
    assert "Matched 0 of 1 letters." in capsys.readouterr().out
    assert main([*letters, "--company", f"{LETTER_NAME} Labs"]) == 0
    assert "Matched 1 of 1 letters." in capsys.readouterr().out


def test_supplier_screening_preserves_vowel_marks(letters, tmp_path):
    suppliers = tmp_path / "vendors.csv"
    suppliers.write_text(
        f"Vendor Name\n{DIFFERENT_NAME} Labs\n{LETTER_NAME} Labs\n",
        encoding="utf-8",
    )
    destination = tmp_path / "screened.csv"
    assert main([*letters, "--companies", str(suppliers), "--output", str(destination)]) == 0
    with destination.open(encoding="utf-8", newline="") as handle:
        assert list(csv.reader(handle)) == [
            ["Vendor Name", "match"],
            [f"{DIFFERENT_NAME} Labs", "no match"],
            [f"{LETTER_NAME} Labs", "match"],
        ]
