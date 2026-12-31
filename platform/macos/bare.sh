#!/bin/bash
# Runs a command as on a Mac without developer tools: bare.sh HOME [NAME=VALUE...] COMMAND [ARGUMENT...]
# It gets a home folder of its own, only the PATH of the system, and no way to Homebrew, Blood, Python, Xcode or this
# repository. Put an assistant in HOME/.local/bin first. This is still the same Mac, with its macOS and its approvals.
#
# On a new Mac git, python3, xcrun and the like are stubs of Apple that open a window to install the developer tools.
# Here they can't start, so no window opens. HOME/stubs.log lists who asked for one by name: it has to stay empty.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && git rev-parse --path-format=absolute --git-common-dir)
mkdir -p "$1/tmp" "$1/spy"
home=$(cd "$1" && pwd -P)
shift
rules='(version 1)
(allow default)
(deny file-read* file-write* process-exec*
  (subpath "/opt/homebrew") (subpath "/usr/local") (subpath "/Library/Frameworks/Python.framework")
  (subpath "/Library/Developer") (subpath "/Applications/Xcode.app") (subpath (param "CODE"))
  (subpath (string-append (param "OWN") "/.blood")) (subpath (string-append (param "OWN") "/.local")))
(deny process-exec*'
for stub in $(find /usr/bin -samefile /usr/bin/python3); do
    rules="$rules (literal \"$stub\")"
    name=${stub##*/}
    printf '#!/bin/sh\necho "%s $*" >> "%s/stubs.log"\nexit 1\n' "$name" "$home" > "$home/spy/$name"
    chmod +x "$home/spy/$name"
done
cd "$home"
exec /usr/bin/sandbox-exec -D OWN="$HOME" -D CODE="$(dirname "$repo")" -p "$rules)" \
    /usr/bin/env -i PATH="$home/spy:/usr/bin:/bin" HOME="$home" TMPDIR="$home/tmp/" USER="$USER" LANG=zh_CN.UTF-8 "$@"
