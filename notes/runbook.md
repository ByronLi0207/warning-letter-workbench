# Analyst runbook

## Open the offline table

Open your local `docs/index.html` in a browser. Filter by company, CFR section, category or date, then click a company to see the evidence for each field.

Use Download filtered letters CSV to share the matching rows, including 21 CFR citations and any available FDA links. Download full sample CSV saves all sampled letters.

To open the example citation, append `#record=0b326c0c6e679768&field=cfr` to the address for `docs/index.html` and reload the page. You can also open the full address with the fragment in a new tab.

## What is in the build

| File | Contents |
| --- | --- |
| `index.html` | The offline table and field evidence. |
| `letters.csv` | One row per letter, for a spreadsheet or database. |
| `letters.jsonl` | Every field with its evidence passages, confidence and review flag. The format is in `letter.schema.json`. |
| `review-queue.csv` | One row per flagged field, lowest confidence first. |
| `sample-overview.pdf` | Sample coverage, monthly counts and the most cited sections. |

## Rebuild the bundled sample

1. Install uv and use Python 3.11 or newer. Use macOS or Linux for source collection and the full test suite, both of which use POSIX file locking.
2. From the repository root, run `uv run --locked docai demo`.
3. Open `build/index.html`. Use the company field, CFR filter, category selector, or date inputs. Open an individual result to see field evidence and the FDA source.
4. Open `build/sample-overview.pdf` and confirm the issue-date window and number of archive records.

For a repeat build from installed dependencies, run `uv run --no-sync --offline docai demo`. For a clean verification, follow `uv sync --locked` with `bash scripts/ci.sh`.

The dashboard, exports and report are updated together after a successful build. For a standard build, add `--details` to `demo` or `build` to print the directory containing that run's files. Use `--static` to write files directly into an empty directory or rebuild files previously created with `--static`. Keep analyst files in a separate directory.

```sh
uv run docai demo --details
```

The command starts with the same two lines as `demo`.

```text
Extracted 119 letters, routed 147 fields to review.
Open build/index.html in your browser.
```

With `--details`, record the directory on the last line if you need to reopen the same dashboard and exports after another build.

## Collect letters by date

Collect up to two letters by issue date.

```sh
uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 2
```

```text
FDA archive frame: 101 URLs; selected bodies: 2
FDA bodies: 1 attempted; 1 available
FDA bodies: 2 attempted; 2 available
```

Counts can vary as the FDA archive changes. Run `build` after `collect` succeeds.

```sh
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json \
  --output build/refresh --report-month 2026-11
```

The collector follows fda.gov's robots policy and waits at least 30 seconds between requests. With `--limit 24`, a fresh collection takes about 14 minutes or longer, including the archive pages.

### Refresh from FDA

For a new archive snapshot, add `--cache .cache/fda/2026-11` to the collection command above. Use a new cache for each refresh. Listing and letter requests share the same interval, including across caches in the same project. Use one shared project-local `--pacing-dir` when running refreshes from separate working directories.

After a successful collection, record the source version before building.

```sh
SOURCE_VERSION="$(cd build/source/.source_manifest.json.snapshots/current && pwd -P)"
```

