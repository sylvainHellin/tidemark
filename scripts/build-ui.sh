#!/usr/bin/env bash
# Build the library app (apps/ui/dist) from this checkout, with the versions in the lockfile.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
pnpm -C apps/ui install --frozen-lockfile && pnpm -C apps/ui build
