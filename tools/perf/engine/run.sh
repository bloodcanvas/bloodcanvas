#!/bin/bash
# Builds and runs the engine benchmark in a private copy, so workspace.blood needs no benchmark member.
# Raw samples go to stdout as JSON lines.
set -euo pipefail
cd "$(dirname "$0")/../../.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -R engine "$work/engine"
cp -R tools/perf/engine "$work/enginebench"
printf '%s\n' 'Workspace { toolchain: "0.0.26", members: ["engine", "enginebench"] }' > "$work/workspace.blood"
(cd "$work"; blood build enginebench.main --release -o run_bench) >&2
"$work/run_bench" 2>&1 >/dev/null
