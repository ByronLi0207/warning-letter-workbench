# Delivery acceptance checklist

| Scope | Verification |
| --- | --- |
| Public FDA collection with reusable cache | `docai collect`, source manifest, source inventory and offline collector tests |
| Six-field structured extraction with explanations | `docs/letters.jsonl` and `docs/letter.schema.json` |
| Review routing and analyst export | Confidence-ordered field queue, direct evidence access and `docs/review-queue.csv` |
| Analyst decision import | `docai import-review` merges validated batches against the pinned extraction and writes a new private JSONL audit |
| Reproducible regression scoring on at least 60 FDA letters | Frozen membership, provisional labels, paired category comparison and published scores in `eval/` and `docs/metrics.json` |
| Search and filter by company, CFR, category and issue date | Dashboard in `docs/`, relative-path Pages bundle and offline Chromium smoke check in CI |
| Monthly trend report and citation breakdown | `docs/trend-report.pdf` and generated dashboard counts |
| Client operating documents | Executive summary, this checklist, runbook and limitations |
| Repeatable CPU build on Linux and macOS | `uv run --locked docai demo`, `bash scripts/ci.sh` and the offline Chromium checks for both the static bundle and the versioned launcher |
| Software and data rights documented | MIT `LICENSE`, `CITATION.cff` and source data reuse notice |
| Clean publication history and image audit | `scripts.export_release`, reachable-blob and screenshot OCR checks, and an independently initialized publication root |
| Independent human review of reference labels | Pending sign-off and later template-separated evaluation. Use the source links and evidence in `eval/gold.jsonl`. |
| Review workload and corrected accuracy | Pending analyst minutes per letter and adjudicated post-review accuracy under both routing policies |
| Author review declaration | Pending author review of the code, tests and documentation. The exact release statement appears in the README source. |

See the [analyst runbook](runbook.md) for repeat verification.
