#!/bin/sh
# Rebuild every result and the report from scratch. Needs uv, git and (for the PDF) Google Chrome or Chromium.
# The dataset file (about 2.1 GB) is downloaded once into data/raw/ at the pinned revision and checked by SHA-256.
set -eu
cd "$(dirname "$0")"
REV=35455389ab51bf5e2306bfd436ef72d0f98bf882
SHA=14048dd1fcd22ce094b6e85f8a38f223a9ef1327031aaaad052804870212efa1
FILE=data/raw/trajectories.parquet
uv sync --extra mcp
if [ ! -f "$FILE" ]; then
  mkdir -p data/raw
  curl -L --fail -o "$FILE.part" "https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories/resolve/$REV/trajectories.parquet"
  mv "$FILE.part" "$FILE"
fi
echo "$SHA  $FILE" | shasum -a 256 -c -
uv run --extra mcp python -m unittest discover -s tests -t .
uv run python -m analysis.statespace
uv run python -m analysis.traces
uv run python -m analysis.replay
uv run --extra mcp python -m analysis.costs
uv run python -m analysis.results
uv run python -m analysis.figures
uv run python report/build.py
