"""Verify public source membership, reproducible draws, and reference evidence."""

import json
from pathlib import Path

from docai.export import read_jsonl
from docai.extract import FIELDS
from docai.frame import validate_source_frame
from docai.taxonomy import CATEGORIES, TOPICS
from eval.sample import HISTORICAL_SAMPLE_METHOD, PUBLIC_SAMPLE_METHOD, draw_sample, historical_sample


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    root = Path("data")
    manifest = json.loads((root / "source_manifest.json").read_text(encoding="utf-8"))
    require(isinstance(manifest, dict), "Source manifest must be a JSON object.")
    corpus = read_jsonl(root / "fda_letters.jsonl", expected_sha256=manifest.get("snapshot_sha256"),
                        validate_paragraphs=True)
    population = validate_source_frame(manifest, root, corpus, require_acquisition=True)
    selected = manifest["selected_urls"]
    by_url = {row["source_url"]: row for row in corpus}

    sample = json.loads(Path("eval/sample.json").read_text(encoding="utf-8"))
    require(sample["method"] in {HISTORICAL_SAMPLE_METHOD, PUBLIC_SAMPLE_METHOD}, "Unknown reference sample method.")
    if sample["method"] == HISTORICAL_SAMPLE_METHOD:
        expected = historical_sample(selected, sample["source_urls"])
    else:
        expected = draw_sample(selected, sample["sample_size"], sample["seed"])
    require(sample == expected, "The evaluation membership cannot be verified.")
    labels = read_jsonl(Path("eval/gold.jsonl"))
    available = [url for url in expected["source_urls"] if url in by_url]
    require(len(labels) >= 60 and [row["source_url"] for row in labels] == available,
            "Gold labels must cover at least 60 available references in published sample order.")
    for row in labels:
        source = by_url[row["source_url"]]
        fields, evidence = row["fields"], row["evidence"]
        require(row["source_sha256"] == source["source_sha256"], "Gold source digest differs.")
        require(set(fields) == set(evidence) == set(FIELDS), "A gold field or evidence key is missing.")
        require(fields["category"] in CATEGORIES and set(fields["topics"]) <= set(TOPICS),
                "A gold label is outside the published taxonomy.")
        require(set(fields["cfr"]) == set(evidence["cfr"])
                and set(fields["topics"]) == set(evidence["topics"]),
                "An annotated CFR or topic value lacks an evidence entry.")
        anchors = [evidence["category"], *evidence["cfr"].values(), *evidence["topics"].values()]
        require(all(items and all(type(i) is int and 1 <= i <= len(source["paragraphs"])
                                  for i in items) for items in anchors),
                "An annotated evidence location is empty or outside the source body.")
    print(f"Verified source frame ({len(population.rows)}), acquisition sample ({len(corpus)}), "
          f"and evaluation references ({len(labels)}).")
    print(f"Frozen data SHA-256: {manifest['snapshot_sha256']}")


if __name__ == "__main__":
    main()
