#!/usr/bin/env bash
set -eu

export PYTHONUTF8=1

mkdir -p build
uv run --no-sync --offline pytest -q --basetemp build/ci-pytest
uv run --no-sync --offline docai --help >/dev/null
uv run --no-sync --offline python -m scripts.check_reference
# Compare the published bundle with a fresh build. Evaluation metrics stay in build/ci.
diff --no-dereference -ru -x 'case-*.md' -x metrics.json docs build/ci
uv run --no-sync --offline python scripts/audit_release.py --tracked --tree build/ci
printf '%s\n' 'Offline demo matches the published bundle.'
