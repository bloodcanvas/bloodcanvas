#!/bin/bash
# The parts don't depend on each other, so they run side by side. Each says what it did when it is done.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

files() {
    xcrun clang -std=gnu23 -fobjc-arc -Wall -Wextra -Werror -O2 FilesTests.m -o "$work/test" \
        -framework AppKit -framework ImageIO -framework CoreGraphics -framework UniformTypeIdentifiers
    "$work/test" "$work"
}
pointer() {
    xcrun clang -std=gnu23 -fobjc-arc -Wall -Wextra -Werror -O2 PointerTests.m -o "$work/pointer" -framework AppKit
    "$work/pointer"
}
server() {
    xcrun clang -std=gnu23 -fobjc-arc -Wall -Wextra -Werror -O2 ServerTests.m -o "$work/window" -framework Foundation
    python3 -B test_serve.py "$work/window"
}
package() { python3 -B test_package.py; }
runtime() { python3 -B test_runtime.py; }
probe() { python3 -B probe.py; }

parts=(files pointer server package runtime probe) pids=()
for part in "${parts[@]}"; do
    (set -e; "$part") >"$work/$part.log" 2>&1 &
    pids+=($!)
done
failed=0
for i in "${!parts[@]}"; do
    code=0
    wait "${pids[$i]}" || code=$?
    cat "$work/${parts[$i]}.log"
    echo "${parts[$i]}: exit $code"
    [ "$code" = 0 ] || failed=1
done
exit $failed
