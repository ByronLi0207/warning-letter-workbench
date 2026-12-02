# Warning Letter Workbench: FDA warning letter extraction and review

<img src="docs/portfolio/cover.png" width="520" alt="Horizontal bar chart of 147 field review tasks with 119 for violation themes, 19 for citations and 9 for product category">

<sub>Figure 1. Field review tasks by type in the frozen sample of 119 FDA warning letters.</sub>

Warning Letter Workbench gives compliance analysts searchable records with source passages for extracted fields. The demo contains 119 public FDA warning letters and 147 field review tasks. The default policy queues all 119 violation-theme fields. [Letter records](docs/letters.jsonl) · [Field review queue](docs/review-queue.csv)

## Installation and use

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run the demo from a local checkout.

```sh
git clone https://github.com/ByronLi0207/warning-letter-workbench.git
cd warning-letter-workbench
uv run --locked docai demo
```

Open `build/index.html` in a browser. The [prebuilt dashboard](docs/index.html) opens from a local checkout without setup.

[Source and method](#source-and-method) · [Evaluation](#evaluation) · [Limitations](#limitations) · [Test and cite](#test-and-cite)

Rebuild the figure with `uv run --locked --with matplotlib==3.10.8 python docs/portfolio/make_cover.py`.

---

Extract searchable records from public FDA Warning Letters and route fields for review. In the audited public release, 114 of 119 demo letters link directly to the FDA. The other five show redacted excerpts under opaque identifiers with their original links withheld. Dates and retained context can still allow linkage.

To try the prebuilt dashboard from GitHub, choose **Code > Download ZIP**, extract the archive and open `docs/index.html` in a browser. The same files work offline after a local clone.

[Prebuilt dashboard file](docs/index.html) · [Inspect citation evidence](docs/index.html#record=0b326c0c6e679768&field=cfr) · [Trend report](docs/trend-report.pdf) · [Client handover](deliverables/README.md)

![Warning Letter Workbench displaying the FDA sample and archive filters](media/workbench.png)

A compliance analyst can inspect the passage supporting a category, citation or allegation, open a flagged field directly in the review queue, and export the same sample used in the monthly report. The default build runs locally on a CPU from a frozen sample of FDA letter bodies.

![Evidence drawer showing a queued CFR field and its unresolved citation shorthand](media/workbench-evidence.png)

## Quick start

Build and test on macOS or Linux with Python 3.11 or newer and POSIX file locking. Run the commands from the repository root. On Windows, download the release files and open the prebuilt dashboard in a browser. [Install uv](https://docs.astral.sh/uv/getting-started/installation/) · [Prebuilt dashboard](docs/index.html)

```sh
uv run --locked docai demo
```

Open `build/index.html` in a browser. The launcher pins one complete generation for browsing and downloads. The initial dependency install uses the network. After installation, reproduce the bundle offline with `uv run --no-sync --offline docai demo`. To use a local web server, serve only the pinned public generation on loopback and keep review files outside the document root. [Loopback example](deliverables/runbook.md#serve-a-public-generation-locally)

| Output in `build/` | Use |
| --- | --- |
| `index.html` | Filter by company, Title 21 provision, category, or issue date. Open a letter to inspect evidence and its FDA source. |
| `letters.csv` | Import one row per letter into a spreadsheet or database. |
| `letters.jsonl`, `letter.schema.json` | Preserve nested field values, evidence, provenance, confidence, and review flags. |
| `review-queue.csv` | Triage one row per flagged field, lowest confidence first. |
| `trend-report.pdf` | Read monthly sample counts, annual category context, and the dietary-supplement citation breakdown. |
| `metrics.json`, `source-manifest.json`, `source_population.jsonl` | Audit field scores, disagreements, collection scope and the digest-verified public sampling frame. |

The checked-in `docs/` bundle uses relative paths and opens directly from disk. Build a plain static directory for hosting with `docai demo --static --output <directory>`. Prepare a clean release history and verify the Git revision selected for publication before deploying `/docs` to GitHub Pages. [Release preparation](deliverables/runbook.md#prepare-a-public-release) · [GitHub Pages publishing sources](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## Source and method

The source is a fixed-seed sample of public FDA Warning Letter HTML bodies issued from December 2023 through November 2026. The archive population, selected URLs, processing failures, digest and collection date are recorded in the [source manifest](data/source_manifest.json). Monthly figures count the sampled letters, with one count per letter per cited provision. [FDA Warning Letters archive](https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/compliance-actions-and-activities/warning-letters)

- Company, issue date and office come from FDA archive metadata. Protected recipients use display aliases and opaque source IDs. Others retain their FDA links. Paragraph positions and response digests support source review.
- Category rules combine FDA product metadata when available, weighted subject and document phrases, citation signals and office clues. Conflicting product signals and promotion letters with insufficient product evidence enter review.
- The citation parser extracts Title 21 CFR parts and sections and rolls subsections up to their sections. It resolves recognized shorthand with an explicit local anchor and routes plausible unanchored section-sign references with their original passage. Unmarked or unfamiliar reference formats can still be missed. [Electronic Code of Federal Regulations, Title 21](https://www.ecfr.gov/current/title-21)
- Violation topics come from allegation phrase rules over the letter subject and body. Every topic field enters review by default, including fields with a nonempty suggestion. The standard cutoff is 0.78, and missing or empty fields enter review.

Analysts can use `uv run --no-sync --offline docai import-review` to merge completed queues into a validated audit overlay, then use `uv run --no-sync --offline docai build --review-audit` with the matching baseline settings to render a private dashboard and corrected exports. [Decision import](deliverables/runbook.md#triage-fields)

The FDA archive provides primary letters and any available responses or closeouts. Workbench adds a frozen, reproducible body sample, normalized fields, evidence, a queue and a monthly breakdown. Follow the displayed FDA URL for subsequent developments or use the private map if authorized for a protected letter.

See [source and reuse details](data/README.md), [evaluation and annotation methods](eval/README.md) and [machine-readable scores](docs/metrics.json). The source-checked reference labels have pending independent human sign-off.

## Evaluation

The release includes **119 FDA letters** sampled from an observed frame of **1,875** entries. **AI-annotated regression evidence** uses the same 64 provisional reference letters. This draw includes 2 dietary supplement letters and 2 biologics letters. Cosmetics and Other / unclear each have zero reference examples.

| Field | Precision | Recall | Whole-field match | Queued | Unqueued exact | Missed disagreements |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Company | 100.0% | 100.0% | 100.0% | 0/64 | 100.0% | 0 |
| Issue date | 100.0% | 100.0% | 100.0% | 0/64 | 100.0% | 0 |
| Issuing office | 100.0% | 100.0% | 100.0% | 0/64 | 100.0% | 0 |
| Product category | 92.2% | 92.2% | 92.2% | 7/64 | 100.0% | 0 |
| 21 CFR citations | 100.0% | 99.6% | 98.4% | 10/64 | 100.0% | 0 |
| Violation themes | 88.0% | 70.0% | 17.2% | 64/64 | n/a | 0 |

The first three rows measure released FDA metadata fidelity, with the same alias applied to protected recipients. The CFR and theme rows pool individual labels for precision and recall and compare full sets for whole-field match.

The FDA product-header baseline matched 58/64 categories (90.6%). The extractor matched 59/64 (92.2%). On the paired comparison, 1 matched only the extractor and 0 matched only the header. Theme recall remains low for recordkeeping (3/15), reporting or registration (7/25), product safety (2/15). The metrics include support, predictions, correct matches and recall for every theme.

Across 119 letters, the default policy creates 147 field review tasks. The threshold-only comparator creates 29. On the 64-letter reference set, the default queues 64 theme fields and flags 53/53 theme disagreements. The comparator queues 1 and flags 1/53. At 0.78, the comparator routes empty theme sets. These counts measure routing workload and disagreement capture before analyst intervention. Analyst time and post-review accuracy remain unmeasured. [Evaluation guide](eval/README.md) · [Machine-readable metrics](docs/metrics.json)

## Refresh and configure

The default build uses a CPU and needs neither credentials nor a local model. The optional collection command fetches official FDA pages and writes a resumable cache. Run it against a dedicated output directory:

```sh
uv run --locked docai collect --start 2026-10-01 --end 2026-11-30 --limit 24
uv run --locked docai build \
  --input build/source/fda_letters.jsonl \
  --manifest build/source/source_manifest.json \
  --output build/refresh --report-month 2026-11
```

The collector honors FDA robots policy and its 30-second request interval. Collectors in the same project share host pacing across cache directories. An individual policy-denied URL is recorded as unavailable. An HTTP 403 or repeated HTTP 429 stops collection with the previous snapshot active. Use the same cache and arguments to resume. [FDA robots policy](https://www.fda.gov/robots.txt)

The optional local model adapter makes requests for queued theme fields with retained text. It sends up to 40 paragraphs per letter and 520 characters per paragraph. Start the local model server with an available model and run `uv run --locked docai build --llm-model MODEL --output build/model`. Proposals are stored separately in `topic_suggestions` with the model and paragraph. A failed request produces a per-letter `topic_backend_error`, with a failure count in the manifest. The ordinary extraction is still exported. [Local adapter configuration](docai/llm.py)

## Limitations

The sample describes FDA allegations at the dates of issuance. It cannot establish present compliance, the prevalence of violations, or changes in underlying industry behavior. Records depend on public posting, available source bodies, the sampling frame and the rule taxonomy. Scores are heuristic review signals. Some high-scoring fields can be incorrect. Mixed categories, context-dependent citations, formatting changes and scanned attachments require source review. See [known limitations](deliverables/known-limitations.md).

## Test and cite

```sh
uv sync --locked
bash scripts/ci.sh
```

Cite the software using [CITATION.cff](CITATION.cff) and identify the source snapshot when reporting results. The code is [MIT licensed](LICENSE). FDA-source data follow the separate [data reuse notice](data/README.md). The public repository is maintained under `ByronLi0207`.

## Development note

This project was developed with AI coding assistants under the author's direction. Author review of the code, tests and documentation is pending.

<!-- Replace the paragraph above with the signed release statement after author review:
This project was developed with AI coding assistants under the author's direction; the author reviewed the code, tests and documentation.
-->
