"""Compute transparent field-level extraction and review-queue metrics."""

from __future__ import annotations

import unicodedata
from math import sqrt

from .extract import FIELDS, product_header_categories
from .taxonomy import CATEGORIES, TOPICS

_PRODUCT_HEADER_FALLBACK = "Drugs"
_PAIRED_OUTCOME = {
    (True, True): "both_correct",
    (True, False): "extractor_only_correct",
    (False, True): "header_only_correct",
    (False, False): "neither_correct",
}


def _items(value) -> set[str]:
    if value is None:
        return set()
    items = value if isinstance(value, list) else [value]
    if not all(isinstance(item, str) for item in items):
        raise ValueError("Gold and predicted values must be text, text arrays, or null.")
    return {
        " ".join(unicodedata.normalize("NFKC", item).casefold().split())
        for item in items if item.strip()
    }


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 6) if denominator else None


def _wilson_interval(matches: int, total: int) -> list[float]:
    """Return a descriptive 95 percent interval for per-letter exact match."""
    proportion = matches / total
    z = 1.959963984540054
    denominator = 1 + z * z / total
    center = (proportion + z * z / (2 * total)) / denominator
    radius = z * sqrt((proportion * (1 - proportion) + z * z / (4 * total)) / total) / denominator
    return [round(max(0.0, center - radius), 6), round(min(1.0, center + radius), 6)]


def evaluate(records: list[dict], gold: list[dict], *, sources: list[dict] | None = None) -> dict:
    """Score extraction and, when source rows are supplied, a product-header baseline."""
    predictions = {record["source_url"]: record for record in records}
    if len(predictions) != len(records):
        raise ValueError("Duplicate source URLs in predictions.")
    if not gold or len({row["source_url"] for row in gold}) != len(gold):
        raise ValueError("Gold sample must be non-empty and contain unique source URLs.")
    source_rows = None if sources is None else {row["source_url"]: row for row in sources}
    if sources is not None and len(source_rows) != len(sources):
        raise ValueError("Duplicate source URLs in baseline inputs.")
    baseline = dict(exact=0, fallback_rows=0, multiple_category_rows=0,
                    paired=dict.fromkeys(_PAIRED_OUTCOME.values(), 0))
    scores = {
        name: dict(tp=0, fp=0, fn=0, exact=0, routed=0, reviewed_errors=0, accepted_tp=0,
                   accepted_fp=0)
        for name in FIELDS
    }
    label_support = {
        name: {label: dict(reference=0, predicted=0, correct=0) for label in labels}
        for name, labels in (("category", CATEGORIES), ("topics", TOPICS))
    }
    disagreements = []
    for row in gold:
        url = row["source_url"]
        if url not in predictions:
            raise ValueError(f"Missing prediction for gold source {url}")
        record = predictions[url]
        if row.get("source_sha256") and row["source_sha256"] != record["source_sha256"]:
            raise ValueError(f"Source digest mismatch for gold source {url}")
        if set(row["fields"]) != set(FIELDS):
            raise ValueError(f"Gold labels must contain exactly the six required fields: {url}")
        if source_rows is not None:
            if url not in source_rows:
                raise ValueError(f"Missing baseline source for gold source {url}")
            source = source_rows[url]
            if source["source_sha256"] != record["source_sha256"]:
                raise ValueError(f"Baseline source digest mismatch for gold source {url}")
            headers = product_header_categories(source.get("fda_product") or "")
            proposed = headers[0] if headers else _PRODUCT_HEADER_FALLBACK
            category = _items(row["fields"]["category"])
            header_exact = _items(proposed) == category
            extractor_exact = _items(record["fields"]["category"]["value"]) == category
            baseline["exact"] += header_exact
            baseline["paired"][_PAIRED_OUTCOME[extractor_exact, header_exact]] += 1
            baseline["fallback_rows"] += not headers
            baseline["multiple_category_rows"] += len(headers) > 1
        for name, count in scores.items():
            field = record["fields"][name]
            actual, expected = _items(field["value"]), _items(row["fields"][name])
            tp, fp, fn = len(actual & expected), len(actual - expected), len(expected - actual)
            for label, support in label_support.get(name, {}).items():
                key = label.casefold()
                support["reference"] += key in expected
                support["predicted"] += key in actual
                support["correct"] += key in expected and key in actual
            exact = actual == expected
            routed = field["review_required"]
            count["tp"] += tp
            count["fp"] += fp
            count["fn"] += fn
            count["exact"] += exact
            count["routed"] += routed
            count["reviewed_errors"] += routed and not exact
            if not routed:
                count["accepted_tp"] += tp
                count["accepted_fp"] += fp
            if not exact:
                disagreements.append({
                    "source_url": url,
                    "field": name,
                    "expected": row["fields"][name],
                    "actual": field["value"],
                    "confidence": field["confidence"],
                    "review_required": routed,
                })
    for count in scores.values():
        count["disagreements"] = len(gold) - count["exact"]
        count["unqueued_fields"] = len(gold) - count["routed"]
        count["missed_disagreements"] = count["disagreements"] - count["reviewed_errors"]
        count["unqueued_exact_match_rate"] = _ratio(
            count["unqueued_fields"] - count["missed_disagreements"], count["unqueued_fields"]
        )
        count["precision"] = _ratio(count["tp"], count["tp"] + count["fp"])
        count["recall"] = _ratio(count["tp"], count["tp"] + count["fn"])
        count["exact_match_rate"] = _ratio(count["exact"], len(gold))
        count["exact_match_interval_95"] = _wilson_interval(count["exact"], len(gold))
        count["review_rate"] = _ratio(count["routed"], len(gold))
        count["review_error_capture"] = _ratio(count["reviewed_errors"], count["disagreements"])
        count["accepted_precision"] = _ratio(
            count["accepted_tp"], count["accepted_tp"] + count["accepted_fp"]
        )
    for field_support in label_support.values():
        for support in field_support.values():
            support["precision"] = _ratio(support["correct"], support["predicted"])
            support["recall"] = _ratio(support["correct"], support["reference"])
    categories = label_support["category"]
    majority = max(categories, key=lambda label: categories[label]["reference"])
    majority_count = categories[majority]["reference"]
    result = {
        "letters": len(gold),
        "scoring": "Exact normalized scalar and micro-averaged set values",
        "fields": scores,
        "category_support": categories,
        "topic_support": label_support["topics"],
        "category_majority_baseline": {
            "category": majority if majority_count else None,
            "exact_match_rate": _ratio(majority_count, len(gold)) if majority_count else None,
        },
        "disagreements": disagreements,
    }
    if source_rows is not None:
        result["category_product_header_baseline"] = {
            **baseline,
            "fallback_category": _PRODUCT_HEADER_FALLBACK,
            "exact_match_rate": _ratio(baseline["exact"], len(gold)),
        }
    return result


