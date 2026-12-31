#!/bin/bash
# How the interface looks, drawn with fixed data and compared with the pictures in kept/.
#   run.sh                     draw every state at both widths and compare; writes nothing into kept/
#   run.sh keep NAME ...       make the last drawn picture the kept one, such as 1280-start
#   run.sh order               draw the states from last to first; the pictures must be the same
#   run.sh reference [DIR]     compare sizes and distances with pictures of another app (README.md)
#   run.sh measure PICTURE X Y the box around a point of a picture, in points
set -euo pipefail
cd "$(dirname "$0")/../.."
here=$PWD/tools/look
out=$PWD/.look
mkdir -p "$out"
tool=$out/compare
if [[ ! -x "$tool" || "$here/compare.swift" -nt "$tool" ]]; then xcrun swiftc -O "$here/compare.swift" -o "$tool"; fi
case "${1:-check}" in
  keep) shift; [[ $# -gt 0 ]] || { echo 'Name each picture to keep, such as 1280-start' >&2; exit 2; }; exec "$tool" keep "$out/now" "$here/kept" "$@" ;;
  measure) shift; exec "$tool" measure "$@" ;;
  check|order|reference) ;;
  *) sed -n '2,7p' "$0" >&2; exit 2 ;;
esac
[[ -d .fastblood/desktop ]] || { echo 'Run fastblood check first' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -R app engine product .fastblood package.lock "$work/"
cp "$here/host.blood.txt" "$work/.fastblood/desktop/main.blood"
sed -E 's/"(tools[^"]*)",? ?//g' workspace.blood > "$work/workspace.blood"
(cd "$work"; blood build desktop.main -o look </dev/null) >&2
if [[ "${1:-check}" == order ]]; then to=$out/reversed; order=reversed; else to=$out/now; order=; fi
rm -rf "$to"; mkdir -p "$to"
# Each width is a process of its own; the two run side by side.
runs=()
for width in 1280 900; do
  FASTBLOOD_DATA="$work/data-$width" "$work/look" "$to" examples/night-run.json "$width" ${order:+"$order"} </dev/null &
  runs+=($!)
done
bad=0
for one in "${runs[@]}"; do wait "$one" || bad=1; done
[[ "$bad" == 0 ]] || exit 1
# Not exec: the trap has to remove the working copy.
if [[ "${1:-check}" == reference ]]; then "$tool" reference "$out/now" "${2:-$out/reference}"; exit; fi
"$tool" check "$to" "$here/kept" "$out/changed"
