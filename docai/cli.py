"""Search FDA warning letters and export the matches. Collect letters and build offline bundles."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import date
from io import TextIOWrapper
from itertools import chain
from pathlib import Path

from .evaluate import evaluate, format_metrics
from .export import _csv_lines, export_records, read_jsonl, write_json
from .extract import DEFAULT_THRESHOLD, extract
from .followup import posted_changes
from .frame import manifest_window, validate_source_frame
from .posted import posted_letters, posted_list
from .posted_snapshot import posted_snapshot
from .search import search_letters
from .snapshot import FRAME

SNAPSHOT = Path("data/fda_letters.jsonl")
MANIFEST = Path("data/source_manifest.json")
GOLD = Path("eval/gold.jsonl")
COLLECTED_SNAPSHOT = Path("build/source/fda_letters.jsonl")
COLLECTED_MANIFEST = Path("build/source/source_manifest.json")


def _build(args: argparse.Namespace, *, check_reference=None) -> int:
    from .bundle import publish_bundle, validate_bundle_output
    from .presentation import render_dashboard, render_report
    from .snapshot import pin_inputs

    if (args.input.absolute() == COLLECTED_SNAPSHOT.absolute()
            and args.manifest.absolute() == COLLECTED_MANIFEST.absolute()):
        missing = [str(path) for path in (args.input, args.manifest) if not path.exists()]
        if missing:
            raise ValueError(
                f"Could not find {', '.join(missing)}. "
                "Run 'uv run docai collect' with --start and --end first, or point --input and --manifest "
                "to an existing snapshot and its matching manifest."
            )

    source_path, manifest_path = pin_inputs(args.input, args.manifest)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Source manifest must be a JSON object.")
    start, end = manifest_window(manifest)
    sources = read_jsonl(source_path, expected_sha256=manifest.get("snapshot_sha256"), validate_paragraphs=True)
    if not sources:
        raise ValueError("The source snapshot is empty.")
    population = validate_source_frame(
        manifest, manifest_path.parent, sources, require_acquisition=check_reference is not None,
    )
    expected_count = manifest.get("documents")
    if isinstance(expected_count, int) and expected_count != len(sources):
        raise ValueError("Source snapshot count disagrees with its manifest.")
    destination = args.output or Path("build")
    resolved_destination = validate_bundle_output(destination)
    docs_directory = Path("docs").resolve()
    static_output = args.static or resolved_destination == docs_directory
    if args.review_audit:
        if args.output is None or resolved_destination.is_relative_to(docs_directory):
            raise ValueError("Choose an explicit private output directory outside docs for analyst decisions.")
        if args.gold:
            raise ValueError("Evaluate baseline extraction before applying analyst decisions.")
    labels = read_jsonl(args.gold) if args.gold else None
    if check_reference is not None:
        check_reference(manifest, sources, population, labels)
    records = [
        extract(source, args.threshold, review_all_topics=args.topic_review == "all")
        for source in sources
    ]
    review_summary = None
    if args.review_audit:
        from .review import apply_review

        records, review_summary = apply_review(records, read_jsonl(args.review_audit))
    for record in records:
        if issue := record["fields"]["letter_date"]["value"]:
            issue_date = date.fromisoformat(issue)
            if (start is not None and issue_date < start) or (end is not None and issue_date > end):
                raise ValueError(f"Letter issue date {issue} is outside the source manifest window.")
    records.sort(key=lambda item: (
        item["fields"]["letter_date"]["value"] or "", item["id"]
    ), reverse=True)
    metrics = evaluate(records, labels, sources=sources) if labels is not None else None

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".docai-", dir=destination.parent) as work:
        staging = Path(work) / "bundle"
        staging.mkdir()
        review_count = export_records(records, staging)
        published_manifest = {
            **{key: value for key, value in manifest.items()
               if key not in {"analyst_review", "backend", "topic_backend_failures"}},
            "extracted_documents": len(records),
            "review_threshold": args.threshold,
            "topic_review": args.topic_review,
            "review_fields": review_count,
        }
        if population is not None:
            (staging / FRAME).write_bytes(population.payload)
            published_manifest["population_file"] = FRAME
        if review_summary is not None:
            published_manifest["analyst_review"] = review_summary
        if metrics is not None:
            metrics["review_threshold"] = args.threshold
            metrics["topic_review"] = args.topic_review
            write_json(staging / "metrics.json", metrics)
        write_json(staging / "source-manifest.json", published_manifest)
        render_dashboard(records, published_manifest, staging, report_month=args.report_month)
        render_report(records, published_manifest, staging / "sample-overview.pdf",
                      report_month=args.report_month)
        (staging / ".nojekyll").touch()
        active = publish_bundle(staging, destination, static=static_output)

    print(f"Extracted {len(records)} letters, routed {review_count} fields to review.")
    print(f"Open {destination / 'index.html'} in your browser.")
    if args.details and not static_output:
        print(f"Pinned bundle directory: {os.path.relpath(active)}")
    return 0


def _score(args: argparse.Namespace) -> int:
    sources = read_jsonl(args.source) if args.source else None
    metrics = evaluate(read_jsonl(args.predictions), read_jsonl(args.gold), sources=sources)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        write_json(args.output, metrics)
    print(format_metrics(metrics))
    return 0


def _collect(args: argparse.Namespace) -> int:
    from .source import collect, collect_urls

    if args.urls is None:
        collect(args.start, args.end, args.cache, args.output, args.manifest,
                limit=120 if args.limit is None else args.limit,
                pacing_dir=args.pacing_dir, reviewed_names_path=args.reviewed_names)
        return 0

    results, published = collect_urls(args.urls, args.cache, args.output, args.manifest,
                                      csv_input=args.url_format == "csv",
                                      pacing_dir=args.pacing_dir, reviewed_names_path=args.reviewed_names)
    collected = sum(result.status == "collected" for result in results)
    merged = sum(result.status == "merged" for result in results)
    summary = f"Collected {collected} of {len(results)} URL-list entries"
    if merged:
        summary += f" ({merged} merged)"
    print(f"{summary}.", flush=True)
    if args.details:
        header = ("file", "line", "column", "source_url", "status", "reason")
        rows = ((args.urls.name, result.line, result.column, result.source_url, result.status, result.reason)
                for result in results)
        sys.stdout.writelines(_csv_lines(chain((header,), rows)))
    else:
        for result in results:
            if result.status not in {"collected", "merged"}:
                print(f"{args.urls}: line {result.line}, column {result.column}: {result.reason}", file=sys.stderr)
    if not published:
        print("Source snapshot was not updated. Review the reported entries before running build.", file=sys.stderr)
    return int(collected + merged != len(results))


def _import_review(args: argparse.Namespace) -> int:
    from .bundle import pin_bundle
    from .review import import_decisions

    predictions = args.predictions or (pin_bundle(Path("build")) / "letters.jsonl")
    count = import_decisions(predictions, args.decisions, args.output, prior_audits=args.prior_audit)
    print(f"Wrote {count} analyst decisions to {args.output}.")
    return 0


def _export_review(args: argparse.Namespace) -> int:
    from .review import export_decisions

    count = export_decisions(args.predictions, args.audit, args.output)
    print(f"Wrote {count} review rows to {args.output}.")
    return 0


class _StoreOnce(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise argparse.ArgumentError(self, "can only be specified once")
        setattr(namespace, self.dest, values)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="docai", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, summary in (
        ("demo", "Rebuild the bundled sample"),
        ("build", "Build artifacts from a specified source snapshot"),
    ):
        action = commands.add_parser(name, help=summary)
        action.add_argument("--input", type=Path, default=SNAPSHOT, help="Source JSONL")
        action.add_argument("--manifest", type=Path, default=MANIFEST, help="Source manifest JSON")
        action.add_argument("--output", type=Path, help="Artifact directory (default: build)")
        action.add_argument("--static", action="store_true", help="Publish an ordinary standalone static directory")
        action.add_argument("--details", action="store_true", help="Show the pinned directory for review files")
        action.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                            help="Confidence cutoff for threshold-based review (default: %(default)s)")
        action.add_argument("--topic-review", choices=("all", "threshold"), default="all",
                            help="Review all theme fields or apply the confidence cutoff (default: %(default)s)")
        action.add_argument("--report-month", metavar="YYYY-MM", help="Focus month for the sample overview PDF")
        action.add_argument("--gold", type=Path, help="Write metrics.json using this evaluation JSONL")
        if name == "build":
            action.add_argument("--review-audit", type=Path, help="Build a private dashboard from a review audit")
        else:
            action.set_defaults(review_audit=None)
        action.set_defaults(handler=_build)

    score = commands.add_parser("evaluate", help="Score predictions against source-checked annotations")
    score.add_argument("--predictions", type=Path, default=Path("build/letters.jsonl"))
    score.add_argument("--gold", type=Path, default=GOLD)
    score.add_argument("--source", type=Path, help="Matching source JSONL for a product-header baseline")
    score.add_argument("--output", type=Path)
    score.set_defaults(handler=_score)

    review = commands.add_parser("import-review", help="Validate decisions and write a separate review audit")
    review.add_argument("--predictions", type=Path, help="Predictions from the pinned generation used for the queue")
    review.add_argument("--decisions", type=Path, action="append", required=True,
                        help="Completed review queue CSV. Repeat to merge batches.")
    review.add_argument("--prior-audit", type=Path, action="append", default=[],
                        help="Existing audit JSONL to validate and retain. Repeat as needed.")
    review.add_argument("--output", type=Path, required=True, help="New audit JSONL path")
    review.set_defaults(handler=_import_review)

    review_report = commands.add_parser("export-review", help="Export a private CSV of validated analyst decisions")
    review_report.add_argument("--predictions", action=_StoreOnce, type=Path, required=True,
                               help="Original letters.jsonl from the reviewed build")
    review_report.add_argument("--audit", action=_StoreOnce, type=Path, required=True, help="Review audit JSONL")
    review_report.add_argument("--output", action=_StoreOnce, type=Path, required=True, help="New private CSV path")
    review_report.set_defaults(handler=_export_review)

    search = commands.add_parser("search", help="Filter warning letters and export the matches")
    search.add_argument("--input", action=_StoreOnce, type=Path,
                        help="Built bundle directory or letters CSV (default: packaged FDA archive)")
    company_search = search.add_mutually_exclusive_group()
    company_search.add_argument("--company", action=_StoreOnce, help="Company text to find")
    company_search.add_argument("--companies", action=_StoreOnce, type=Path, metavar="SUPPLIERS.csv",
                                help="Screen names from a supplier CSV")
    search.add_argument("--supplier-evidence", action="store_true",
                        help="With --companies and --output, include one row per matching or candidate letter")
    search.add_argument("--cfr", action=_StoreOnce, help="Title 21 CFR part, section, or subsection")
    search.add_argument("--category", action=_StoreOnce, help="Exact product category, ignoring case")
    search.add_argument("--start", action=_StoreOnce, metavar="YYYY-MM-DD", help="First issue date, inclusive")
    search.add_argument("--end", action=_StoreOnce, metavar="YYYY-MM-DD", help="Last issue date, inclusive")
    search.add_argument("--output", action=_StoreOnce, type=Path,
                        help="Write to a .csv or .xlsx file instead of printing a table")
    search.set_defaults(handler=search_letters)

    posted = commands.add_parser("posted", help="Export an FDA list by posting date")
    posted.add_argument("--input", action=_StoreOnce, type=Path, required=True, help="FDA list CSV with links")
    posted.add_argument("--start", action=_StoreOnce, required=True, metavar="YYYY-MM-DD",
                        help="First posting date, inclusive")
    posted.add_argument("--end", action=_StoreOnce, required=True, metavar="YYYY-MM-DD",
                        help="Last posting date, inclusive")
    posted.add_argument("--subject", action="append", default=[], metavar="TEXT",
                        help="Require this text in the subject. Repeat to require all terms.")
    posted.add_argument("--office", action=_StoreOnce, metavar="NAME",
                        help="Match the full issuing office name, ignoring case")
    posted.add_argument("--day-first", action="store_true",
                        help="Read slash dates in the input CSV as day/month/year")
    posted.add_argument("--keep-link-columns", action="store_true",
                        help="Keep response and closeout link columns even when blank")
    posted.add_argument("--output", action=_StoreOnce, type=Path, required=True, help="Output .csv or .xlsx file")
    posted.set_defaults(handler=posted_letters)

    listing = commands.add_parser("posted-list", help="Export letters from saved FDA list pages")
    listing.add_argument("--input", action="append", type=Path, required=True,
                         help="Checked posted snapshot or saved FDA list JSON file. Repeat for raw pages.")
    listing.add_argument("--start", action=_StoreOnce, required=True, metavar="YYYY-MM-DD",
                         help="First posting date, inclusive")
    listing.add_argument("--end", action=_StoreOnce, required=True, metavar="YYYY-MM-DD",
                         help="Last posting date, inclusive")
    listing.add_argument("--subject", action="append", default=[], metavar="TEXT",
                         help="Require this text in the subject. Repeat to require all terms.")
    listing.add_argument("--saved-at", action=_StoreOnce, metavar="TIMESTAMP",
                         help="When the FDA pages were saved, as ISO 8601 with a time zone (XLSX only)")
    listing.add_argument("--keep-link-columns", action="store_true",
                         help="Keep response and closeout link columns even when blank")
    listing.add_argument("--output", action=_StoreOnce, type=Path, required=True, help="Output .csv or .xlsx file")
    listing.set_defaults(handler=posted_list)

    snapshot = commands.add_parser("posted-snapshot", help="Check saved FDA list coverage and save one JSON snapshot")
    snapshot.add_argument("--input", action="append", type=Path, required=True,
                          help="Saved FDA list JSON file. Repeat in page order.")
    snapshot.add_argument("--offset", action="append", required=True, metavar="ROW",
                          help="Starting row of each page, with the first at 0. Repeat for each --input.")
    snapshot.add_argument("--start", action=_StoreOnce, required=True, metavar="YYYY-MM-DD",
                          help="First posting date to cover, inclusive")
    snapshot.add_argument("--end", action=_StoreOnce, required=True, metavar="YYYY-MM-DD",
                          help="Last posting date to cover, inclusive")
    snapshot.add_argument("--saved-at", action=_StoreOnce, required=True, metavar="TIMESTAMP",
                          help="When the FDA pages were saved, as ISO 8601 with a time zone")
    snapshot.add_argument("--list-url", action=_StoreOnce, metavar="URL",
                          help="Source address (defaults to the FDA Warning Letters list)")
    snapshot.add_argument("--output", action=_StoreOnce, type=Path, required=True, help="Output .json snapshot")
    snapshot.set_defaults(handler=posted_snapshot)

    changes = commands.add_parser("posted-changes", help="Compare two posted snapshots and carry over follow-up details")
    changes.add_argument("--current", action=_StoreOnce, type=Path, required=True, help="Current posted snapshot JSON")
    changes.add_argument("--previous", action=_StoreOnce, type=Path, required=True, help="Previous posted snapshot JSON")
    changes.add_argument("--tracking", action=_StoreOnce, type=Path, required=True, help="Follow-up CSV keyed by letter URL")
    changes.add_argument("--tracked-only", action="store_true",
                         help="Include changes only for letters matched to the tracking CSV")
    changes.add_argument("--subject", action="append", default=[], metavar="TEXT",
                         help="Require this text in the subject. Repeat to require all terms.")
    changes.add_argument("--output", action=_StoreOnce, type=Path, required=True, help="Output .csv or .xlsx file")
    changes.set_defaults(handler=posted_changes)

    refresh = commands.add_parser("collect", help="Collect and cache public FDA letters")
    refresh.add_argument("--start", type=date.fromisoformat, help="First issue date for archive collection")
    refresh.add_argument("--end", type=date.fromisoformat, help="Last issue date for archive collection")
    refresh.add_argument("--urls", type=Path, help="UTF-8 file of FDA warning letter URLs")
    refresh.add_argument("--url-format", action=_StoreOnce, choices=("text", "csv"),
                         help="Input format for --urls (default: text, one URL per line)")
    refresh.add_argument("--details", action="store_true", help="Show URL-list results as CSV after the summary")
    refresh.add_argument("--cache", type=Path, default=Path(".cache/fda"),
                         help="Cache directory (default: %(default)s)")
    refresh.add_argument("--pacing-dir", type=Path, help="Shared project-local FDA host pacing directory")
    refresh.add_argument("--reviewed-names", type=Path, help="Private reviewed-name configuration JSON")
    refresh.add_argument("--output", type=Path, default=COLLECTED_SNAPSHOT,
                         help="Source JSONL path (default: %(default)s)")
    refresh.add_argument("--manifest", type=Path, default=COLLECTED_MANIFEST,
                         help="Source manifest path (default: %(default)s)")
    refresh.add_argument("--limit", type=int, help="Maximum archive letter targets (default: 120)")
    refresh.set_defaults(handler=_collect)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if (argv is None and args.command in {"search", "export-review", "posted", "posted-changes", "collect"}
            and isinstance(sys.stdout, TextIOWrapper) and sys.stdout.errors == "strict"):
        # Keep the console encoding and escape characters it cannot display.
        sys.stdout.reconfigure(errors="backslashreplace")
    if args.command == "collect":
        archive_options = ("start", "end", "limit")
        if args.urls is not None and any(getattr(args, option) is not None for option in archive_options):
            parser.error("collect --urls cannot be combined with --start, --end, or --limit")
        if args.urls is None:
            if args.url_format is not None:
                parser.error("collect --url-format requires --urls")
            missing = [f"--{option}" for option in ("start", "end") if getattr(args, option) is None]
            if missing:
                parser.error(f"the following arguments are required: {', '.join(missing)}")
    try:
        return args.handler(args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.exit(1, f"docai: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
