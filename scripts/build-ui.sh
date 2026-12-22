#!/usr/bin/env bash
# Build the library app (apps/ui/dist) from this checkout, with the versions in the lockfile.
# The build goes to a temporary folder that replaces dist only once it is complete, so a failed one leaves dist alone.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
pnpm -C apps/ui install --frozen-lockfile
inputs=$(uv run --no-project scripts/ui_inputs.py)  # before the build, so a file changed during it leaves the build stale
tmp=$(mktemp -d "$PWD/apps/ui/node_modules/.dist.XXXXXX")  # node_modules: git, Tailwind and ui_inputs.py skip it
trap 'rm -rf "$tmp"' EXIT
pnpm -C apps/ui build --outDir "$tmp/new"
echo "$inputs" > "$tmp/new/.inputs-sha256"  # tests/test_browser.py compares it with the sources
if [[ -e apps/ui/dist ]]; then mv apps/ui/dist "$tmp/old"; fi
mv "$tmp/new" apps/ui/dist
