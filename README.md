# warning-letter-workbench

Find FDA warning letters by company, issue date, product category or 21 CFR section, read the supporting passages, and export the matches.

The sample covers 119 of 1,875 FDA archive entries with issue dates from December 2023 through November 2026. [Open the letter table](https://byronli0207.github.io/warning-letter-workbench/), or download the repository and open your local `docs/index.html` in a browser. The page works offline.

![The letter table with filters for company, CFR citation, product category and issue date](media/workbench.png)

## Rebuild the sample

Use Git and [uv](https://docs.astral.sh/uv/) on macOS or Linux. Run all commands from the cloned repository after `cd`.

```sh
git clone https://github.com/ByronLi0207/warning-letter-workbench.git
cd warning-letter-workbench
uv run docai demo
```

## Find and export letters about a citation

After running the demo above, export the letters that cite section 111.70.

```sh
uv run docai search --input build --cfr 111.70 --output matches.xlsx
```

```text
Matched 3 of 119 letters.
Wrote matches.xlsx.
```

## More commands

| Task | Command | Instructions |
| --- | --- | --- |
| See the fixed directory for review files | `uv run docai demo --details` | [Rebuild the bundled sample](notes/runbook.md#rebuild-the-bundled-sample) |
| Collect up to two letters by issue date | `uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 2` | [Collect letters by date](notes/runbook.md#collect-letters-by-date) |
| Prepare a weekly CSV from a saved FDA list | `uv run docai posted-list --input examples/fda-list-example.json --start 2026-12-02 --end 2026-12-08 --output build/posted-list.csv` | [Prepare a saved FDA list](notes/runbook.md#prepare-a-saved-fda-list) |
| List letters posted in a week | `uv run docai posted --input examples/fda-posted-example.csv --start 2026-12-02 --end 2026-12-08 --output build/posted-week.csv` | [Make a posting-date handoff](notes/runbook.md#make-a-posting-date-handoff) |
| Collect only the letters in a list of links | `uv run docai collect --urls examples/urls.txt` | [Collect a list of FDA links](notes/runbook.md#collect-a-list-of-fda-links) |
| Check extraction against the reference labels after the demo | `uv run docai evaluate --source data/fda_letters.jsonl` | [Check extraction scores](notes/runbook.md#check-extraction-scores) |

See the [infant formula case](docs/case-infant-formula.md) for a full collect, build and search example.

See the runbook to [open citation evidence and download from the offline table](notes/runbook.md#open-the-offline-table) or [search a CSV and choose an export format](notes/runbook.md#search-for-matching-letters).

## Input formats

- For search, use a built bundle directory or a UTF-8 CSV with `company`, `letter_date`, `category` and `cfr` headers.
- Write dates as `YYYY-MM-DD` and separate CFR citations with `|`.
- Quote CSV cells that contain commas. Leave missing values blank and keep the column separators.
- For a list of letters to collect, use a UTF-8 file with one HTTPS FDA warning letter URL per line. Blank lines are ignored.

## Evaluation

Measured on 64 letters with reference labels. The labels were produced with AI assistance and checked against the source text; they have not had an independent human review.

See the [field scores and evaluation command](notes/runbook.md#check-extraction-scores).

## Limits

- The prebuilt table and the default demo cover the bundled sample. To search letters you collected, build them and pass the output directory to `search`. For more letters, published responses and closeouts, check the [FDA Warning Letters archive](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters).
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
