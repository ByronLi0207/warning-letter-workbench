# Analyst runbook

## Open the offline table

The sample covers 119 of 1,875 FDA archive entries with issue dates from December 2023 through November 2026. Download the repository and open your local `docs/index.html` in a browser. The page works offline.

![The letter table with filters for company, CFR citation, product category and issue date](../media/workbench.png)

## What is in the build

| File | Contents |
| --- | --- |
| `index.html` | The table above. Filter by company, CFR section, category or date. Click a company to see the evidence for each field. |
| `letters.csv` | One row per letter, for a spreadsheet or database. |
| `letters.jsonl` | Every field with its evidence passages, confidence and review flag. The format is in `letter.schema.json`. |
| `review-queue.csv` | One row per flagged field, lowest confidence first. |
| `sample-overview.pdf` | Sample coverage, monthly counts and the most cited sections. |

Use Download filtered letters CSV to share the matching rows, including 21 CFR citations and any available FDA links. Download full sample CSV saves all sampled letters.

To open an example citation in your local page, append `#record=0b326c0c6e679768&field=cfr` to the browser address for `docs/index.html`.

## Rebuild the bundled sample

1. Install uv and use Python 3.11 or newer. Use macOS or Linux for source collection and the full test suite, both of which use POSIX file locking.
2. From the repository root, run `uv run --locked docai demo`.
3. Open `build/index.html`. Use the company field, CFR filter, category selector, or date inputs. Open an individual result to see field evidence and the FDA source.
4. Open `build/sample-overview.pdf` and confirm the issue-date window and number of archive records.
5. Run `uv run docai evaluate --source data/fda_letters.jsonl` to inspect per-field scores on the frozen sample.

For a repeat build from installed dependencies, run `uv run --no-sync --offline docai demo`. For a clean verification, follow `uv sync --locked` with `bash scripts/ci.sh`.

Build outputs activate together. Open the dashboard through the launcher, or run the build with `--details` to find the pinned generation directory for multi-file reads. Use `--static` to create a flat directory for viewing or copying as a standalone bundle.

The demo prints:

```text
Extracted 119 letters, routed 147 fields to review.
Open build/index.html in your browser.
```

Add `--details` to `demo` or `build` to see the fixed directory for matching review files. Both commands exit with status 2 for unsupported options.

## Collect letters by date

Wait for `collect` to finish before running `build`.

```sh
uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 24
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json \
  --output build/refresh --report-month 2026-11
```

The collector follows fda.gov's robots policy and waits at least 30 seconds between requests. A fresh collection of 24 letters takes about 14 minutes or longer, including the archive pages. Run the same command to resume after an interruption. Use a new `--cache` directory to fetch an updated archive.

