"""Assemble the packaged screening index from saved FDA source material."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from docai.export import _write_csv
from docai.extract import _extract_cfr, _number_key
from docai.frame import _read_frame
from docai.privacy import (
    OMITTED_RECIPIENT, PROTECTED_SOURCE_ID, individual_name, person_name_spans, redact_public_text,
)
from docai.source import _canonical_letter_url, digest, normalize_letter

FIELDS = ["source_url", "company", "letter_date", "category", "cfr"]


def _rows(path: Path) -> Iterator[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        yield from map(json.loads, handle)


def _csv(path: Path) -> Iterator[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)


def _fingerprint(path: Path) -> dict[str, str]:
    return {"file": path.name, "sha256": digest(path.read_bytes())}


def _company(value: str) -> str:
    label = " ".join(value.split())
    if not label or individual_name(label) or any(person_name_spans(label)):
        raise ValueError("Review the FDA listing for an empty or personal recipient label.")
    return redact_public_text(label)


def _from_text(paragraphs: list[str]) -> str:
    subsections: set[str] = set()
    citations, _, _, _ = _extract_cfr(paragraphs, subsections=subsections)
    return " | ".join(citations + sorted(subsections, key=lambda value: (_number_key(value), value)))


def build(args: argparse.Namespace) -> None:
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    frozen_frame = _read_frame(manifest, args.manifest.parent)
    frame = {row["source_url"]: row["letter_date"] for row in frozen_frame.rows}
    if len(frame) != manifest["population_size"]:
        raise ValueError("Population frame size disagrees with its manifest.")
    redactions = json.loads(args.redactions.read_text(encoding="utf-8")) if args.redactions else {}
    if not isinstance(redactions, dict) or any(
        url not in frame or PROTECTED_SOURCE_ID.fullmatch(url)
        or (alias is not None and (not isinstance(alias, str) or not PROTECTED_SOURCE_ID.fullmatch(alias)))
        for url, alias in redactions.items()
    ):
        raise ValueError("Private redactions must map public source URLs to protected identifiers or null.")
    aliases = {url: alias for url, alias in redactions.items() if alias is not None}
    if len(set(aliases.values())) != len(aliases) or set(aliases.values()) & frame.keys():
        raise ValueError("Private redactions must use unique protected identifiers.")
    listed = {
        _canonical_letter_url(row["letter_url"]): row for row in _csv(args.listing)
        if row["letter_url"]
    }
    sample = {row["source_url"]: row["fields"] for row in _rows(args.sample)}
    if sample.keys() - frame.keys():
        raise ValueError("The sample export includes letters outside the selected archive frame.")

    citations = {
        url: (" | ".join(row["cfr"]["value"] + row["cfr"].get("subsections", [])), "evidence_sample")
        for url, row in sample.items()
    }
    cache_sources = {}
    if args.fda_cache:
        for url, letter_date in frame.items():
            if url in citations or PROTECTED_SOURCE_ID.fullmatch(url):
                continue
            path = args.fda_cache / "responses" / (digest(url.encode()) + ".body")
            final = path.with_suffix(".url")
            if not path.exists() or not final.exists() or _canonical_letter_url(final.read_text()) != url:
                continue
            payload = path.read_bytes()
            letter = normalize_letter({"source_url": url, "letter_date": letter_date}, payload)
            if letter and letter.get("letter_page", {}).get("letter_date") == letter_date:
                citations[url] = (_from_text(letter["paragraphs"]), "fda_html")
                if url not in redactions:
                    cache_sources[url] = digest(payload)

    for corpus in args.body_corpus:
        for row in _rows(corpus):
            url = _canonical_letter_url(row["source_url"])
            body = (row.get("full_text") or "").strip()
            if body and url in frame and url not in citations and row.get("issue_date") == frame[url]:
                citations[url] = (_from_text(body.splitlines()), "body_corpus")

    output = []
    for url, day in frame.items():
        public_id = aliases.get(url, url)
        if PROTECTED_SOURCE_ID.fullmatch(public_id):
            company = f"Protected recipient {public_id.rsplit(':', 1)[1][:8].upper()}"
        else:
            row = listed.get(url)
            if not row or day != row["letter_date"]:
                raise ValueError("The saved FDA listing does not cover the archive frame by URL and issue date.")
            company = OMITTED_RECIPIENT if url in redactions else _company(row["company"])
        category = sample[url]["category"]["value"] if url in sample else ""
        output.append((public_id, company, day, category, citations.get(url, ("", ""))[0]))

    args.output.mkdir(parents=True, exist_ok=True)
    index = args.output / "letters.csv"
    _write_csv(index, FIELDS, sorted(output))
    coverage = {
        "rows": len(output),
        "start_date": manifest["start_date"],
        "end_date": manifest["end_date"],
        "protected_rows": len(redactions) + sum(bool(PROTECTED_SOURCE_ID.fullmatch(url)) for url in frame),
        "replaced_source_ids": len(aliases),
        "rows_with_cfr": sum(bool(row[-1]) for row in output),
        "missing_body_ids": sorted(aliases.get(url, url) for url in frame.keys() - citations.keys()),
        "citation_sources": dict(Counter(source for _, source in citations.values())),
        "index": _fingerprint(index),
        "frame": {"file": manifest["population_file"], "sha256": digest(frozen_frame.payload)},
        "listing": _fingerprint(args.listing),
        "sample": _fingerprint(args.sample),
        "body_corpora": [_fingerprint(path) for path in args.body_corpus],
        "fda_html": cache_sources,
    }
    (args.output / "coverage.json").write_text(
        json.dumps(coverage, indent=2, sort_keys=True) + "\n", encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("data/source_manifest.json"))
    parser.add_argument("--sample", type=Path, default=Path("docs/letters.jsonl"))
    parser.add_argument("--listing", type=Path, required=True, help="CSV with letter_url, letter_date and company")
    parser.add_argument("--body-corpus", type=Path, action="append", default=[],
                        help="JSONL or gzipped JSONL with source_url, issue_date and full_text")
    parser.add_argument("--fda-cache", type=Path, help="Existing cache produced by the FDA collector")
    parser.add_argument("--redactions", type=Path, help="Private JSON map of source URLs to opaque IDs or null")
    parser.add_argument("--output", type=Path, default=Path("docai/archive"))
    build(parser.parse_args())


if __name__ == "__main__":
    main()
