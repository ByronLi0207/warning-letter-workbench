# warning-letter-workbench

Use this table to find FDA warning letter examples for quality and regulatory work, such as internal audit training. Filter by company, issue date, product category or 21 CFR section, then open a letter to see the passages behind its citations and violation themes.

![The letter table with filters for company, CFR citation, product category and issue date](media/workbench.png)

The sample covers 119 of 1,875 FDA archive entries with issue dates from December 2023 through November 2026. Download the repository and open your local `docs/index.html` in a browser. The page works offline.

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

## Rebuild the sample

Use Git and [uv](https://docs.astral.sh/uv/) on macOS or Linux. Run all commands from the cloned repository after `cd`.

```sh
git clone https://github.com/ByronLi0207/warning-letter-workbench.git
cd warning-letter-workbench
uv run docai demo
```

The demo prints:

```text
Extracted 119 letters, routed 147 fields to review.
Open build/index.html in your browser.
```

Add `--details` to `demo` or `build` to see the fixed directory for matching review files. Both commands exit with status 2 for unsupported options.

## Collect other letters

Wait for `collect` to finish before running `build`.

```sh
uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 24
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json \
  --output build/refresh --report-month 2026-11
```

The collector follows fda.gov's robots policy and waits at least 30 seconds between requests. A fresh collection of 24 letters takes about 14 minutes or longer, including the archive pages. Run the same command to resume after an interruption. Use a new `--cache` directory to fetch an updated archive.

The [analyst runbook](notes/runbook.md) shows how to merge reviewed decisions into a private build.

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

## Search from the command line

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

## How good the extraction is

Measured on 64 letters with reference labels. The labels were produced with AI assistance and checked against the source text; they have not had an independent human review.

| Field | Precision | Recall |
| --- | ---: | ---: |
| Company, issue date, issuing office | 100% | 100% |
| Product category | 92.2% | 92.2% |
| 21 CFR citations | 100.0% | 99.6% |
| Violation themes | 88.0% | 70.0% |

The first row measures values copied from FDA metadata. The theme scores count individual labels. The complete theme set matched on 11 of 64 letters (17.2%). Every theme field goes to the review queue by default. [Evaluation method](eval/README.md)

Run evaluation after the demo:

```sh
uv run docai evaluate --source data/fda_letters.jsonl
```

## Limits

- Search covers the bundled sample. For a company absent from the sample or for published responses and closeouts, check the [FDA Warning Letters archive](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters).
- A warning letter records what FDA alleged on the day it was issued. Use the current FDA record to check for later changes.
- Extraction is rule based. Scanned attachments, unusual citation formats and letters covering several product types need a person to check them.
- Names of individuals are redacted. Five letters are shown under an alias with no FDA link.

More in [notes/limitations.md](notes/limitations.md).

## Tests

```sh
uv sync --locked
bash scripts/ci.sh
```

The code is under the MIT license. The U.S. Food and Drug Administration supplies the source letters. FDA website text is generally U.S. public domain unless marked otherwise. [Data and attribution notice](data/README.md) · [FDA website policy](https://www.fda.gov/about-fda/about-website/website-policies)

Developed with AI coding assistants under the author's direction.
