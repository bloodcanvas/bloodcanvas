#!/bin/bash
# Smoke-check only the named, isolated simulator. Do not select a user's booted phone.
set -euo pipefail
cd "$(dirname "$0")/../.."
app=${1:-build/ios-scene/bloodcanvas.app}
device=${2:?Pass the UDID of a Blood Canvas QA simulator}
[[ "$device" =~ ^[0-9A-Fa-f-]{36}$ ]] && xcrun simctl list devices available | grep -F "Blood Canvas QA ($device)" >/dev/null || {
    echo 'Expected a Blood Canvas QA simulator UDID' >&2
    exit 2
}
bundle=$(plutil -extract CFBundleIdentifier raw "$app/Info.plist")
[[ "$bundle" == "com.fastagi.bloodcanvas" ]] || exit 2
xcrun simctl bootstatus "$device" -b
xcrun simctl install "$device" "$app"
launch=$(xcrun simctl launch --terminate-running-process "$device" "$bundle")
pid=${launch##* }
echo "$launch"
# simctl launch reports success before UIKit evaluates lifecycle requirements.
sleep 6
if ! ps -p "$pid" -o command= | grep -F '/bloodcanvas.app/app' >/dev/null; then
    echo 'Blood Canvas exited before startup completed' >&2
    xcrun simctl spawn "$device" log show --last 1m --style compact --predicate "processID == $pid" | tail -12
    exit 1
fi
mkdir -p build/ios-scene
xcrun simctl io "$device" screenshot build/ios-scene/startup.png
echo 'Blood Canvas running. Inspect build/ios-scene/startup.png to confirm rendering.'
