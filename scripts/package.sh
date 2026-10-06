#!/usr/bin/env bash
# Build a release: Release build -> embedded Python -> signed -> dist/Autm-<sha7>.{dmg,zip} + SHA256SUMS.txt
#   scripts/package.sh
# Env: AUTM_SIGN_IDENTITY (default "Autm Dev"), AUTM_KEYCHAIN (CI), AUTM_NOTARIZE=1 with
#      APPLE_ID / APPLE_TEAM_ID / APPLE_APP_PASSWORD (needs a "Developer ID Application" identity).
set -euo pipefail
cd "$(dirname "$0")/.."

SHA="$(git rev-parse HEAD)"
SHORT="${SHA:0:7}"
# a local build with uncommitted changes says so, instead of passing for the commit's own build
[ -n "$(git status --porcelain --untracked-files=no)$(git ls-files --others --exclude-standard -- AUTM backend protocol scripts)" ] \
  && SHORT="$SHORT-dirty"
DIST="dist"
DERIVED="build/release"
NAME="Autm-$SHORT"

echo "==> Release build ($SHORT)"
rm -rf "$DERIVED" "$DIST/Autm.app" "$DIST/$NAME.dmg" "$DIST/$NAME.zip"      # earlier builds' files stay
xcodebuild -project autm-main.xcodeproj -scheme autm-main -configuration Release \
  -derivedDataPath "$DERIVED" CODE_SIGNING_ALLOWED=NO build -quiet
mkdir -p "$DIST"
APP="$DIST/Autm.app"
ditto "$DERIVED/Build/Products/Release/autm-main.app" "$APP"

scripts/bundle.sh "$APP"
AUTM_BUILD_SHA="$SHA" scripts/sign.sh "$APP"

echo "==> dmg"
STAGE="$(mktemp -d)"
ditto "$APP" "$STAGE/Autm.app"
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "Autm" -srcfolder "$STAGE" -fs HFS+ -format UDZO -ov "$DIST/$NAME.dmg"
rm -rf "$STAGE"
codesign --force --sign "${AUTM_SIGN_IDENTITY:-Autm Dev}" ${AUTM_KEYCHAIN:+--keychain "$AUTM_KEYCHAIN"} "$DIST/$NAME.dmg"

if [ "${AUTM_NOTARIZE:-0}" = "1" ]; then
  echo "==> notarizing"
  xcrun notarytool submit "$DIST/$NAME.dmg" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
    --password "$APPLE_APP_PASSWORD" --wait
  xcrun stapler staple "$DIST/$NAME.dmg"
  xcrun stapler staple "$APP"
fi

echo "==> zip"
ditto -c -k --keepParent "$APP" "$DIST/$NAME.zip"
rm -rf "$APP"
(cd "$DIST" && shasum -a 256 "$NAME.dmg" "$NAME.zip" > SHA256SUMS.txt)
ls -lh "$DIST"