def format_metrics(result: dict) -> str:
    def rate(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.1%}"

    lines = [
        f"Comparison with {result['letters']} provisional references",
        f"{'Field':<14} {'Precision':>9} {'Recall':>8} {'Exact':>8} {'Routed':>8} {'TP/FP/FN':>11}",
    ]
    for name, row in result["fields"].items():
        counts = f"{row['tp']}/{row['fp']}/{row['fn']}"
        lines.append(
            f"{name:<14} {rate(row['precision']):>9} {rate(row['recall']):>8} "
            f"{rate(row['exact_match_rate']):>8} {rate(row['review_rate']):>8} {counts:>11}"
        )
    with_disagreements = [(name, row) for name, row in result["fields"].items() if row["disagreements"]]
    if with_disagreements:
        lines.append("Review volume and disagreement capture")
        for name, row in with_disagreements:
            lines.append(
                f"{name:<14} {row['routed']}/{result['letters']} routed, "
                f"{row['reviewed_errors']}/{row['disagreements']} disagreements flagged, "
                f"{row['missed_disagreements']} missed"
            )
    if baseline := result.get("category_product_header_baseline"):
        lines.append(
            f"FDA product-header baseline: {baseline['exact']}/{result['letters']} exact "
            f"({rate(baseline['exact_match_rate'])}), {baseline['fallback_rows']} fallback rows"
        )
        if paired := baseline.get("paired"):
            lines.append(
                f"Paired category comparison: {paired['extractor_only_correct']} extractor-only, "
                f"{paired['header_only_correct']} header-only, {paired['both_correct']} both, "
                f"{paired['neither_correct']} neither"
            )
    if topic_support := result.get("topic_support"):
        lines.extend((
            "Per-theme support and recall",
            f"{'Theme':<28} {'Reference':>9} {'Predicted':>9} {'Correct':>7} {'Recall':>8}",
        ))
        for name, row in topic_support.items():
            lines.append(
                f"{name:<28} {row['reference']:>9} {row['predicted']:>9} "
                f"{row['correct']:>7} {rate(row['recall']):>8}"
            )
    return "\n".join(lines)