The [analyst runbook](#triage-fields) shows how to merge reviewed decisions into a private build.

## Collect a list of FDA links

Use a UTF-8 text file with one HTTPS FDA warning letter URL per line. Blank lines are ignored.
Run this example with two public FDA letters from the cloned repository root.

```sh
uv run docai collect --urls examples/urls.txt
```

```text
Collected 2 of 2 URL-list entries.
```

Add `--details` for a CSV after the summary with file, line, column, source URL, status and reason. The command exits with status 1 if any entry is invalid, failed or skipped.

Successful letters go to `build/source/fda_letters.jsonl` with `build/source/source_manifest.json`. Run the `build` command above with `--output build/targets` and omit `--report-month`. Use `--input build/targets` with `search`.

## Search for matching letters

Search a built bundle with `--input build` or pass a letters CSV directly. This example uses fictional records.

Use a UTF-8 CSV with `company`, `letter_date`, `category`, and `cfr` headers. Write dates as `YYYY-MM-DD`, separate CFR citations with `|`, and quote cells that contain commas. Leave missing values blank and keep the column separators.

```sh
uv run docai search --input examples/warning-letters.csv --company "Cedar Inlet" \
  --cfr "21 CFR 111.70" --category "Dietary supplements" \
  --start 2025-01-01 --end 2025-03-31
```

```text
Issue date  Company                      Category             21 CFR
2025-03-20  Cedar Inlet Nutrition LLC    Dietary supplements  111.70
2025-01-07  Cedar Inlet Nutrition, Inc.  Dietary supplements  111.70 | 111.75
Matched 2 of 6 letters.
```

Company text matches anywhere in the name, category names match exactly, and both ignore case. Dates include both endpoints. A CFR part matches sections in that part.

Add `--output matches.csv` or `--output matches.xlsx` to export all source columns for the matching letters.

## Check extraction scores

Measured on 64 letters with reference labels. The labels were produced with AI assistance and checked against the source text; they have not had an independent human review.

| Field | Precision | Recall |
| --- | ---: | ---: |
| Company, issue date, issuing office | 100.0% | 100.0% |
| Product category | 92.2% | 92.2% |
| 21 CFR citations | 100.0% | 99.6% |
| Violation themes | 88.0% | 70.0% |

The first row measures values copied from FDA metadata. The theme scores count individual labels. The complete theme set matched on 11 of 64 letters (17.2%). Every theme field goes to the review queue by default. [Evaluation method](../eval/README.md)

Run evaluation after the demo:

```sh
uv run docai evaluate --source data/fda_letters.jsonl
```

## Serve a public generation locally

Run these commands from the repository root in a shell after building the demo. `PUBLIC_BUNDLE` resolves once to the immutable public generation. For a different output directory, use the directory printed by the matching build with `--details`.

```sh
PUBLIC_BUNDLE="$(cd build/.docai-bundles/current && pwd -P)"
uv run --no-sync --offline python -m http.server 8000 \
  --bind 127.0.0.1 --directory "$PUBLIC_BUNDLE"
```

Open `http://127.0.0.1:8000/`. Keep completed queues, review audits and private dashboards in an analyst directory outside the served generation. The prebuilt `docs/index.html` also opens directly in a browser.

## Refresh from FDA

Choose a closed issue-date range and a dedicated cache for a new archive snapshot. FDA listing and letter requests share the same request interval, including across caches in the same project. Use one shared project-local `--pacing-dir` when coordinating refreshes from separate working directories. Set the letter target count with `--limit`.

```sh
uv run --locked docai collect \
  --start 2026-10-01 --end 2026-11-30 --limit 24 \
  --cache .cache/fda/2026-11 \
  --output build/2026-11-source/fda_letters.jsonl \
  --manifest build/2026-11-source/source_manifest.json

SOURCE_VERSION="$(cd build/2026-11-source/.source_manifest.json.snapshots/current && pwd -P)"
uv run --locked docai build \
  --input "$SOURCE_VERSION/fda_letters.jsonl" \
  --manifest "$SOURCE_VERSION/source_manifest.json" \
  --report-month 2026-11 --output build/2026-11 --details
```

The collector stages the corpus, frame and manifest in one version under `.<manifest-name>.snapshots/` beside the manifest. The familiar output paths point through a single version selector. Before publishing, the build verifies the frame digest, dates and unique identifiers. It also reconciles the selected records with the acquired bodies and failures and replays the draw for new collections. Record `SOURCE_VERSION` and the pinned bundle directory printed by the build when preparing the queue.

An interruption or a host-wide block leaves the previous complete snapshot active. Re-run with the same cache to resume and confirm the manifest now describes the new collection. Retain the complete version and its private source map. For a collection with a private reviewed-name configuration, also pass `--reviewed-names` with its path.

The sample overview focuses on the most recent complete month with sampled letters. The full chart retains every month in the observation window, including months with no sampled letters. Pass `--report-month YYYY-MM` for a different month in the range.

## Triage fields

1. In the dashboard, open **Review queue**. Use the field and routing-reason filters to narrow the work, then download the matching CSV. The full `review-queue.csv` lists one row per flagged field in confidence order. Select the field to open its evidence.
2. Use retained evidence and the original FDA page where a link is shown. An authorized analyst can resolve a protected source using the private collector map. Check whether FDA subsequently posted a response or closeout.
3. In a private copy of the queue, fill in `decision`, `reviewer`, and `reviewed_at`. Use `accept`, `correct`, or `escalate`, an internal reviewer ID, and an ISO timestamp with offset such as `2026-10-30T15:30:00Z`. A correction uses plain text for scalar fields and a JSON array such as `["111.70", "111.75"]` for CFR or themes. Enter the exact token `null` to clear a nullable scalar field. A blank correction cell is invalid. The reviewed CSV leaves a cleared value blank and marks its field as `corrected`. Reviewed JSONL records a JSON null.
4. Use `review_rationale` and `review_reference` to retain the reason for a decision and the passage, page or source you checked. These optional fields remain distinct from extraction evidence. For a synthetic correction, put `["111.70", "111.75"]` in `corrected_value`, `Add the section cited in the supplementary finding.` in `review_rationale`, and `Supplementary finding, paragraph 2` in `review_reference` for a CFR record with decision `correct`.
5. Pair the downloaded queue with `letters.jsonl` from the same immutable generation. Set `PUBLIC_BUNDLE` to the version directory you recorded when downloading the queue. Use the directory in the dashboard URL or the one printed by the matching build with `--details`. The `extraction_fingerprint` binds the review to the original value, evidence, score and method. Keep it unchanged. When moving decisions from an earlier privacy release, reopen and verify the current evidence in the new queue.

```sh
mkdir -m 700 -p build/analyst
uv run --no-sync --offline docai import-review \
  --predictions "$PUBLIC_BUNDLE/letters.jsonl" \
  --decisions build/analyst/first-reviewed-queue.csv \
  --decisions build/analyst/second-reviewed-queue.csv \
  --output build/analyst/merged-audit.jsonl

uv run --no-sync --offline docai build \
  --review-audit build/analyst/merged-audit.jsonl \
  --output build/analyst/private-reviewed
```

Repeat `--prior-audit` to carry forward earlier audit files against that same generation. The merge keeps every original decision and collapses identical copies. A stale decision or a conflict fails the entire import. Resolve a disagreement with the reviewers before creating a new merged audit.

The private build above uses the default frozen source and routing. For data refreshed with the earlier 2026-11 example, rebuild from the saved immutable `SOURCE_VERSION` and the settings used to create the queue:

```sh
uv run --no-sync --offline docai build \
  --input "$SOURCE_VERSION/fda_letters.jsonl" --manifest "$SOURCE_VERSION/source_manifest.json" \
  --threshold 0.78 --topic-review all --report-month 2026-11 \
  --review-audit build/analyst/merged-audit.jsonl --output build/analyst/2026-11-reviewed
```

The private dashboard filters accepted, corrected and unresolved fields. The corrected exports show the effective value and review state. The private PDF counts theme fields still pending or escalated. The audit retains the original value, fingerprint, decision, reviewer and timestamp.

For a direct FDA link, `source_sha256` covers the archived response. For a protected letter, it covers the redacted public record. Check the evidence and retain the version you reviewed.

The default queue includes every theme field because the phrase rules do not reliably detect incomplete sets. At the default cutoff of 0.78, threshold-only routing queues empty theme sets. Compare `routed` and `reviewed_errors` across both policies on the same reference sample.

```sh
uv run docai demo --topic-review threshold --output build/threshold-review
uv run docai evaluate --predictions build/threshold-review/letters.jsonl \
  --source data/fda_letters.jsonl --output build/threshold-metrics.json
```

## Prepare a public release

Run these checks in a full Git checkout of the revision you plan to publish. Install Tesseract with the English, Simplified Chinese, Japanese and Korean language packs for the manual screenshot check.

```sh
uv sync --locked
bash scripts/ci.sh
uv run --no-sync --offline python scripts/audit_release.py --tracked --tree build/ci --history --ocr
```

The audit checks the tracked tree, rebuilt bundle, screenshot text and all reachable Git history. Pass `--reviewed-names` with the private configuration path when available. Resolve findings before publishing. Keep private collection history, reviewer decisions, raw response caches and canonical mappings in the internal workspace. [Data reuse notice](../data/README.md)

## Troubleshooting

| Symptom | Check |
| --- | --- |
| An individual letter or redirect is policy-denied | The collector records that URL as unavailable and continues with the selected sample. |
| FDA returns HTTP 403 or repeated HTTP 429 | The collector stops with the prior snapshot active. Inspect the collection log and FDA policy before resuming with the same cache. |
| A review import reports a stale fingerprint | Reopen the matching source and evidence in the current export, then record a fresh decision. |
| Issue date falls outside the manifest window | The build rejects the input before writing artifacts. Fix the source or use its matching manifest. |
| An issue date appears missing | Check the index manifest and the letter issue date. An FDA posting date can be later. |
| A downloaded PDF has no updated month | Build with the new manifest and pass the target `--report-month`. |
| A letter seems under-labeled | Check the source and log a correction. Re-run evaluation on unseen labels before changing the rules. |
