#!/bin/bash
# Do pages that arrive have all of their words in every frame? The real app in a real window; the source is only copied.
#   run.sh [CASE ...]                    a case is PAGESxCHARACTERS[:zoom|:pan]; fails when a frame had part of the words
#   HIDDEN=1 run.sh ...                  with a plain window over it, so that macOS counts it as hidden
#   STARVE=1 run.sh ...                  at background priority beside endless loops, as on a Mac that is very busy
#   APP_REF=<commit> run.sh ...          the same with the app of an older commit
#   EACH=1 WATCH=<seconds> run.sh ...    every line of the renderer; how long the app is left alone (4)
set -euo pipefail
cd "$(dirname "$0")/../../.."
[[ -d .fastblood/desktop ]] || { echo 'Run fastblood check first' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [[ -n "${APP_REF:-}" ]]; then git archive "$APP_REF" app | tar -x -C "$work"; else cp -R app "$work/"; fi
cp -R engine product .fastblood package.lock "$work/"
cp tools/perf/words/host.blood.txt "$work/.fastblood/desktop/main.blood"
printf '%s\n' 'Workspace { toolchain: "0.0.26", members: ["app", "engine", "product/project", "product/diagram", ".fastblood/*"] }' > "$work/workspace.blood"
(cd "$work"; blood build desktop.main --release -o words) >&2
[[ $# -gt 0 ]] || set -- 1x40 6x600 6x1800 6x600:zoom 6x600:pan
flags=()
if [[ -n "${HIDDEN:-}" ]]; then xcrun swiftc -O tools/perf/words/cover.swift -o "$work/cover"; flags+=(--cover "$work/cover"); fi
if [[ -n "${STARVE:-}" ]]; then flags+=(--starve); fi
python3 -B tools/perf/words/run.py "$work/words" ${flags[@]+"${flags[@]}"} "$@"
