import hashlib
import json
import re
import stat

import pytest

from docai import privacy
from eval.sample import draw_sample, historical_sample


def test_public_identifier_and_label_hide_reviewed_name(tmp_path, reviewed_names_file):
    person = "Avery Record"
    reviewed_names = privacy.load_reviewed_names(reviewed_names_file(person.casefold()))
    address = "https://www.fda.gov/warning-letters/avery-record-farm-001"
    neutral = "https://www.fda.gov/warning-letters/regulatory-farm-002"
    rows = [
        {"source_url": address, "company": f"{person} Farm"},
        {"source_url": neutral, "company": "Regulatory Farm"},
    ]
    identity_path = tmp_path / "private-links.json"
    aliases = privacy.private_source_ids(rows, identity_path, reviewed_names=reviewed_names)

    assert re.fullmatch(r"urn:docai:source:[0-9a-f]{32}", aliases[address])
    assert set(aliases) == {address}
    assert privacy.private_source_ids(list(reversed(rows)), identity_path) == aliases
    assert stat.S_IMODE(identity_path.stat().st_mode) == 0o600
    assert json.loads(identity_path.read_text()) == aliases

    record = {
        **rows[0],
        "paragraphs": [f"See {address}.", f"{person} owns the business."],
        "source_sha256": "a" * 64,
        "letter_page": {"company": person},
    }
    published = privacy.publish_source_record(record, aliases, reviewed_names=reviewed_names)
    assert published["source_url"] == aliases[address]
    assert published["company"].startswith("Protected recipient ")
    assert published["company"] == published["letter_page"]["company"]
    assert published["source_sha256"] != record["source_sha256"]
    assert published["source_sha256"] == privacy.protected_source_digest(published)
    assert privacy.publish_source_record(
        {**record, "source_sha256": "b" * 64}, aliases, reviewed_names=reviewed_names,
    ) == published
    revised = privacy.publish_source_record(
        {**record, "paragraphs": ["New retained passage."]}, aliases, reviewed_names=reviewed_names,
    )
    assert revised["source_sha256"] != published["source_sha256"]
    assert len(published["paragraphs"]) == len(record["paragraphs"])
    assert address not in json.dumps(published)
    assert person not in json.dumps(published)
    assert record["source_url"] == address


def test_individual_flag_in_detail_protects_unmarked_archive_row(tmp_path):
    url = "https://www.fda.gov/warning-letters/recipient-001"
    rows = [{"source_url": url, "company": "Clinic"}]
    records = [{"source_url": url, "letter_page": {"company": privacy.OMITTED_RECIPIENT}}]
    assert url in privacy.private_source_ids(rows, tmp_path / "private.json", detail_rows=records)


def test_rotating_an_existing_map_preserves_prior_detail_only_protection(tmp_path):
    url = "https://www.fda.gov/warning-letters/recipient-001"
    rows = [{"source_url": url, "company": "Example Clinic"}]
    records = [{"source_url": url, "letter_page": {"company": privacy.OMITTED_RECIPIENT}}]
    previous_path = tmp_path / privacy.PREVIOUS_SOURCE_MAP
    previous = privacy.private_source_ids(rows, previous_path, detail_rows=records)

    current_path = tmp_path / privacy.PRIVATE_SOURCE_MAP
    current = privacy.private_source_ids(rows, current_path, previous_mapping_path=previous_path)
    assert current[url] != previous[url]
    assert privacy.private_source_ids(rows, current_path) == current


def test_credentialed_name_with_institutional_suffix():
    assert privacy.individual_name("Avery R. Record, M.D. / Research Center") == "Avery R. Record"


def test_owner_pair_is_redacted_in_prose(reviewed_names_file):
    reviewed_names = privacy.load_reviewed_names(reviewed_names_file("avery jordan record"))
    assert privacy.redact_public_text(
        "Avery & Jordan Record Dairy", reviewed_names=reviewed_names,
    ) == "[personal name omitted] Dairy"


def test_public_reference_draw_ranks_opaque_identifier_directly():
    alias = "urn:docai:source:" + "1" * 32
    population = ["https://www.fda.gov/a", alias, "https://www.fda.gov/b", "https://www.fda.gov/c"]
    seed = 123
    expected = sorted(population, key=lambda identifier: hashlib.sha256(f"{seed}\n{identifier}".encode()).digest())
    assert draw_sample(population, len(population), seed)["source_urls"] == expected
    historical = historical_sample(population, [alias, population[0]])
    assert historical["source_urls"] == [population[0], alias]
    assert "seed" not in historical
    with pytest.raises(ValueError, match="unique members"):
        historical_sample(population, [alias, alias])


def test_protected_publication_redacts_operation_and_inspection_details():
    url = "https://www.fda.gov/warning-letters/example-farm-001"
    link = "https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations"
    sensitive = [
        "We inspected your operation located at " + "148 NE. Sample Avenue, Example City, California"
        + ", from May 12 through June 4, 2025. The inspector cited 21 CFR 211.22.",
        "On February 1, 3, and 12, 2025, we inspected your facilities.",
        "We reviewed your website at " + "https://example.org/shop" + " in May 2025.",
        "For guidance, see " + link + ".",
    ]
    source = {
        "source_url": url,
        "letter_date": "2025-06-19",
        "posted_date": "2025-07-20",
        "source_sha256": "a" * 64,
        "paragraphs": sensitive,
    }
    alias = "urn:docai:source:" + "a" * 32
    record = privacy.publish_source_record(source, {url: alias})
    assert record["paragraphs"] == [
        "We inspected your operation located at [location omitted], from "
        "[date omitted]. The inspector cited 21 CFR 211.22.",
        "On [date omitted], we inspected your facilities.",
        "We reviewed your website at [website omitted] in [date omitted].",
        sensitive[3],
    ]
    assert record["letter_date"] == source["letter_date"]
    assert record["posted_date"] == source["posted_date"]
    assert record["source_sha256"] == privacy.protected_source_digest(record)
    assert record["source_sha256"] != source["source_sha256"]
    assert privacy.publish_source_record(source, {})["paragraphs"] == sensitive


def test_frozen_protected_excerpts_preserve_reviewed_paragraph_positions():
    from pathlib import Path

    corpus = Path(__file__).resolve().parents[1] / "data" / "fda_letters.jsonl"
    rows = [json.loads(line) for line in corpus.read_text(encoding="utf-8").splitlines()]
    protected = {len(row["paragraphs"]): row for row in rows if privacy.PROTECTED_SOURCE_ID.fullmatch(row["source_url"])}
    assert len(protected) == 5
    assert sorted(protected) == [13, 17, 20, 35, 52]
    # The two reviewed operational locations and both date ranges are in paragraph 1.
    for row in (protected[17], protected[35]):
        assert "[location omitted]" in row["paragraphs"][0]
        assert "[date omitted]" in row["paragraphs"][0]
    assert "[website omitted]" in protected[13]["paragraphs"][0]
    assert "[website omitted]" in protected[13]["paragraphs"][4]
    assert "[date omitted]" in protected[52]["paragraphs"][0]
    assert all(row["source_sha256"] == privacy.protected_source_digest(row) for row in protected.values())
