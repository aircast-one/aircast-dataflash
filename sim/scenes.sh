#!/bin/sh
cd "$(dirname "$0")/.."
mkdir -p sim/out
until mkdir sim/out/lock 2>/dev/null; do sleep 1; done
trap 'rmdir sim/out/lock' EXIT
for scene in "$@"; do
  uv run python sim/e2e.py "$scene" >"sim/out/$scene.txt" 2>"sim/out/$scene.err" || tail -3 "sim/out/$scene.err" >>"sim/out/$scene.txt"
done
