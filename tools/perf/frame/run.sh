#!/bin/bash
# Frame times of the real app in a real window. The app and workspace here are only copied.
#   run.sh [REPORT.jsonl] [CASE ...]      a case is BOARDSxLAYERS@ZOOM[:drag|:look|:path|:work|:zoom|:move]
#   run.sh shots DIR                      eight pictures for compare.py
#   run.sh same DIR [PROJECT.json ...]    each page as the app draws it, beside its SVG and HTML exports (same.cjs)
#   CONTROL=1 run.sh ...                  beside it a window without any code of the app, to tell whose stall it is
#   APP_REF=<commit> run.sh ...           the same with the app of an older commit
set -euo pipefail
cd "$(dirname "$0")/../../.."
[[ -d .fastblood/desktop ]] || { echo 'Run fastblood check first' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [[ -n "${APP_REF:-}" ]]; then git archive "$APP_REF" app | tar -x -C "$work"; else cp -R app "$work/"; fi
cp -R engine product .fastblood package.lock "$work/"
cp tools/perf/frame/host.blood.txt "$work/.fastblood/desktop/main.blood"
printf '%s\n' 'Workspace { toolchain: "0.0.26", members: ["app", "engine", "product/project", "product/diagram", ".fastblood/*"] }' > "$work/workspace.blood"
(cd "$work"; blood build desktop.main --release -o frame) >&2
export FASTBLOOD_DATA="$work/data"
if [[ "${1:-}" == shots ]]; then mkdir -p "$2"; "$work/frame" shots "$(cd "$2"; pwd)"; exit; fi
if [[ "${1:-}" == same ]]; then
  mkdir -p "$2"; out=$(cd "$2"; pwd); shift 2
  [[ $# -gt 0 ]] || set -- gallery examples/night-run.json examples/orders.json
  "$work/frame" same "$out" "$@"
  exec "${NODE:-node}" tools/perf/frame/same.cjs "$out"
fi
report=${1:-$work/report.jsonl}
shift || true
[[ $# -gt 0 ]] || set -- 200x100@12 200x100@8 200x100@25 200x250@12 20x100@100 200x100@12:drag
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$work"' EXIT
# A screen of 60 Hz, another desktop in front and a desktop being switched all change the times.
xcrun swiftc -O tools/perf/frame/where.swift -o "$work/where"
"$work/where" frame > "$work/where.jsonl" &
if [[ -n "${CONTROL:-}" ]]; then
  xcrun swiftc -O tools/perf/frame/control.swift -o "$work/control"
  # Longer than the cases take; it is stopped when they are done.
  "$work/control" 600 > "$work/control.jsonl" &
fi
# The renderer writes how long each of its steps took, every two frames. sum.py uses it for the frames that stall.
BLOOD_UI_METAL_TRACE=2 "$work/frame" "$@" 2> "$report" || { cat "$report" >&2; exit 1; }
if [[ -n "${CONTROL:-}" ]]; then cat "$work/control.jsonl" >> "$report"; fi
cat "$work/where.jsonl" >> "$report"
python3 tools/perf/frame/sum.py "$report"
