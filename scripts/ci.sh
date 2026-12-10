#!/usr/bin/env bash
set -eu

export PYTHONUTF8=1

mkdir -p build
uv run --no-sync --offline pytest -q --basetemp build/ci-pytest
uv run --no-sync --offline docai --help >/dev/null
uv run --no-sync --offline python -m scripts.check_reference
# The checked-in docs/ folder must match a fresh build.
git diff --no-index --exit-code docs build/ci
uv run --no-sync --offline python scripts/audit_release.py --tracked --tree build/ci
printf '%s\n' 'Offline demo matches the published bundle.'
