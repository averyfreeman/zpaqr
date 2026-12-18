#!/usr/bin/env bash
# Bootstrap helper: create the uv venv, install dependencies, and delegate to
# the Python CLI.  Ancillary only — no core logic lives here (PLAN.md §3.1).
set -euo pipefail

cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null 2>&1; then
  echo "uv not found. Install it from https://docs.astral.sh/uv/" >&2
  exit 1
fi

uv venv .venv
uv sync
echo
echo "ready. Activate with: source .venv/bin/activate"
echo "then run:             python -m zpaqr doctor"
