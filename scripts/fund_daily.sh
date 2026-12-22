#!/bin/bash
cd "$(dirname "$0")/.." || exit 1
echo "--- $(date '+%Y-%m-%d %H:%M')"
exec uv run --locked -m fund.daily
