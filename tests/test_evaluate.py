from copy import deepcopy

import pytest

from docai.evaluate import evaluate, format_metrics
from docai.extract import extract


def prediction(source_url):
    return extract({
        "source_url": source_url,
        "source_sha256": "0" * 64,
        "company": "Example Labs",
        "letter_date": "2025-02-11",
        "office": "CDER",
        "subject": "Finished Pharmaceuticals",
        "paragraphs": ["The 21 CFR 211.22 regulations apply to your drug products."],
    })


def test_metrics_count_errors_and_review_without_empty_set_credit():
    first = prediction("https://www.fda.gov/example-one")
    second = prediction("https://www.fda.gov/example-two")
    first["fields"]["cfr"].update(value=["211.22", "211.10"], review_required=True)
    second["fields"]["cfr"].update(value=[], review_required=True)
    gold = []
    for item, citations in ((first, ["211.22", "211.25"]), (second, [])):
        fields = {name: deepcopy(field["value"]) for name, field in item["fields"].items()}
        fields["cfr"] = citations
        gold.append({"source_url": item["source_url"], "fields": fields})
    result = evaluate([first, second], gold)
    assert result["letters"] == 2
    cfr = result["fields"]["cfr"]
    assert (cfr["tp"], cfr["fp"], cfr["fn"]) == (1, 1, 1)
    assert (cfr["precision"], cfr["recall"], cfr["exact_match_rate"]) == (0.5, 0.5, 0.5)
    assert cfr["reviewed_errors"] == 1
    assert cfr["disagreements"] == 1
    assert cfr["unqueued_fields"] == 0
    assert cfr["unqueued_exact_match_rate"] is None
    assert cfr["missed_disagreements"] == 0
    assert cfr["exact_match_interval_95"] == pytest.approx([0.094531, 0.905469])
    assert result["fields"]["topics"]["precision"] is None
    drugs = result["category_support"]["Drugs"]
    assert drugs == {"reference": 2, "predicted": 2, "correct": 2, "precision": 1.0, "recall": 1.0}
    assert result["category_support"]["Cosmetics"]["recall"] is None
    assert result["category_majority_baseline"] == {"category": "Drugs", "exact_match_rate": 1.0}


def test_metrics_report_exact_match_and_misses_among_unqueued_fields():
    item = prediction("https://www.fda.gov/other-example")
    labels = {name: field["value"] for name, field in item["fields"].items()}
    labels["cfr"] = ["211.22", "211.25"]
    scores = evaluate([item], [{"source_url": item["source_url"], "fields": labels}])["fields"]
    assert scores["cfr"]["unqueued_fields"] == 1
    assert scores["cfr"]["unqueued_exact_match_rate"] == 0.0
    assert scores["cfr"]["missed_disagreements"] == 1
    assert scores["category"]["unqueued_exact_match_rate"] == 1.0


def test_metrics_report_individual_theme_support_and_zero_support():
    first = prediction("https://www.fda.gov/example-one")
    second = prediction("https://www.fda.gov/example-two")
    first["fields"]["topics"]["value"] = ["Recordkeeping", "Product safety"]
    second["fields"]["topics"]["value"] = []
    gold = []
    for item in (first, second):
        fields = {name: field["value"] for name, field in item["fields"].items()}
        fields["topics"] = ["recordkeeping", "Reporting or registration"]
        gold.append({"source_url": item["source_url"], "fields": fields})
    result = evaluate([first, second], gold)
    themes = result["topic_support"]
    assert themes["Recordkeeping"] == {
        "reference": 2, "predicted": 1, "correct": 1, "precision": 1.0, "recall": 0.5,
    }
    assert themes["Reporting or registration"] == {
        "reference": 2, "predicted": 0, "correct": 0, "precision": None, "recall": 0.0,
    }
    assert themes["Product safety"] == {
        "reference": 0, "predicted": 1, "correct": 0, "precision": 0.0, "recall": None,
    }
    report = format_metrics(result)
    assert report.startswith("Comparison with 2 provisional references\n")
    assert "Per-theme support and recall" in report


def test_product_header_baseline_uses_the_first_category_and_fixed_fallback():
    first = prediction("https://www.fda.gov/example-one")
    second = prediction("https://www.fda.gov/example-two")
    sources = [
        {"source_url": first["source_url"], "source_sha256": first["source_sha256"],
         "fda_product": "Food & Beverages Drugs"},
        {"source_url": second["source_url"], "source_sha256": second["source_sha256"],
         "fda_product": "No recognized category"},
    ]
    gold = []
    for item, category in ((first, "Food"), (second, "Drugs")):
        fields = {name: field["value"] for name, field in item["fields"].items()}
        fields["category"] = category
        gold.append({"source_url": item["source_url"], "fields": fields})
    result = evaluate([first, second], gold, sources=sources)
    assert result["fields"]["category"]["exact"] == 1
    assert result["category_product_header_baseline"] == {
        "exact": 2, "exact_match_rate": 1.0, "fallback_category": "Drugs",
        "fallback_rows": 1, "multiple_category_rows": 1,
        "paired": {"both_correct": 1, "extractor_only_correct": 0, "header_only_correct": 1,
                   "neither_correct": 0},
    }
    assert "FDA product-header baseline: 2/2 exact" in format_metrics(result)
    assert "category_product_header_baseline" not in evaluate([first, second], gold)

    with pytest.raises(ValueError, match="Missing baseline source"):
        evaluate([first, second], gold, sources=sources[:1])
    sources[0]["source_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="Baseline source digest mismatch"):
        evaluate([first, second], gold, sources=sources)


def test_metrics_reject_missing_sample_records_and_stale_source_bytes():
    item = prediction("https://www.fda.gov/letter")
    labels = {name: field["value"] for name, field in item["fields"].items()}
    gold = [{"source_url": item["source_url"], "fields": labels, "source_sha256": "1" * 64}]
    with pytest.raises(ValueError, match="digest"):
        evaluate([item], gold)
    with pytest.raises(ValueError, match="Missing prediction"):
        evaluate([], gold)
