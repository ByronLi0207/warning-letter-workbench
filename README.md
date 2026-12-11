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
| Export letters posted in a week | `uv run docai posted --input examples/fda-posted-example.csv --start 2026-12-02 --end 2026-12-08 --output build/posted-week-readme.csv` | [Make a posting-date handoff](notes/runbook.md#make-a-posting-date-handoff) |
| Collect letters by issue date | `uv run docai collect --start 2026-10-01 --end 2026-11-30 --limit 2` | [Date range](notes/runbook.md#collect-letters-by-date) |
| Collect the infant formula case letters | `uv run docai collect --urls examples/infant-formula-urls.txt` | [Real-data case](docs/case-infant-formula.md) |

The [usage guide](notes/runbook.md) has full commands and example output, including a [monthly QA handoff](notes/runbook.md#make-a-monthly-qa-handoff) and [checked snapshots and follow-up changes](notes/runbook.md#save-a-checked-snapshot-and-compare-follow-up-changes).

## Limits

See the [sample limits and privacy notes](notes/runbook.md#known-limitations).

Extraction accuracy was measured on 64 letters with reference labels. The labels were produced with AI assistance and checked against the source text; they have not had an independent human review. [Accuracy figures](notes/runbook.md#check-extraction-scores)

## Tests

```sh
uv sync --locked
bash scripts/ci.sh
```

The code is under the MIT license. The U.S. Food and Drug Administration supplies the source letters. FDA website text is generally U.S. public domain unless marked otherwise. See the [data and attribution notice](data/README.md) and the [FDA website policy](https://www.fda.gov/about-fda/about-website/website-policies).

Developed with AI coding assistants under the author's direction.
