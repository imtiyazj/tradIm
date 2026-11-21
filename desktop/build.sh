#!/bin/zsh
# Builds tradIm.app (Release) with the bundled backend + dashboard, signs it
# for this Mac, and installs it into /Applications.
#
#   ./desktop/build.sh               # build + install + launch
#   ./desktop/build.sh --no-install  # build only
#   ./desktop/build.sh --app-only    # skip rebuilding backend/dashboard
set -euo pipefail
cd "$(dirname "$0")"

[[ " $* " == *" --app-only "* && -d build/payload ]] || ./build-backend.sh

xcodegen generate --quiet
xcodebuild -project TradIm.xcodeproj -scheme TradIm -configuration Release \
  -derivedDataPath build -quiet build 2>&1 | grep -v "IDERunDestination\|Using the first of multiple\|platform:macOS\|^{ \|^}$" || true
APP=build/Build/Products/Release/tradIm.app
[[ -d $APP ]] || { echo "xcodebuild failed"; exit 1; }

# Sign with the Apple Development identity when there is one: its signature
# stays the same across rebuilds, so macOS doesn't re-ask for Keychain access.
# Falls back to ad hoc (a Keychain prompt per item after every rebuild).
IDENTITY=$(security find-identity -v -p codesigning | awk -F'"' '/Apple Development/ {print $2; exit}')
IDENTITY=${IDENTITY:--}
echo "Signing with: $IDENTITY"

# Bundle the payload, then sign inside-out: every Mach-O in the backend
# (sandbox-inherit entitlements), then the app itself.
RES=$APP/Contents/Resources
rm -rf $RES/backend $RES/web
cp -R build/payload/backend build/payload/web $RES/
find $RES/backend -type f | while read -r f; do
  if file -b "$f" | grep -q "Mach-O"; then
    codesign --force --sign "$IDENTITY" "$f" 2>/dev/null
  fi
done
codesign --force --sign "$IDENTITY" --entitlements TradIm/Backend.entitlements $RES/backend/tradim-backend
codesign --force --sign "$IDENTITY" --options runtime --entitlements TradIm/TradIm.entitlements $APP
codesign --verify --strict $APP

if [[ " $* " != *" --no-install "* ]]; then
  osascript -e 'quit app "tradIm"' 2>/dev/null || true
  sleep 1
  rm -rf /Applications/tradIm.app
  cp -R $APP /Applications/
  echo "Installed /Applications/tradIm.app"
  open /Applications/tradIm.app
else
  echo "Built $APP"
fi
