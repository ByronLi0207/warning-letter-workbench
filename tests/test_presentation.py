import csv
from io import StringIO
import json

import pytest
from pypdf import PdfReader

from docai.export import REVIEW_QUEUE_COLUMNS
from docai.presentation import render_dashboard, render_report, summarize_period
from docai.review import compile_decisions


def letter(identifier, date, category, cfr, review=""):
    values = {
        "company": identifier,
        "letter_date": date,
        "office": "Example Office",
        "category": category,
        "cfr": cfr,
        "topics": ["Labeling"],
    }
    return {
        "id": identifier,
        "source_url": f"https://www.fda.gov/example/{identifier}",
        "source_sha256": "0" * 64,
        "fields": {
            name: {
                "value": value,
                "confidence": 0.5 if name == review else 0.95,
                "evidence": ["<script>source evidence</script>"],
                "method": "test",
                "review_required": name == review,
            }
            for name, value in values.items()
        },
    }


@pytest.fixture
def archive():
    manifest = {"start_date": "2024-12-01", "end_date": "2025-03-19"}
    records = [
        letter("one", "2024-12-29", "Dietary supplements", ["111.70", "111.70"]),
        letter("two", "2025-02-01", "Foods", ["117.135"]),
        letter("three", "2025-02-28", "Dietary supplements", ["111.70"], review="category"),
        letter("four", "2025-03-01", "Dietary supplements", [], review="cfr"),
    ]
    return records, manifest


def test_trends_preserve_empty_months_and_partial_snapshot_edges(archive):
    records, manifest = archive
    summary = summarize_period(records, manifest)
    assert summary["months"] == [
        ("2024-12", 1), ("2025-01", 0), ("2025-02", 2), ("2025-03", 1)
    ]
    assert summary["report_month"] == "2025-02"
    assert summary["report_count"] == 2
    assert summary["years"] == [("2024", 1, False), ("2025", 3, False)]


def test_trends_count_the_earliest_iso_year_in_monthly_and_annual_totals(tmp_path):
    records = [letter("one", "0001-01-01", "Dietary supplements", [])]
    manifest = {"start_date": "0001-01-01", "end_date": "0001-01-01"}
    summary = summarize_period(records, manifest)

    assert summary["months"] == [("0001-01", 1)]
    assert summary["years"] == [("0001", 1, False)]
    assert summary["supplement_years"] == {"0001": (1, 0)}

    report = tmp_path / "sample-overview.pdf"
    render_report(records, manifest, report)
    assert "Jan 0001" in PdfReader(report).pages[0].extract_text()


def test_trends_count_distinct_letters_and_retain_review_denominators(archive):
    records, manifest = archive
    summary = summarize_period(records, manifest, report_month="2025-01")
    assert summary["supplement_cfr"] == [("111.70", 2)]
    assert summary["supplements"] == 3
    assert summary["supplement_years"] == {"2024": (1, 1), "2025": (2, 1)}
    assert summary["cited_letters"] == 3
    assert summary["flagged_letters"] == 2
    assert summary["flagged_fields"] == {"category": 1, "cfr": 1}
    assert summary["report_count"] == 0


def test_default_focus_uses_latest_observed_complete_month(archive):
    records, manifest = archive
    manifest["end_date"] = "2025-04-30"
    summary = summarize_period(records, manifest)
    assert summary["report_month"] == "2025-03"
    assert summary["report_count"] == 1
    assert summary["months"][-1] == ("2025-04", 0)
    assert summary["latest_empty_complete_month"] == "2025-04"


def test_dashboard_preserves_evidence_in_offline_payload(archive, tmp_path):
    records, manifest = archive
    render_dashboard(records, manifest, tmp_path)
    script = (tmp_path / "data.js").read_text(encoding="utf-8")
    payload = json.loads(script.removeprefix("globalThis.DOCAI = ").rstrip().removesuffix(";"))
    assert "<script>" not in script
    assert payload["records"] == records
    assert payload["summary"]["report_count"] == 2
    assert all((tmp_path / name).is_file() for name in ["index.html", "app.js", "styles.css"])


def test_dashboard_queue_csv_has_importer_metadata_and_safe_cells(archive, tmp_path):
    records, manifest = archive
    record = letter("five", None, "Foods", [], review="company")
    dangerous = '  =SUM(1, "2")\rnext line'
    record["fields"]["company"]["value"] = dangerous
    render_dashboard([*records, record], manifest, tmp_path)
    script = (tmp_path / "data.js").read_text(encoding="utf-8")
    queue = json.loads(script.removeprefix("globalThis.DOCAI = ").rstrip().removesuffix(";"))["review_queue"]
    selected = "".join(line for record_id, field, line in queue["rows"]
                       if (record_id, field) == (record["id"], "company"))
    reader = csv.DictReader(StringIO(queue["header"] + selected, newline=""))
    assert tuple(reader.fieldnames) == REVIEW_QUEUE_COLUMNS
    row, = reader
    assert row["proposed_value"] == "'" + dangerous
    row.update(decision="accept", reviewer="Test reviewer", reviewed_at="2025-01-01T15:00:00+00:00")
    decision, = compile_decisions([record], [row])
    assert decision["original_value"] == dangerous


