import json
from copy import deepcopy
from unittest.mock import patch

from jsonschema import Draft202012Validator

from docai.export import letter_schema
from docai.extract import extract
from docai.llm import suggest_topics


def test_only_valid_model_reference_is_retained_for_review():
    source = {
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "2" * 64,
        "paragraphs": ["Your facility was inspected. Report files were incomplete."],
    }
    record = extract(source)
    baseline = deepcopy(record["fields"]["topics"])
    with patch("docai.llm._generate", return_value=json.dumps({"suggestions": [
        {"label": "Recordkeeping", "paragraph": 1},
        {"label": "Import controls", "paragraph": 6},
        {"label": "<script>", "paragraph": 1},
    ]})):
        suggest_topics(record, source, "sample-local")
    assert record["fields"]["topics"] == baseline
    assert record["topic_suggestions"] == [{
        "label": "Recordkeeping",
        "paragraph": 1,
        "evidence": "Paragraph 1: Your facility was inspected. Report files were incomplete.",
        "provider": "ollama",
        "model": "sample-local",
    }]
    Draft202012Validator(letter_schema()).validate(record)


def test_model_only_runs_when_the_topic_field_is_queued():
    source = {
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "2" * 64,
        "subject": "Adulterated Drug Products",
        "paragraphs": ["Your drug products were adulterated."],
    }
    record = extract(source, review_all_topics=False)
    assert record["fields"]["topics"]["review_required"] is False
    assert record["fields"]["cfr"]["review_required"] is True
    with patch("docai.llm._generate") as generate:
        suggest_topics(record, source, "sample-local")
    generate.assert_not_called()
    assert "topic_suggestions" not in record


def test_backend_failure_keeps_extraction_and_is_recorded_per_letter():
    source = {
        "source_url": "https://www.fda.gov/example",
        "source_sha256": "a" * 64,
        "paragraphs": ["Source evidence."] * 41,
    }
    record = extract(source)
    baseline = deepcopy(record["fields"])
    with patch("docai.llm._generate", side_effect=ValueError("Local backend failed")):
        suggest_topics(record, source, "sample-local")
    assert record["fields"] == baseline
    assert record["topic_backend_error"] == {
        "provider": "ollama", "model": "sample-local", "reason": "request_or_response_error",
    }
    Draft202012Validator(letter_schema()).validate(record)
