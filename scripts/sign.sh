#!/usr/bin/env bash
# Sign a bundled app inside-out with the hardened runtime.
#   scripts/sign.sh path/to/autm-main.app ["Signing Identity"]
# Identity defaults to $AUTM_SIGN_IDENTITY or "Autm Dev" (self-signed: macOS keeps your
# Accessibility/Microphone grants across builds signed with the same certificate).
# A "Developer ID Application: ..." identity adds secure timestamps, as notarization requires.
# AUTM_BUILD_SHA, if set, is written into Info.plist as AUTMBuildSHA first.
set -euo pipefail
cd "$(dirname "$0")/.."

APP="${1:?usage: scripts/sign.sh path/to/autm-main.app [identity]}"
IDENTITY="${2:-${AUTM_SIGN_IDENTITY:-Autm Dev}}"
KEYCHAIN_ARGS=()
[ -n "${AUTM_KEYCHAIN:-}" ] && KEYCHAIN_ARGS=(--keychain "$AUTM_KEYCHAIN")
case "$IDENTITY" in
  "Developer ID"*) TS=(--timestamp) ;;
  *)               TS=(--timestamp=none) ;;
esac
# ${a[@]+"${a[@]}"}: an empty array is "unbound" under set -u in macOS bash 3.2
sign() { codesign --force "${TS[@]}" ${KEYCHAIN_ARGS[@]+"${KEYCHAIN_ARGS[@]}"} --sign "$IDENTITY" "$@"; }

# Debug builds load autm-main.debug.dylib; under the hardened runtime a self-signed (no Team ID) app
# can't load it, so a Debug bundle gets the runtime only on the embedded Python, not the app itself.
APP_RUNTIME=(--options runtime)
if ls "$APP"/Contents/MacOS/*.debug.dylib >/dev/null 2>&1; then
  echo "note: Debug build, app signed without the hardened runtime (fine for testing, not for release)"
  APP_RUNTIME=()
fi

if [ -n "${AUTM_BUILD_SHA:-}" ]; then
  PLIST="$APP/Contents/Info.plist"
  /usr/libexec/PlistBuddy -c "Delete :AUTMBuildSHA" "$PLIST" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c "Add :AUTMBuildSHA string $AUTM_BUILD_SHA" "$PLIST"
fi

RES="$APP/Contents/Resources"
if [ -d "$RES/python" ]; then
  echo "==> native code in the embedded Python"
  count=0
  while IFS= read -r -d '' f; do
    if file -b "$f" | grep -q "Mach-O"; then
      ENT=()
      # Playwright's Node needs JIT; signed without it, every browser step failed on the installed app
      case "$f" in */playwright/driver/node) ENT=(--entitlements config/node.entitlements) ;; esac
      sign --options runtime ${ENT[@]+"${ENT[@]}"} "$f" >/dev/null 2>&1 \
        || { echo "failed: $f" >&2; sign --options runtime ${ENT[@]+"${ENT[@]}"} "$f"; }
      count=$((count + 1))
    fi
  done < <(find "$RES/python" -type f \( -name "*.so" -o -name "*.dylib" -o -perm -u+x \) -print0)
  echo "    $count libraries"
  PYBIN="$(cd "$RES/python/bin" && pwd -P)/$(readlink "$RES/python/bin/python3" || echo python3)"
  sign --options runtime --entitlements config/python.entitlements "$PYBIN"
fi

echo "==> app ($IDENTITY)"
sign ${APP_RUNTIME[@]+"${APP_RUNTIME[@]}"} --entitlements config/autm-main.entitlements "$APP"

codesign --verify --deep --strict "$APP"
codesign -d --entitlements - --xml "$APP" >/dev/null
echo "signed and verified: $APP"
