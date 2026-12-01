"""Draw a stable, seeded sample of unique public source identifiers."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Iterable, TextIO


DEFAULT_SEED = 20261201
PUBLIC_SAMPLE_METHOD = "sha256-seed-public-id-ranking-v2"
HISTORICAL_SAMPLE_METHOD = "historical-public-membership-v2"


def _population(source_urls: Iterable[str]) -> list[str]:
    population = sorted(set(source_urls))
    if any(not url.strip() or url.splitlines() != [url] for url in population):
        raise ValueError("each public source identifier must be a nonempty line without line breaks")
    return population


def _sample_record(population: list[str], members: list[str], method: str) -> dict:
    frame_bytes = ("\n".join(population) + "\n").encode("utf-8")
    return {
        "method": method,
        "population_size": len(population),
        "population_sha256": hashlib.sha256(frame_bytes).hexdigest(),
        "sample_size": len(members),
        "source_urls": members,
    }


def draw_sample(source_urls: Iterable[str], size: int, seed: int) -> dict:
    population = _population(source_urls)
    if not 1 <= size <= len(population):
        raise ValueError(f"sample size must be between 1 and {len(population)}")

    def sample_key(url: str) -> tuple:
        return hashlib.sha256(f"{seed}\n{url}".encode("utf-8")).digest(), url

    ordered = sorted(population, key=sample_key)
    return {**_sample_record(population, ordered[:size], PUBLIC_SAMPLE_METHOD), "seed": seed}


def historical_sample(source_urls: Iterable[str], member_urls: Iterable[str]) -> dict:
    """Freeze existing membership in public identifier order without private ranks."""
    population = _population(source_urls)
    members = sorted(member_urls)
    if not members or len(set(members)) != len(members) or not set(members) <= set(population):
        raise ValueError("Historical references must be unique members of their source population.")
    return _sample_record(population, members, HISTORICAL_SAMPLE_METHOD)



def read_population(source: TextIO, *, manifest: bool) -> Iterable[str]:
    if manifest:
        return json.load(source)["selected_urls"]
    return (json.loads(line)["source_url"] for line in source if line.strip())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("population", type=Path, help="source manifest JSON or JSONL with source_url fields")
    parser.add_argument("--size", type=int, default=64)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, help="write a new sample JSON file (default: standard output)")
    args = parser.parse_args()

    with args.population.open(encoding="utf-8") as source:
        sample = draw_sample(read_population(source, manifest=args.population.suffix == ".json"), args.size, args.seed)
    formatted = json.dumps(sample, indent=2)
    if args.output:
        args.output.write_text(formatted + "\n", encoding="utf-8")
    else:
        print(formatted)


if __name__ == "__main__":
    main()
