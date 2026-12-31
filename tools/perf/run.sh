#!/bin/bash
# Benchmark a private copy so a running app or the workspace manifest need not change.
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
[[ -d .fastblood/fast ]] || { echo 'Run fastblood check first' >&2; exit 1; }
cp -R app engine product .fastblood "$work/"
cp package.lock "$work/"
cp -R tools/perf "$work/canvasbench"
printf '%s\n' 'Workspace { toolchain: "0.0.26", members: ["app", "engine", "product/diagram", ".fastblood/*", "canvasbench"] }' > "$work/workspace.blood"
(cd "$work"; blood build canvasbench.main --release -o run_bench) >&2
"$work/run_bench" 2> "$work/report.jsonl"
python3 tools/perf/check.py < "$work/report.jsonl"
cat "$work/report.jsonl"