def test_month_chart_uses_effective_issue_dates(archive, tmp_path):
    records, manifest = archive
    field = records[0]["fields"]["letter_date"]
    original_date = field["value"]
    field["value"] = None
    field["analyst_review"] = {"decision": "correct", "original_value": original_date}
    summary = summarize_period(records, manifest)
    assert summary["undated_letters"] == 1
    assert summary["dated_letters"] == 3
    assert summary["months"][0] == ("2024-12", 0)

    output = tmp_path / "undated.pdf"
    render_report(records, manifest, output)
    text = " ".join(PdfReader(output).pages[0].extract_text().split())
    assert "Sampled letters by issue month" in text
    assert "3 of 4 sampled letters charted. 1 undated." in text


def test_partial_collection_counts_failed_and_pending_sources(archive):
    records, manifest = archive
    manifest.update({
        "population_size": 80,
        "selected_urls": list("abcdef"),
        "attempted": 5,
        "failed": [{"source_url": "e", "reason": "unsupported source"}],
    })
    summary = summarize_period(records, manifest)
    assert summary["population_size"] == 80
    assert summary["failed_sources"] == 1
    assert summary["pending_sources"] == 1


def test_report_is_a_reproducible_pdf(archive, tmp_path):
    records, manifest = archive
    manifest["population_size"] = 1_875
    output_a = tmp_path / "first.pdf"
    output_b = tmp_path / "second.pdf"
    render_report(records, manifest, output_a)
    render_report(records, manifest, output_b)
    first = output_a.read_bytes()
    assert first.startswith(b"%PDF-")
    assert first == output_b.read_bytes()
    assert first.count(b"/Type /Page\n") == 2
    reader = PdfReader(output_a)
    first_page = " ".join(reader.pages[0].extract_text().split())
    assert reader.metadata.title == "FDA warning letter sample overview"
    assert "4 of 1,875 FDA archive entries in this period" in first_page


def test_report_monthly_focus_describes_only_the_selected_month(archive, tmp_path):
    records, manifest = archive
    manifest["end_date"] = "2025-03-31"
    output = tmp_path / "monthly-focus.pdf"
    render_report(records[:-1], manifest, output)

    text = " ".join(PdfReader(output).pages[0].extract_text().split())
    focus = text.split("Monthly focus", 1)[1].split("Sample counts by calendar month", 1)[0]
    assert "Feb 2025 2 letters in the snapshot with this issue month." in focus
    assert "The preceding month" not in focus
    assert "Mar 2025" not in focus
    assert "Zero means the sample contains no letters with that issue month." in text
    assert "Sampling variation limits comparisons of FDA activity across months." in text
    assert "Publication delays may leave recent issue months underrepresented." in text


@pytest.mark.parametrize(("topic_review", "decisions", "outstanding"), [
    ("all", ("accept", "escalate", None, "correct"), 2),
    ("all", ("accept", "correct", "accept", "correct"), 0),
    ("threshold", ("accept", "escalate", None, "correct"), 1),
])
def test_reviewed_pdf_counts_effective_outstanding_themes(archive, tmp_path, topic_review,
                                                         decisions, outstanding):
    records, manifest = archive
    manifest["topic_review"] = topic_review
    manifest["analyst_review"] = {
        "accepted": decisions.count("accept"),
        "corrected": decisions.count("correct"),
        "escalated": decisions.count("escalate"),
    }
    for record, decision in zip(records, decisions, strict=True):
        field = record["fields"]["topics"]
        field["review_required"] = decision == "escalate" or (decision is None and topic_review == "all")
        if decision:
            field["analyst_review"] = {"decision": decision}

    output = tmp_path / "reviewed.pdf"
    render_report(records, manifest, output)
    text = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(output).pages)
    assert f"Analyst review remains outstanding for {outstanding} of 4 violation theme fields." in text
    assert "All violation theme fields require review." not in text


def test_baseline_pdf_describes_review_all_theme_policy(archive, tmp_path):
    records, manifest = archive
    manifest["topic_review"] = "all"
    for record in records:
        record["fields"]["topics"]["review_required"] = True

    output = tmp_path / "baseline.pdf"
    render_report(records, manifest, output)
    text = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(output).pages)
    assert "All violation theme fields require review." in text
    assert "Phrase rules can miss themes or assign them incorrectly." in text
