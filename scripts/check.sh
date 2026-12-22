#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
for check in tests/check_*.py; do
  uv run --locked python "$check"
done
