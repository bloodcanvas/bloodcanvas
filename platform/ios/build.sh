#!/bin/bash
# Link a scene-aware app without modifying FastBlood's generated sources.
set -euo pipefail
cd "$(dirname "$0")/../.."
case "${1:-}" in
    "") fastblood build ios ;;
    --relink) ;;
    *) echo "Usage: $0 [--relink]" >&2; exit 2 ;;
esac
source_dir=build/ios
native=.fastblood/ios/native
dest=build/ios-scene/bloodcanvas.app
mkdir -p "$dest"
cp "$source_dir/bloodcanvas.app/Info.plist" "$dest/Info.plist"
plutil -replace UIApplicationSceneManifest -json '{
  "UIApplicationSupportsMultipleScenes": false,
  "UISceneConfigurations": {
    "UIWindowSceneSessionRoleApplication": [{
      "UISceneConfigurationName": "Canvas",
      "UISceneClassName": "UIWindowScene",
      "UISceneDelegateClassName": "CanvasSceneDelegate"
    }]
  }
}' "$dest/Info.plist"
plutil -lint "$dest/Info.plist"
xcrun --sdk iphonesimulator clang -std=c23 -fobjc-arc -O2 \
    -target arm64-apple-ios17.4-simulator \
    -I "$source_dir" -I "$native" -I "$native/mac" \
    platform/ios/main.m "$native/BloodViewController.m" "$native/mac/metal_mac.m" \
    "$source_dir/libapp.a" -o "$dest/app" \
    -framework UIKit -framework Metal -framework QuartzCore -framework CoreText \
    -framework CoreGraphics -framework ImageIO -framework UniformTypeIdentifiers \
    -framework CoreVideo -framework IOSurface
echo "Built $dest for the arm64 iOS simulator"
