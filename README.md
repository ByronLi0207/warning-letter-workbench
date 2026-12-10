# warning-letter-workbench

Turns public FDA warning letters into a searchable table. For each letter it extracts the company, issue date, issuing office, product category, the 21 CFR sections cited and the violation themes. It keeps the passage each value came from and puts doubtful fields in a review queue.

![The letter table with filters for company, CFR citation, product category and issue date](media/workbench.png)

The repository includes a sample of 119 letters issued between December 2023 and November 2026, already built in `docs/`. Download the repository and open `docs/index.html` in a browser to use it. Nothing needs to be installed for that.

## What is in the build

| File | Contents |
| --- | --- |
| `index.html` | The table above. Filter by company, CFR section, category or date. Click a company to see the evidence for each field. |
| `letters.csv` | One row per letter, for a spreadsheet or database. |
| `letters.jsonl` | Every field with its evidence passages, confidence and review flag. The format is in `letter.schema.json`. |
| `review-queue.csv` | One row per flagged field, lowest confidence first. |
| `trend-report.pdf` | Monthly counts and the most cited sections. |

Clicking a company shows where each value came from. In a local copy, this link opens one flagged citation field: [Inspect citation evidence](docs/index.html#record=0b326c0c6e679768&field=cfr)

![The evidence panel for one letter, showing a flagged 21 CFR field and the passage behind it](media/workbench-evidence.png)

## Rebuild the sample

Needs [uv](https://docs.astral.sh/uv/) on macOS or Linux.

```sh
git clone https://github.com/ByronLi0207/warning-letter-workbench.git
cd warning-letter-workbench
uv run docai demo
```

```text
Extracted 119 letters, routed 147 fields to review.
Generated dashboard, CSV, JSONL, schema, review queue, and PDF in build.
```

Then open `build/index.html`.

## Collect other letters

```sh
uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 24
uv run docai build --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json \
  --output build/refresh --report-month 2026-11
```

The collector reads the letters from fda.gov. It follows the site's robots policy and waits 30 seconds between requests, so even a few letters take several minutes. If it is interrupted, run the same command again and it continues from its cache.

After review, an analyst's decisions can be merged back with `docai import-review`. The steps are in [notes/runbook.md](notes/runbook.md).

## Search from the command line

Search a built bundle with `--input build` or pass a letters CSV directly. This example uses fictional records.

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

The first row is copied from FDA's own metadata. Violation themes come from phrase rules and miss a lot, so every theme field goes to the review queue by default. The method and the per-theme numbers are in [eval/README.md](eval/README.md).

## Limits

- The sample is 119 of 1,875 letters in the archive for that period. Counts describe the sample, not the archive.
- A warning letter records what FDA alleged on the day it was issued. Responses and closeouts are on the FDA site, not here.
- Extraction is rule based. Scanned attachments, unusual citation formats and letters covering several product types need a person to check them.
- Names of individuals are redacted. Five letters are shown under an alias with no FDA link.

More in [notes/limitations.md](notes/limitations.md).

## Tests

```sh
uv sync --locked
bash scripts/ci.sh
```

The code is under the MIT license. The FDA data has its own notice in [data/README.md](data/README.md).

Developed with AI coding assistants under the author's direction.
