#!/usr/bin/env bash
set -eu

export PYTHONUTF8=1

mkdir -p build
uv run --no-sync --offline pytest -q --basetemp build/ci-pytest
uv run --no-sync --offline python -m scripts.check_reference
uv run --no-sync --offline docai demo --static --output build/ci
# Compare the generated dashboard against the published files. Portfolio assets are maintained separately.
published_dashboard=$(mktemp -d build/ci-docs.XXXXXX)
trap 'rm -rf "$published_dashboard"' EXIT
cp -pR docs/. "$published_dashboard/"
rm -rf "$published_dashboard/portfolio"
git diff --no-index --exit-code "$published_dashboard" build/ci
uv run --no-sync --offline python scripts/audit_release.py --tracked --tree build/ci
printf '%s\n' 'Offline demo matches the published bundle.'
