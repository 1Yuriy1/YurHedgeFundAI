#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
uv run --locked python -c "from edgar import Company"
for check in tests/check_*.py; do
  uv run --locked python "$check"
done
