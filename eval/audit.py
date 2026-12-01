"""Inspect reference labels alongside their retained FDA source paragraphs."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def format_audit(gold: dict, letter: dict) -> str:
    fields = gold["fields"]
    evidence = gold["evidence"]
    status = gold["annotation"]
    lines = [
        gold["source_url"],
        f"{'Public record' if gold['source_url'].startswith('urn:docai:source:') else 'Source'} "
        f"SHA-256 {gold['source_sha256']}",
        f"Human verification {status['human_verification']}",
        "",
    ]
    for field in ("company", "letter_date", "office"):
        lines.append(f"{field} = {fields[field]} [{evidence[field]}]")
    lines.append(f"category = {fields['category']}")
    for field in ("cfr", "topics"):
        values = ", ".join(fields[field]) or "none recorded"
        lines.append(f"{field} = {values}")
    if status.get("notes"):
        lines.extend(("", status["notes"]))

    references = defaultdict(list)
    for position in evidence["category"]:
        references[position].append("category")
    for field, marker in (("cfr", "CFR"), ("topics", "topic")):
        for label, positions in evidence[field].items():
            for position in positions:
                references[position].append(f"{marker} {label}")

    lines.extend(("", "Retained FDA source paragraphs"))
    for position, paragraph in enumerate(letter["paragraphs"], 1):
        lines.extend(("", f"[{position}] {paragraph}"))
        if position in references:
            lines.append(f"    Evidence for {', '.join(references[position])}")
    return "\n".join(lines)


def find_letter(path: Path, url: str) -> dict | None:
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["source_url"] == url:
                return row
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("position", type=int, help="1-based position in eval/sample.json")
    args = parser.parse_args()
    sample = json.loads((ROOT / "eval/sample.json").read_text(encoding="utf-8"))
    urls = sample["source_urls"]
    if not 1 <= args.position <= len(urls):
        parser.error(f"position must be between 1 and {len(urls)}")

    url = urls[args.position - 1]
    gold = find_letter(ROOT / "eval/gold.jsonl", url)
    letter = find_letter(ROOT / "data/fda_letters.jsonl", url)
    if gold is None or letter is None:
        parser.error(f"position {args.position} has no complete source and reference record")

    print(format_audit(gold, letter))


if __name__ == "__main__":
    main()
