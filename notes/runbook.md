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

1. Install uv and use Python 3.11 or newer. Use macOS or Linux for source collection and the full test suite.
2. From the repository root, run `uv run --locked docai demo`.
3. Open `build/index.html`. Use the company field, CFR filter, category selector, or date inputs. Open an individual result to see field evidence and the FDA source.
4. Open `build/sample-overview.pdf` and confirm the issue-date window and number of archive records.

For a repeat build from installed dependencies, run `uv run --no-sync --offline docai demo`.

The dashboard, exports and report update together after a successful build. Add `--details` to `demo` or `build` to print the directory containing that run's files. Keep analyst files in a separate directory.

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

For a new archive snapshot, add `--cache .cache/fda/2026-11` to the collection command above. Use a fresh folder for saved downloads on each refresh. In the same project, requests for the FDA list and individual letters share a 30-second minimum wait, even across download folders. If you run refreshes from different working folders, point `--pacing-dir` to the same folder within the project each time.

After a successful collection, record the source version before building.

```sh
SOURCE_VERSION="$(cd build/source/.source_manifest.json.snapshots/current && pwd -P)"
```

In the build command above, use `--input "$SOURCE_VERSION/fda_letters.jsonl"` and `--manifest "$SOURCE_VERSION/source_manifest.json"`. Add `--details` and save the printed bundle directory with `SOURCE_VERSION` for [triage](#triage-fields).

The build checks the collected files before it writes results. It stops if an issue date falls outside the requested range or a letter ID appears twice.

An interruption or a host-wide block leaves the previous complete snapshot active. Re-run with the same cache to resume, then check that the manifest describes the new collection. Retain the full version and private source map. Pass `--reviewed-names` on collection if you have a [private reviewed-name configuration](#private-reviewed-name-configuration).

The sample overview uses the most recent complete month with sampled letters. The full chart includes every month in the observation window. Pass `--report-month YYYY-MM` to select another month in that window.

## Prepare a saved FDA list

Use `posted-list` to turn saved FDA listing pages into a UTF-8 CSV for `posted`. Repeat `--input` for each page in the date range. Both posting dates are included. The CSV puts the newest date first and keeps the warning, response, and closeout link addresses. Optional columns with no values are left out. The terminal shows the date range and row count once.

To download the list, open the [FDA Warning Letters list](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters) with the browser developer tools open to Network. Clear filters and sort by Posted Date with the newest first. Use Copy response on each `/datatables/views/ajax` request and save it as plain UTF-8 JSON. Record the request's `start` value for each page and the time you saved the list. Start at offset 0 and save consecutive pages until you see a posting older than your start date or reach the end of the list.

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
| [Example Linden Device Lab](https://example.org/letters/910001), [Response](https://example.org/responses/910001) | 2026-12-08 | 2026-10-27 | 42 |
| [Example Wren Device Lab](https://example.org/letters/910003), [Closeout](https://example.org/closeouts/910003) | 2026-12-02 | 2026-11-30 | 2 |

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
| [Example Wrenstone Dose Lab](https://example.org/letters/930043), [Response](https://example.org/responses/930043), [Closeout](https://example.org/closeouts/930043) | 2026-11-03 | 2026-10-27 | 7 |

## Save a checked snapshot and compare follow-up changes

Use `posted-snapshot` on [saved FDA list pages](#prepare-a-saved-fda-list). Pair each `--input` with its recorded `--offset` in page order. The command checks the offsets, list counts and descending posting dates, then saves the original rows with the source address, UTC save time, page count and coverage dates. The inclusive window is checked as of the save time. Use an end date on or before the UTC save date. The source defaults to the FDA Warning Letters list and can be supplied with `--list-url`.

The two November pages and the prior page in `examples/` are fictional FDA-format data. The current pages contain 52 rows and go back past October 25. Save them as one file, then pass that file to `posted-list`. The workbook uses the snapshot's save time.

```sh
uv run docai posted-snapshot \
  --input examples/fda-november-page-1-example.json --offset 0 \
  --input examples/fda-november-page-2-example.json --offset 26 \
  --start 2026-10-25 --end 2026-11-30 --saved-at 2026-12-09T18:00:00Z \
  --output build/nov-snapshot.json
uv run docai posted-list --input build/nov-snapshot.json \
  --start 2026-11-01 --end 2026-11-30 --subject CGMP --subject "Finished Pharmaceuticals" \
  --output build/nov-qa-from-snapshot.xlsx
```

```text
Covered postings from 2026-10-25 through 2026-11-30 (52 raw rows across 2 pages). Oldest posting: 2026-10-24. Reached the end of the list.
Wrote build/nov-snapshot.json.
Selected 8 of 42 letters posted from 2026-11-01 through 2026-11-30 (52 input rows across 1 file).
Wrote build/nov-qa-from-snapshot.xlsx.
```

For follow-up, save both versions far enough back to include the oldest letters you still track. The comparison checks for new letters in the current posting window. It also checks for newly filled response or closeout links on letters present in both snapshots through the current end date, including earlier postings. New letters carry their available links. For a letter present in both snapshots, the report shows the links added to previously empty cells. If the prior page ends partway through a date, unmatched letters on that date and earlier are reported as skipped.

Use a UTF-8 tracking CSV with one row per `Warning Letter URL` and columns called `Owner` and `Disposition`. Copy the full original link address. Matching ignores capitalization in the hostname. If the path has no match, the command tries adding or removing a single trailing slash and uses that match if it identifies one letter. Warnings list tracking rows without a match in the full current snapshot. Subject and date filters apply to the change report. The [fictional tracking example](../examples/fda-followup-example.csv) uses team names as owners.

`Letter URL` and `Source URL` are fallbacks for `Warning Letter URL`, `Assigned To` for `Owner`, and `Status` for `Disposition`. An optional `Case ID` column carries internal identifiers into the report as text, including leading zeros.

```sh
uv run docai posted-snapshot --input examples/fda-prior-page-example.json --offset 0 \
  --start 2026-10-25 --end 2026-11-25 --saved-at 2026-11-25T18:00:00Z \
  --output build/prior-snapshot.json
uv run docai posted-changes --previous build/prior-snapshot.json --current build/nov-snapshot.json \
  --tracking examples/fda-followup-example.csv --subject CGMP --subject "Finished Pharmaceuticals" \
  --output build/nov-changes.xlsx
```

```text
Covered postings from 2026-10-25 through 2026-11-25 (41 raw rows across 1 page). Oldest posting: 2026-10-24. Reached the end of the list.
Wrote build/prior-snapshot.json.
Found 1 new letter, 1 new response, 1 new closeout across 3 letters.
Wrote build/nov-changes.xlsx.
```

The workbook records settings above the table and keeps the original addresses as clickable links. Use a `.csv` output filename when you need the full URLs in plain cells for a join. Both formats omit fields that are empty across all matches.

| Warning letter | Posted date | Change | Owner | Disposition |
| --- | --- | --- | --- | --- |
| [930006](https://example.org/letters/930006) | 2026-11-30 | New letter | | |
| [930027](https://example.org/letters/930027) | 2026-11-14 | New response | QA Operations | Review dissolution investigation |
| [930050](https://example.org/letters/930050) | 2026-10-29 | New closeout | QA Compliance | Confirm closeout and archive |

For a docket handoff, add `--tracked-only` to limit rows and change counts to letters matched to the tracking CSV. Use the snapshots above and the [example docket export](../examples/docket-tracking.csv).

```sh
uv run docai posted-changes --previous build/prior-snapshot.json --current build/nov-snapshot.json \
  --tracking examples/docket-tracking.csv --tracked-only --subject CGMP \
  --subject "Finished Pharmaceuticals" --output build/docket-week.xlsx
```

```text
Found 0 new letters, 1 new response, 1 new closeout across 2 letters.
Wrote build/docket-week.xlsx.
```

In the December 2 to 8 device handoff, the [tracking export](../examples/fda-device-tracking-example.csv) includes both standard and fallback headers. The response and closeout rows carry case IDs `001045` and `001046` with the standard owner and disposition values.

```sh
uv run docai posted-snapshot --input examples/fda-device-prior-example.json --offset 0 \
  --start 2026-11-15 --end 2026-12-01 --saved-at 2026-12-02T18:00:00Z --output build/device-prior.json
uv run docai posted-snapshot --input examples/fda-device-current-example.json --offset 0 \
  --start 2026-12-02 --end 2026-12-08 --saved-at 2026-12-09T18:00:00Z --output build/device-current.json
uv run docai posted-changes --previous build/device-prior.json --current build/device-current.json \
  --tracking examples/fda-device-tracking-example.csv --subject "Medical Device" --output build/device-changes.xlsx
```

```text
Found 2 new letters, 1 new response, 1 new closeout across 4 letters.
Wrote build/device-changes.xlsx.
```

## Make a posting-date handoff

Use the CSV from [Prepare a saved FDA list](#prepare-a-saved-fda-list) as input to `posted`.

If you already have a UTF-8 CSV for the full period, include `Posted Date`, `Company Name`, and `Warning Letter URL`. You can also include `Letter Issue Date`, `Issuing Office`, `Subject`, `Response Letter URL`, and `Closeout Letter URL`. Headers such as `posted_date`, `letter_date`, `source_url`, `Date Posted`, `Date Issued`, and `Warning Letter Link` also work. The FDA site's XLSX download contains only cell text. For missing link addresses, use the web list.

Save the workbook as **CSV UTF-8 (Comma delimited)**. Slash dates use U.S. month/day/year by default (`12/8/2026` is December 8). Add `--day-first` for a CSV whose slash dates use day/month/year. ISO dates and English month names such as `Dec 8, 2026` work in either mode. Standard date headers take precedence over fallback date headers. Quote CSV values that contain commas. Blank rows are ignored.

The [example CSV](../examples/fda-posted-example.csv) contains fictional letters and links. From the repository root, view the available options.

```sh
uv run docai posted --help
```

```text
usage: docai posted [-h] --input INPUT --start YYYY-MM-DD --end YYYY-MM-DD
                    [--subject TEXT] [--office NAME] [--day-first]
                    [--keep-link-columns] --output OUTPUT

options:
  -h, --help           show this help message and exit
  --input INPUT        FDA list CSV with links
  --start YYYY-MM-DD   First posting date, inclusive
  --end YYYY-MM-DD     Last posting date, inclusive
  --subject TEXT       Require this text in the subject. Repeat to require all
                       terms.
  --office NAME        Match the full issuing office name, ignoring case
  --day-first          Read slash dates in the input CSV as day/month/year
  --keep-link-columns  Keep response and closeout link columns even when blank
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
| [Example Aster Lab, LLC](https://example.org/letters/900002), [Response](https://example.org/responses/900002) | 2026-12-08 | 2026-12-03 | 5 |
| [Example Ridge Lab](https://example.org/letters/900001), [Closeout](https://example.org/closeouts/900001) | 2026-12-01 | 2026-11-24 | 7 |

The newest posting comes first. Both dates in the range are included. For a weekly run, use seven days such as December 2 through 8. Start the next week on December 9. Lag counts calendar days from issue to posting and stays blank when the issue date is missing.

The [UK veterinary monitoring export](../examples/veterinary-postings-uk.csv) uses day/month/year in both date columns. Supply the posting window in ISO format. The workbook's Notes sheet records the CSV date order.

```sh
uv run docai posted --input examples/veterinary-postings-uk.csv \
  --start 2026-12-02 --end 2026-12-08 --subject "Unapproved New Animal Drugs" \
  --day-first --output build/vet-week.xlsx
```

```text
Selected 3 of 3 letters posted from 2026-12-02 through 2026-12-08 (5 input rows).
Wrote build/vet-week.xlsx.
```

Leave out `--subject` to export every letter in the range. When given more than once, all terms must appear in the subject, ignoring case.

Use the UTF-8 CSV for reuse. Use `--output build/posted-range.xlsx` to share a workbook with sortable dates and clickable links. Company names, offices and subjects wrap within their cells. The Notes sheet lists the date range and filters.

Both formats omit columns that are blank across all exported letters and keep the standard header when no letters match. Add `--keep-link-columns` to `posted` or `posted-list` to retain `Response Letter URL` and `Closeout Letter URL` in CSV and XLSX handoffs even when both columns are empty.

Use `--office` to match the full issuing office name, ignoring case, alongside any subject terms. The [fictional device monitoring export](../examples/device-office-monitoring.csv) has a separate internal `Office` column, which is used as a fallback only when `Issuing Office` is absent.

```sh
uv run docai posted --input examples/device-office-monitoring.csv \
  --start 2026-12-02 --end 2026-12-08 --office "Center for Devices and Radiological Health" \
  --keep-link-columns --output build/device-office-week.xlsx
```

```text
Selected 3 of 5 letters posted from 2026-12-02 through 2026-12-08 (7 input rows).
Wrote build/device-office-week.xlsx.
```

Pass a CSV of real FDA links directly to [the collector](#collect-a-list-of-fda-links).

## Collect a list of FDA links

Use a UTF-8 text file with one HTTPS FDA warning letter URL per line. Blank lines are ignored.
Run this example with two public FDA letters from the cloned repository root.

```sh
uv run docai collect --urls examples/urls.txt
```

```text
Collected 2 of 2 URL-list entries.
```

For a UTF-8 CSV, pass `--url-format csv` and put the links in `Warning Letter URL`. The collector uses `source_url` or `Source URL` if the standard header is absent. The [infant formula evidence intake](../examples/formula-evidence-intake.csv) uses the three public letters in the [infant formula case](../docs/case-infant-formula.md).

```sh
uv run docai collect --urls examples/formula-evidence-intake.csv --url-format csv
```

```text
Collected 3 of 3 URL-list entries.
```

Add `--details` for a CSV after the summary with file, physical line, column, source URL, status and reason. In CSV inputs, the column is the field number. When different links lead to the same final FDA letter, the collector keeps one letter and marks the other entries `merged`. The command exits with status 1 if any entry is invalid, failed or skipped.

If the run publishes a snapshot, build and search it with these commands.

```sh
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json --output build/targets &&
uv run docai search --input build/targets --cfr 111.70
```

A run with some successful letters can publish despite individual bad links. The build's `source-manifest.json` keeps the `url_list_counts` for requested, succeeded, failed and skipped entries. Invalid lines count as failed. The `succeeded` count is the number of saved letters. A `merged` count appears when links were combined. Keep the `--details` output for per-line results. For a stopped run, see [Troubleshooting](#troubleshooting) before building.

## Search for matching letters

Omit `--input` to search the included FDA archive snapshot by company, issue date, or CFR citation. Use `--input build` to search the demo sample for evidence passages, or pass your own letters CSV as in this example.

Use a comma-delimited UTF-8 CSV with `company`, `letter_date`, `category`, and `cfr` headers. `Company Name`, `Issue Date`, `Product Category`, and `CFR Citations` also work when their standard headers are absent. Export issue dates as `YYYY-MM-DD` without a time, separate CFR citations within a cell with `|` or `;`, and quote cells that contain commas. Use a period in section numbers and keep adjacent digits together. Leave missing values blank and keep the column separators.

```sh
uv run docai search --input examples/warning-letters.csv --company "Cedar Inlet" \
  --cfr "21 CFR 111.70" --category "Dietary supplements" \
  --start 2025-01-01 --end 2025-03-31
```

Company text matches anywhere in the name and handles apostrophe and punctuation variants and abbreviations such as `Labs` for `Laboratories`. Category names match exactly, and both filters ignore case. Dates include both endpoints. A date filter excludes rows with a blank issue date. A CFR part matches sections in that part. Use each search option once.

A subsection query checks each letter's citations. The built `letters.csv` retains full section and subsection numbers written with Title 21 CFR. If the CSV has only a section number for a letter, the search lists it as `subsection unknown` for review. The printed match count covers confirmed citations only. Check the original letter for shorthand citations.

Add `--output matches.csv` or `--output matches.xlsx` to export all source columns. The XLSX file makes HTTPS addresses in `source_url` or `Source URL` clickable. When there are candidates to review, the export includes them and marks rows as `matched` or `subsection unknown` in a CFR match status column.

The [weekly specifications review export](../examples/supplement-qa-export.csv) keeps its semicolon-separated citations and internal review IDs in the handoff.

```sh
uv run docai search --input examples/supplement-qa-export.csv --cfr "21 CFR 111.70(e)" \
  --category "Dietary supplements" --start 2026-12-02 --end 2026-12-08 \
  --output build/supplement-review.xlsx
```

```text
Subsection unknown for 111.70(e) in 1 section-level candidate.
Matched 2 of 7 letters.
Wrote build/supplement-review.xlsx.
```

### Screen a supplier list

Pass a comma-delimited UTF-8 CSV export to `--companies`. The command reports the selected header and uses `company` first, then a single company, supplier, or vendor name alias. Screening compares normalized whole names with common legal suffixes removed. File output keeps the original columns and adds a `match` column. A CFR subsection search marks suppliers with only section-level evidence as `subsection unknown` and counts only confirmed matches.

```sh
uv run docai search --input build --companies suppliers.csv
```

With `Supplier Name` containing `Nature's Elements` and `West Coast Labs`, the demo sample produces this result.

```text
Supplier Name      match
Nature's Elements  match
West Coast Labs    match
Using supplier column 'Supplier Name'.
Matched 2 of 2 suppliers against 119 letters.
```

Add `--supplier-evidence` with `--output` for one row per matching or subsection-candidate letter, with its recipient, issue date, and source address. Suppliers without a hit keep one row with blank evidence, and XLSX makes HTTPS evidence addresses clickable.

```sh
uv run docai search --companies examples/seafood-supplier-register.csv --cfr 123 \
  --supplier-evidence --output build/seafood-supplier-evidence.xlsx
```

```text
Using supplier column 'company'.
Matched 2 of 3 suppliers against 1875 letters.
Archive dates 2023-12-01 to 2026-11-30. 72 recipients withheld. 63 letters lack citation source text.
Wrote build/seafood-supplier-evidence.xlsx.
```

### Search the archive

The included index covers the 1,875 entries observed from December 2023 through November 2026. A blank CFR cell can reflect an unavailable letter body or a body with no extracted 21 CFR citation. Category and evidence review are available in the [sample bundle](#rebuild-the-bundled-sample). [Archive coverage and provenance](../data/README.md)

```sh
uv run docai search --start 2025-01-01 --end 2025-12-31 --cfr 111 --output build/part111-2025.csv
```

```text
Matched 9 of 1875 letters.
Archive dates 2023-12-01 to 2026-11-30. 72 recipients withheld. 63 letters lack citation source text.
Wrote build/part111-2025.csv.
```

## Check extraction scores

The scores use provisional reference labels for 64 letters. Violation themes are labels for the problems FDA describes in a letter. [Evaluation method](../eval/README.md)

| Field | Precision | Recall |
| --- | ---: | ---: |
| Company, issue date, issuing office | 100.0% | 100.0% |
| Product category | 92.2% | 92.2% |
| FDA product heading (category baseline) | 90.6% | 90.6% |
| 21 CFR citations | 100.0% | 99.6% |
| Violation themes | 90.2% | 70.0% |

The first row compares extracted values with the company, issue date and issuing office listed by FDA. The extractor matched 59 of 64 category labels and the FDA heading matched 58 of 64. The extractor alone was correct on one letter (two-sided exact McNemar p = 1.0).

The theme scores count individual labels. The complete theme set matched on 11 of 64 letters (17.2%). The lowest recalls were Other (0/1, 0.0%), Product safety (2/15, 13.3%), Recordkeeping (3/15, 20.0%) and Reporting or registration (7/25, 28.0%).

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
3. In a private copy of the queue, set `decision` to `accept`, `correct`, or `escalate`. Enter an internal ID in `reviewer` and a timestamp with a time zone in `reviewed_at`, such as `2026-10-30T15:30:00Z`. For a correction, fill in `corrected_value`. Type the new company, issue date, issuing office or product category as plain text. Type `null` to clear one of those four fields. For CFR sections or themes, enter a list with square brackets and quotes, such as `["111.70", "111.75"]`.
4. Use `review_rationale` and `review_reference` to retain the reason for a decision and the passage, page or source you checked. These optional fields remain distinct from extraction evidence. For a synthetic correction, put `["111.70", "111.75"]` in `corrected_value`, `Add the section cited in the supplementary finding.` in `review_rationale`, and `Supplementary finding, paragraph 2` in `review_reference` for a CFR record with decision `correct`.
5. Pair the downloaded queue with `letters.jsonl` from the same dashboard build. Set `PUBLIC_BUNDLE` to the folder in the dashboard address or the one printed by the matching build with `--details`. Keep `extraction_fingerprint` unchanged. This code matches your decision to the result you reviewed. If the saved letter text changed after your review, check the evidence in the new queue before recording the decision again.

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

For a training handoff, use `export-review` to turn the validated audit into a private UTF-8 CSV with one row per decision, including escalations, reviewer IDs, references and public FDA links. Use the original predictions and keep this report outside the published dashboard. Import ID and citation columns as text in spreadsheets.

The [training example](../examples/review-csv-example.csv) contains two fictional decisions for the demo queue. Run the following after `uv run docai demo`.

```sh
uv run docai import-review --predictions build/letters.jsonl \
  --decisions examples/review-csv-example.csv --output build/analyst/lab-training-audit.jsonl
uv run docai export-review --predictions build/letters.jsonl \
  --audit build/analyst/lab-training-audit.jsonl --output build/analyst/lab-training.csv
```

```text
Wrote 2 analyst decisions to build/analyst/lab-training-audit.jsonl.
Wrote 2 review rows to build/analyst/lab-training.csv.
```

The CSV has one `accept` row and one `escalate` row. The company and issue date come from the original predictions. The effective value shows any correction to the reviewed field.

Keep a copy of the version you reviewed.

By default, the queue asks you to check the themes for every letter. The tool can miss themes even when it finds some.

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

- **Sample.** The report counts letters in this sample by issue month. The source notes explain why some letters may be missing. [Sample overview (PDF)](../docs/sample-overview.pdf) and [source notes](../data/README.md)
- **Issue-date framing.** A source warning letter reflects FDA allegations at the date of issue. Responses, corrections, amendments and closeouts can change its status. A warning letter count has no inspected-firm denominator.
- **Source formats.** The collector parses public FDA HTML. Scanned attachments, image-only letters, tables with nonstandard layout and future template changes can leave values or evidence incomplete.
- **Product classification.** The category field assigns one primary label. Multi-product and marketing-claim letters can support several interpretations.
- **Citations.** The extractor preserves Title 21 parts and sections, rolls up subsections and skips broad ranges beyond their stated endpoints. An isolated shortened reference can be ambiguous. A reference can define a term, explain jurisdiction, or support an allegation, so counts need that context.
- **Themes.** Topic rules can miss paraphrases or attribute standard language to a finding. Evidence snippets provide context for triage. A field can require review even when its empty value is correct.
- **Accuracy.** The queue can miss wrong categories or CFR citations. The scores for the revised rules come from the same set of letters used to score the first release. An independent human review and a check on letters with different layouts are still pending.
- **Review state.** Importing decisions saves them in a separate audit file. To see them on a dashboard, build a private copy with that file.
- **Source privacy.** The saved text removes personal names and contact details the tool recognizes. Five letters use substitute names and have no public FDA link. Authorized users can look up the original links in a private list. Published dates and passages can still help identify a letter. Check refreshed letters for personal details.

## For maintainers

### Build options and source checks

Use `--static` to write files directly into an empty directory or rebuild files previously created with `--static`.

The collector saves the letter records, the list of eligible records and the manifest together. The build verifies that the list matches the manifest and checks which selected letters were retrieved and which failed. For new archive collections, it repeats the sample selection to verify which letters were picked.

### Prepare a public release

Maintainers run these checks in a full Git checkout of the revision they plan to publish. Earlier collection history contains personal details. Install Tesseract with the English, Simplified Chinese, Japanese and Korean language packs for the manual screenshot check.

```sh
uv sync --locked
bash scripts/ci.sh
uv run --no-sync --offline python scripts/audit_release.py --tracked --tree build/ci --history --ocr
```

The audit checks the tracked tree, rebuilt bundle, screenshot text and all reachable Git history. Resolve findings before publishing. Keep private collection history, reviewer decisions, raw response caches and canonical mappings in the internal workspace. Protected FDA links, canonical sample ranks and raw-response digests stay private. [Data reuse notice](../data/README.md)

#### Private reviewed-name configuration

Check the source data for personal details before publishing a refresh. The collector and release audit both check for names in context. For source refreshes and release audits, pass `--reviewed-names` with the path to the private reviewed-name JSON when available. The offline demo and public CI use the frozen redacted records and the public contextual checks.

Keep the reviewed-name JSON beside the source cache, outside the release tree, with owner-only permissions. It holds a random 32-byte `key` and a nonempty list of `fingerprints`, both encoded as 64-character hex values. A fingerprint is HMAC-SHA-256 of the raw SHA-256 digest of the normalized spelling, under the private key. Normalize spellings by case-folding each of two to six letter tokens and joining them with one space before UTF-8 encoding. Keep the key and matching data in the collection workspace.
