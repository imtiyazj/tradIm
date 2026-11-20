#!/bin/zsh
# Builds tradIm.app (Release) and installs it into /Applications.
set -euo pipefail
cd "$(dirname "$0")"
xcodegen generate --quiet
xcodebuild -project TradIm.xcodeproj -scheme TradIm -configuration Release \
  -derivedDataPath build -quiet build
APP=build/Build/Products/Release/tradIm.app
if [[ "${1:-}" != "--no-install" ]]; then
  pkill -x tradIm 2>/dev/null || true
  rm -rf /Applications/tradIm.app
  cp -R "$APP" /Applications/
  echo "Installed /Applications/tradIm.app"
  open /Applications/tradIm.app
else
  echo "Built $APP"
fi
