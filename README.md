# warning-letter-workbench

Use this table to find FDA warning letter examples for quality and regulatory work, such as internal audit training. Filter by company, issue date, product category or 21 CFR section, then open a letter to see the passages behind its citations and violation themes.

The sample covers 119 of 1,875 FDA archive entries with issue dates from December 2023 through November 2026. Download the repository and open your local `docs/index.html` in a browser. The page works offline.

![The letter table with filters for company, CFR citation, product category and issue date](media/workbench.png)

## Rebuild the sample

Use Git and [uv](https://docs.astral.sh/uv/) on macOS or Linux. Run all commands from the cloned repository after `cd`.

```sh
git clone https://github.com/ByronLi0207/warning-letter-workbench.git
cd warning-letter-workbench
uv run docai demo
```

## Find letters about a citation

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

Two of the six letters match all the filters. The second result also cites section 111.75.

## More commands

| Task | Command | Instructions |
| --- | --- | --- |
| See the passage behind a citation | Open `docs/index.html#record=0b326c0c6e679768&field=cfr` | [Open the offline table](notes/runbook.md#open-the-offline-table) |
| Save the rows that match your filters | Download filtered letters CSV | [Open the offline table](notes/runbook.md#open-the-offline-table) |
| Save every letter in the sample | Download full sample CSV | [Open the offline table](notes/runbook.md#open-the-offline-table) |
| Find the fixed directory for a demo's review files | `uv run docai demo --details` | [Rebuild the bundled sample](notes/runbook.md#rebuild-the-bundled-sample) |
| Find the fixed directory after a build | `uv run docai build --details` | [Rebuild the bundled sample](notes/runbook.md#rebuild-the-bundled-sample) |
| Collect up to 24 letters by issue date | `uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 24` | [Collect letters by date](notes/runbook.md#collect-letters-by-date) |
| Use a fresh cache for collection | `uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 24 --cache .cache/fda/2026-11` | [Refresh from FDA](notes/runbook.md#refresh-from-fda) |
| Build the collected letters and focus the report on November | `uv run docai build --input build/source/fda_letters.jsonl --manifest build/source/source_manifest.json --output build/refresh --report-month 2026-11` | [Collect letters by date](notes/runbook.md#collect-letters-by-date) |
| Collect only the letters in a list of links | `uv run docai collect --urls examples/urls.txt` | [Collect a list of FDA links](notes/runbook.md#collect-a-list-of-fda-links) |
| See what happened to each link | `uv run docai collect --urls examples/urls.txt --details` | [Collect a list of FDA links](notes/runbook.md#collect-a-list-of-fda-links) |
| Build the letters collected from the list | `uv run docai build --input build/source/fda_letters.jsonl --manifest build/source/source_manifest.json --output build/targets` | [Collect a list of FDA links](notes/runbook.md#collect-a-list-of-fda-links) |
| Find a citation in those letters | `uv run docai search --input build/targets --cfr 111.70` | [Collect a list of FDA links](notes/runbook.md#collect-a-list-of-fda-links) |
| Search the bundled letters by citation | `uv run docai search --input build --cfr 111.70` | [Search for matching letters](notes/runbook.md#search-for-matching-letters) |
| Search a CSV by company, citation, category and date | `uv run docai search --input examples/warning-letters.csv --company "Cedar Inlet" --cfr "21 CFR 111.70" --category "Dietary supplements" --start 2025-01-01 --end 2025-03-31` | [Search for matching letters](notes/runbook.md#search-for-matching-letters) |
| Save matching rows as a CSV | `uv run docai search --input build --cfr 111.70 --output matches.csv` | [Search for matching letters](notes/runbook.md#search-for-matching-letters) |
| Save matching rows as an Excel file | `uv run docai search --input build --cfr 111.70 --output matches.xlsx` | [Search for matching letters](notes/runbook.md#search-for-matching-letters) |
| Check the extractor against the reference labels | `uv run docai evaluate --source data/fda_letters.jsonl` | [Check extraction scores](notes/runbook.md#check-extraction-scores) |

## Input formats

- For search, use a built bundle directory or a UTF-8 CSV with `company`, `letter_date`, `category` and `cfr` headers.
- Write dates as `YYYY-MM-DD` and separate CFR citations with `|`.
- Quote CSV cells that contain commas. Leave missing values blank and keep the column separators.
- For a list of letters to collect, use a UTF-8 file with one HTTPS FDA warning letter URL per line. Blank lines are ignored.

## Evaluation

Measured on 64 letters with reference labels. The labels were produced with AI assistance and checked against the source text; they have not had an independent human review.

See the [field scores and evaluation command](notes/runbook.md#check-extraction-scores).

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
