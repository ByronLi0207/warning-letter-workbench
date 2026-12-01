from eval.audit import format_audit


def test_audit_shows_unlabeled_source_paragraphs_and_marks_evidence():
    letter = {"paragraphs": ["The product was misbranded.", "FDA asks for a response."]}
    gold = {
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "digest",
        "fields": {
            "company": "Example firm",
            "letter_date": "2025-01-01",
            "office": "Example office",
            "category": "Food",
            "cfr": [],
            "topics": ["Misbranding or labeling"],
        },
        "evidence": {
            "company": "Archive company name",
            "letter_date": "Archive issue date",
            "office": "Archive issuing office",
            "category": [1],
            "cfr": {},
            "topics": {"Misbranding or labeling": [1]},
        },
        "annotation": {"human_verification": "pending", "notes": "Label note"},
    }

    display = format_audit(gold, letter)

    assert "https://www.fda.gov/example" in display
    assert "company = Example firm [Archive company name]" in display
    assert "cfr = none recorded" in display
    assert "[1] The product was misbranded." in display
    assert "Evidence for category, topic Misbranding or labeling" in display
    assert "[2] FDA asks for a response." in display
