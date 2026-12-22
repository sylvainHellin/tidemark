#!/usr/bin/env bash
# Build the library app (apps/ui/dist) from this checkout, with the versions in the lockfile.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
pnpm -C apps/ui install --frozen-lockfile
inputs=$(uv run --no-project scripts/ui_inputs.py)  # before the build, so a file changed during it leaves the build stale
pnpm -C apps/ui build
echo "$inputs" > apps/ui/dist/.inputs-sha256  # tests/test_browser.py compares it with the sources
