from docai.extract import extract


SOURCE = {
    "source_url": "https://www.fda.gov/example",
    "source_sha256": "a" * 64,
    "company": "Example Labs",
    "letter_date": "2025-01-15",
    "office": "Center for Drug Evaluation and Research (CDER)",
    "subject": "CGMP and Adulterated Drug Products",
    "paragraphs": ["Your drug products failed to meet 21 CFR 211.22 CGMP requirements."],
}


def test_theme_review_defaults_to_all_with_explicit_threshold_comparison():
    standard = extract(SOURCE)
    comparison = extract(SOURCE, review_all_topics=False)
    standard_theme = standard["fields"]["topics"]
    comparison_theme = comparison["fields"]["topics"]
    assert standard_theme["value"]
    assert standard_theme["confidence"] > 0.78
    assert standard_theme["review_required"] is True
    assert standard["fields"]["cfr"]["review_required"] is False
    assert comparison_theme == {**standard_theme, "review_required": False}
