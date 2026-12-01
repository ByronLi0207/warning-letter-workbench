# Contributing

Use a Python 3.11 environment managed by uv. Run `uv sync --locked` followed by `bash scripts/ci.sh` from the repository root. Use English for project files and commit messages.

## Changes to extraction and reporting

Add a focused test for changed extraction, parsing, or report behavior. Cite the authoritative source when a change depends on an FDA page convention or a Title 21 citation format. Include the expected output for missing evidence and borderline confidence cases.

Keep the frozen corpus, evaluation draw and gold labels reproducible. For rule development, use letters outside the held-out draw or disclose evaluation-driven tuning and reserve an unseen set to remeasure performance. Keep source URLs and paragraph references with any corrected annotation.

After a deliberate change to the published output, rebuild `docs/` with `uv run --no-sync --offline docai demo --static --output docs` and inspect the visible dashboard and report. When source data change, record the snapshot, scope and evaluation consequences in the changelog. Keep third-party attachments, raw caches, personal contact details and local paths out of Git.