In the build command above, use `--input "$SOURCE_VERSION/fda_letters.jsonl"` and `--manifest "$SOURCE_VERSION/source_manifest.json"`. Add `--details` and save the printed bundle directory with `SOURCE_VERSION` for [triage](#triage-fields).

The collector saves the letter records, the list of eligible records and the manifest together. The build verifies that the list matches the manifest, checks dates and looks for duplicate identifiers. It also checks which selected letters were retrieved and which failed. For new collections, it repeats the sample selection to verify which letters were picked.

An interruption or a host-wide block leaves the previous complete snapshot active. Re-run with the same cache to resume, then check that the manifest describes the new collection. Retain the full version and private source map. Pass `--reviewed-names` on collection if you have a private reviewed-name configuration.

The sample overview uses the most recent complete month with sampled letters. The full chart includes every month in the observation window. Pass `--report-month YYYY-MM` to select another month in that window.

## Prepare a saved FDA list

Use `posted-list` to turn saved FDA listing pages into a UTF-8 CSV for `posted`. Repeat `--input` for each page in the date range. Both posting dates are included. The CSV puts the newest date first and keeps the warning, response, and closeout link addresses. Optional columns with no values are left out. The terminal shows the date range and row count once.

If you need to download the list, open the [FDA Warning Letters list](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters) with the browser developer tools open to Network. Sort by Posted Date with the newest first. Find the `/datatables/views/ajax` request. Use Copy response and save it as a plain `.json` file. Save each page through the first page with a date older than the start date, or through the last page if all dates are newer.

The [example page](../examples/fda-list-example.json) contains five fictional rows, including letters just before and after the requested week. Run these commands from the repository root.

```sh
uv run docai posted-list --input examples/fda-list-example.json \
  --start 2026-12-02 --end 2026-12-08 --output build/posted-list.csv
uv run docai posted --input build/posted-list.csv \
  --start 2026-12-02 --end 2026-12-08 --subject "Medical Device" --output build/device-week.xlsx
```

```text
Saved 3 letters posted from 2026-12-02 through 2026-12-08 (5 input rows across 1 file).
Wrote build/posted-list.csv.
Selected 2 of 3 letters posted from 2026-12-02 through 2026-12-08 (3 input rows).
Wrote build/device-week.xlsx.
```

The workbook lists the December 2–8 posting window and the `Medical Device` subject filter on its Notes sheet. Lag counts calendar days from issue to posting.

| Company and links | Posted date | Issue date | Lag |
| --- | --- | --- | ---: |
| [Example Linden Device Lab](https://example.org/letters/910001) · [Response](https://example.org/responses/910001) | 2026-12-08 | 2026-10-27 | 42 |
| [Example Wren Device Lab](https://example.org/letters/910003) · [Closeout](https://example.org/closeouts/910003) | 2026-12-02 | 2026-11-30 | 2 |

## Make a monthly QA handoff

Use `posted-list` to make a workbook from [saved FDA list pages](#prepare-a-saved-fda-list) in one command. It reads local JSON files. Repeat `--input` for every saved page covering the posting window. Use `--saved-at` to record when you saved the list, with a time zone such as `Z` for UTC. The workbook records the import time separately. Leave out `--saved-at` if the save time is unknown.

The [November example](../examples/fda-november-example.json) has 52 fictional rows. The command selects November postings whose subjects contain both `CGMP` and `Finished Pharmaceuticals`.

```sh
uv run docai posted-list --input examples/fda-november-example.json \
  --start 2026-11-01 --end 2026-11-30 --subject CGMP --subject "Finished Pharmaceuticals" \
  --saved-at 2026-12-09T18:00:00Z --output build/nov-qa.xlsx
```

```text
Selected 8 of 42 letters posted from 2026-11-01 through 2026-11-30 (52 input rows across 1 file).
Wrote build/nov-qa.xlsx.
```

The Letters sheet records the input file, posting window, subject terms, timestamps, counts, and tool version above the table. Lag counts calendar days from issue to posting. Three of the eight selected letters were issued in October. The workbook includes these rows.

| Company and links | Posted date | Issue date | Lag (days) |
| --- | --- | --- | ---: |
| [Example Glintmere Sterile Pharmaceutical Manufacturing and Testing Laboratory](https://example.org/letters/930006) | 2026-11-30 | 2026-11-18 | 12 |
| [Example Wrenstone Dose Lab](https://example.org/letters/930043) · [Response](https://example.org/responses/930043) · [Closeout](https://example.org/closeouts/930043) | 2026-11-03 | 2026-10-27 | 7 |

## Make a posting-date handoff

Use the CSV from [Prepare a saved FDA list](#prepare-a-saved-fda-list) as input to `posted`.

If you already have a UTF-8 CSV for the full period, include `Posted Date`, `Company Name`, and `Warning Letter URL`. You can also include `Letter Issue Date`, `Issuing Office`, `Subject`, `Response Letter URL`, and `Closeout Letter URL`. Headers such as `posted_date`, `letter_date`, and `source_url` also work. The FDA site's XLSX download contains only cell text. For missing link addresses, use the web list.

Dates can use `2026-12-08`, `12/8/2026`, or `Dec 8, 2026`. Quote CSV values that contain commas. Blank rows are ignored.

The [example CSV](../examples/fda-posted-example.csv) contains fictional letters and links. From the repository root, view the available options.

```sh
uv run docai posted --help
```

```text
usage: docai posted [-h] --input INPUT --start YYYY-MM-DD --end YYYY-MM-DD
                    [--subject TEXT] [--keep-link-columns] --output OUTPUT

options:
  -h, --help           show this help message and exit
  --input INPUT        FDA list CSV with links
  --start YYYY-MM-DD   First posting date, inclusive
  --end YYYY-MM-DD     Last posting date, inclusive
  --subject TEXT       Require this text in the subject. Repeat to require all
                       terms.
  --keep-link-columns  Keep response and closeout link columns in CSV even
                       when blank
  --output OUTPUT      Output .csv or .xlsx file
```

Export the letters posted over seven days.

```sh
uv run docai posted --input examples/fda-posted-example.csv \
  --start 2026-12-02 --end 2026-12-08 --output build/posted-week.csv
```

```text
Selected 2 of 2 letters posted from 2026-12-02 through 2026-12-08 (5 input rows).
Wrote build/posted-week.csv.
```

Use `--subject` to narrow a custom date range.

```sh
uv run docai posted --input examples/fda-posted-example.csv \
  --start 2026-12-01 --end 2026-12-08 \
  --subject CGMP --subject "Finished Pharmaceuticals" --output build/posted-range.csv
```

```text
Selected 2 of 3 letters posted from 2026-12-01 through 2026-12-08 (5 input rows).
Wrote build/posted-range.csv.
```

| Company and links | Posted date | Issue date | Lag |
| --- | --- | --- | ---: |
| [Example Aster Lab, LLC](https://example.org/letters/900002) · [Response](https://example.org/responses/900002) | 2026-12-08 | 2026-12-03 | 5 |
| [Example Ridge Lab](https://example.org/letters/900001) · [Closeout](https://example.org/closeouts/900001) | 2026-12-01 | 2026-11-24 | 7 |

The newest posting comes first. Both dates in the range are included. For a weekly run, use seven days such as December 2 through 8. Start the next week on December 9. Lag counts calendar days from issue to posting and stays blank when the issue date is missing.

Leave out `--subject` to export every letter in the range. When given more than once, all terms must appear in the subject, ignoring case.

Use the UTF-8 CSV for reuse. Use `--output build/posted-range.xlsx` to share a workbook with sortable dates and clickable links. Company names, offices and subjects wrap within their cells. The Notes sheet lists the date range and subject terms once.

Both formats omit columns that are blank across all exported letters and keep the standard header when no letters match. For a monthly CSV join on `Warning Letter URL`, add `--keep-link-columns` to `posted` or `posted-list`. This keeps the `Response Letter URL` and `Closeout Letter URL` headers in each CSV.

To [collect the selected letters](#collect-a-list-of-fda-links), copy the `Warning Letter URL` values for real FDA letters into a text file, one link per line.

## Collect a list of FDA links

Use a UTF-8 text file with one HTTPS FDA warning letter URL per line. Blank lines are ignored.
Run this example with two public FDA letters from the cloned repository root.

```sh
uv run docai collect --urls examples/urls.txt
```

```text
Collected 2 of 2 URL-list entries.
```

The [infant formula case](../docs/case-infant-formula.md) uses a list of three letters and exports matches for one subsection.

Add `--details` for a CSV after the summary with file, line, column, source URL, status and reason. When different links lead to the same final FDA letter, the collector keeps one letter and marks the other entries `merged`. The command exits with status 1 if any entry is invalid, failed or skipped.

If the run publishes a snapshot, build and search it with these commands.

```sh
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json --output build/targets &&
uv run docai search --input build/targets --cfr 111.70
```

A run with some successful letters can publish despite individual bad links. The build's `source-manifest.json` keeps the `url_list_counts` for requested, succeeded, failed and skipped entries. Invalid lines count as failed. The `succeeded` count is the number of saved letters. A `merged` count appears when links were combined. Keep the `--details` output for per-line results. For a stopped run, see [Troubleshooting](#troubleshooting) before building.

## Search for matching letters

Search a built bundle such as `build` or `build/targets`, or pass a letters CSV directly. This example combines filters on fictional records.

Use a UTF-8 CSV with `company`, `letter_date`, `category`, and `cfr` headers. Write dates as `YYYY-MM-DD`, separate CFR citations with `|`, and quote cells that contain commas. Leave missing values blank and keep the column separators.

```sh
uv run docai search --input examples/warning-letters.csv --company "Cedar Inlet" \
  --cfr "21 CFR 111.70" --category "Dietary supplements" \
  --start 2025-01-01 --end 2025-03-31
```

Company text matches anywhere in the name, category names match exactly, and both ignore case. Dates include both endpoints. A CFR part matches sections in that part. Use each search option once.

A subsection query checks each letter's citations. The built `letters.csv` retains full section and subsection numbers written with Title 21 CFR. If the CSV has only a section number for a letter, the search lists it as `subsection unknown` for review. The match count includes confirmed citations. Check the original letter for shorthand citations.

Add `--output matches.csv` or `--output matches.xlsx` to export all source columns. When there are candidates to review, the export adds a CFR match status column.

## Check extraction scores

The 64 reference labels are provisional. [Evaluation method](../eval/README.md)

| Field | Precision | Recall |
| --- | ---: | ---: |
| Company, issue date, issuing office | 100.0% | 100.0% |
| Product category | 92.2% | 92.2% |
| 21 CFR citations | 100.0% | 99.6% |
| Violation themes | 88.0% | 70.0% |

The first row measures values copied from FDA metadata. The theme scores count individual labels. The complete theme set matched on 11 of 64 letters (17.2%). Every theme field goes to the review queue by default.

Run evaluation after the demo:

```sh
uv run docai evaluate --source data/fda_letters.jsonl
```

The output also includes exact-match rates, review coverage, a product-header baseline and recall for each theme. Add `--output build/metrics.json` to save the full results as JSON.

## Serve the dashboard locally

Run these commands from the repository root in a shell after building the demo. `PUBLIC_BUNDLE` points to the directory for the current dashboard build. The server continues using that directory if you run another build. To serve a different build, use the directory printed when you ran that build with `--details`.

```sh
PUBLIC_BUNDLE="$(cd build/.docai-bundles/current && pwd -P)"
uv run --no-sync --offline python -m http.server 8000 \
  --bind 127.0.0.1 --directory "$PUBLIC_BUNDLE"
```

Open `http://127.0.0.1:8000/`. Keep completed queues, review audits and private dashboards in a separate analyst directory outside the directory served by the web server. The prebuilt `docs/index.html` also opens directly in a browser.

## Triage fields

1. In the dashboard, open **Review queue**. Use the field and routing-reason filters to narrow the work, then download the matching CSV. The full `review-queue.csv` lists one row per flagged field in confidence order. Select the field to open its evidence.
2. Use retained evidence and the original FDA page where a link is shown. An authorized analyst can resolve a protected source using the private collector map. Check whether FDA subsequently posted a response or closeout.
3. In a private copy of the queue, fill in `decision`, `reviewer`, and `reviewed_at`. Use `accept`, `correct`, or `escalate`, an internal reviewer ID, and an ISO timestamp with offset such as `2026-10-30T15:30:00Z`. A correction uses plain text for scalar fields and a JSON array such as `["111.70", "111.75"]` for CFR or themes. Enter the exact token `null` to clear a nullable scalar field. A blank correction cell is invalid. The reviewed CSV leaves a cleared value blank and marks its field as `corrected`. Reviewed JSONL records a JSON null.
4. Use `review_rationale` and `review_reference` to retain the reason for a decision and the passage, page or source you checked. These optional fields remain distinct from extraction evidence. For a synthetic correction, put `["111.70", "111.75"]` in `corrected_value`, `Add the section cited in the supplementary finding.` in `review_rationale`, and `Supplementary finding, paragraph 2` in `review_reference` for a CFR record with decision `correct`.
5. Pair the downloaded queue with `letters.jsonl` from the same dashboard build. Set `PUBLIC_BUNDLE` to the directory in the dashboard URL or the one printed by the matching build with `--details`. Keep `extraction_fingerprint` unchanged so the importer can match the decision to the original value, evidence, score and method. If the redactions changed since an earlier review, verify the evidence in the new queue before recording those decisions again.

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

Repeat `--prior-audit` to carry forward earlier audit files for the same dashboard build. The merge keeps every original decision and collapses identical copies. A stale decision or a conflict fails the entire import. Resolve a disagreement with the reviewers before creating a new merged audit.

The private build above uses the default frozen source and routing. For data from the [refresh example](#refresh-from-fda), set `SOURCE_VERSION` to the saved source directory before running this command. Use the routing settings from the build that created the queue.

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

Maintainers run these checks in a full Git checkout of the revision they plan to publish. Earlier collection history contains personal details. Install Tesseract with the English, Simplified Chinese, Japanese and Korean language packs for the manual screenshot check.

```sh
uv sync --locked
bash scripts/ci.sh
uv run --no-sync --offline python scripts/audit_release.py --tracked --tree build/ci --history --ocr
```

The audit checks the tracked tree, rebuilt bundle, screenshot text and all reachable Git history. Resolve findings before publishing. Keep private collection history, reviewer decisions, raw response caches and canonical mappings in the internal workspace. [Data reuse notice](../data/README.md)

### Private reviewed-name configuration

Check the source data for personal details before publishing a refresh. The collector and release audit both check for names in context. For source refreshes and release audits, pass `--reviewed-names` with the path to the private reviewed-name JSON when available. The offline demo and public CI use the frozen redacted records and the public contextual checks.

Keep the reviewed-name JSON beside the source cache, outside the release tree, with owner-only permissions. It holds a random 32-byte `key` and a nonempty list of `fingerprints`, both encoded as 64-character hex values. A fingerprint is HMAC-SHA-256 of the raw SHA-256 digest of the normalized spelling, under the private key. Normalize spellings by case-folding each of two to six letter tokens and joining them with one space before UTF-8 encoding. Keep the key and matching data in the collection workspace.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| An individual letter or redirect is policy-denied | The collector records that URL as unavailable and continues with the selected sample. |
| FDA returns HTTP 403 or repeated HTTP 429 during archive collection | The command exits with an error and keeps the prior snapshot active. Check FDA policy before resuming with the same cache. |
| FDA returns HTTP 403 or repeated HTTP 429 during URL-list collection | The command exits with status 1 and keeps the prior snapshot active. Use `--details` on the collection command to see the failed link and any skipped entries. Check FDA policy before resuming with the same cache. |
| A review import reports conflicting CSV headers | Reconcile the values in the named columns and keep the original spelling from the queue. |
| A review import reports a stale fingerprint | Reopen the matching source and evidence in the current export, then record a fresh decision. |
| Issue date falls outside the manifest window | The build rejects the input before writing artifacts. Fix the source or use its matching manifest. |
| An issue date appears missing | Check the index manifest and the letter issue date. An FDA posting date can be later. |
| A downloaded PDF has no updated month | Build with the new manifest and pass the target `--report-month`. |
| A letter seems under-labeled | Check the source and log a correction. Re-run evaluation on unseen labels before changing the rules. |

## Known limitations

- **Sampling and reporting.** These results describe the frozen sample from the observed FDA archive frame. Posting lags, live index pagination, acquisition failures and reliance on available HTML bodies affect coverage. The [sample overview (PDF)](../docs/sample-overview.pdf) shows counts within the sample by issue month.
- **Issue-date framing.** A source warning letter reflects FDA allegations at the date of issue. Responses, corrections, amendments and closeouts can change its status. A warning letter count has no inspected-firm denominator.
- **Source formats.** The collector parses public FDA HTML. Scanned attachments, image-only letters, tables with nonstandard layout and future template changes can leave values or evidence incomplete.
- **Product classification.** The category field assigns one primary label. Multi-product and marketing-claim letters can support several interpretations.
- **Citations.** The extractor preserves Title 21 parts and sections, rolls up subsections and skips broad ranges beyond their stated endpoints. An isolated shortened reference can be ambiguous. A reference can define a term, explain jurisdiction, or support an allegation, so counts need that context.
- **Themes.** Topic rules can miss paraphrases or attribute standard language to a finding. Evidence snippets provide context for triage. A field can require review even when its empty value is correct.
- **Confidence and evaluation.** All theme fields enter the default queue. Category and CFR disagreements can still pass the confidence cutoff. Metadata fidelity is measured against published metadata. Revised rules are measured on the same reference set used for the first release. An independent human and template-separated evaluation is pending.
- **Review state.** The dashboard serves a static snapshot. The decision importer writes a separate audit overlay matched to the record ID, response digest, field and extraction fingerprint.
- **Source privacy.** Recognized personal names and contact patterns are redacted. Five letters appear under aliases without FDA links. Finding the originals requires an authorized private map. Protected FDA links, canonical sample ranks and raw-response digests stay private. Published dates and retained passages can still permit linkage. Refreshes require another source-level privacy check.
