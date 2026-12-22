#!/bin/bash
cd "$(dirname "$0")/.." || exit 1
echo "--- $(date '+%Y-%m-%d %H:%M')"
uv run --locked -m fund.run
first=$?
uv run --locked -m investors.run
second=$?
if ((first || second)); then
  echo "Managed account paused because a source run failed." >&2
  exit 1
fi
uv run --locked -m fund.managed
