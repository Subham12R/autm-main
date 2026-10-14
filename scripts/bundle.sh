#!/usr/bin/env bash
# Embed Python + the backend into a built app so it runs without uv or the repo.
#   scripts/bundle.sh path/to/autm-main.app
# Result: Contents/Resources/python   (python-build-standalone, via uv, pinned below)
#         Contents/Resources/backend  (the autm package, byte-compiled)
# Run scripts/sign.sh afterwards: adding files breaks the app's signature.
set -euo pipefail
cd "$(dirname "$0")/.."

PY_VERSION="3.13.14"          # bump deliberately; uv installs python-build-standalone builds
APP="${1:?usage: scripts/bundle.sh path/to/autm-main.app}"
RES="$APP/Contents/Resources"
[ -d "$APP/Contents/MacOS" ] || { echo "not an app bundle: $APP" >&2; exit 1; }

echo "==> Python $PY_VERSION"
uv python install "$PY_VERSION" >/dev/null
SRC="$(dirname "$(dirname "$(uv python find --managed-python "$PY_VERSION")")")"
SRC="$(cd "$SRC" && pwd -P)"
rm -rf "$RES/python" "$RES/backend"
ditto "$SRC" "$RES/python"
PY="$RES/python/bin/python3"
"$PY" -c 'import sys; assert sys.version_info[:2] == (3, 13), sys.version'

# what an agent backend never needs (Tk, IDLE, the test suite, pip itself)
LIB="$RES/python/lib/python3.13"
rm -rf "$RES/python/share" "$RES/python/include" "$RES/python/lib/pkgconfig" \
       "$RES/python/lib/"{itcl*,tcl*,tk*,thread*,libtcl*,libtk*} \
       "$LIB/"{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data} \
       "$LIB/lib-dynload/_tkinter"* "$LIB/site-packages/pip"* \
       "$RES/python/bin/"{idle*,pip*,pydoc*,python3*-config} \
       "$LIB/EXTERNALLY-MANAGED"
find "$RES/python/lib" -name "config-3.13-darwin" -type d -prune -exec rm -rf {} +

echo "==> dependencies (uv.lock)"
REQ="$(mktemp -t autm-req)"
uv export --project backend --frozen --no-dev --no-hashes --no-emit-project --quiet -o "$REQ"
uv pip install --python "$PY" --no-cache --quiet --link-mode copy -r "$REQ"
rm -f "$REQ"

echo "==> backend"
mkdir -p "$RES/backend"
rsync -a --exclude "__pycache__" --exclude "*.pyc" backend/autm "$RES/backend/"

echo "==> slimming + byte-compiling"
find "$RES/python" "$RES/backend" -name "__pycache__" -type d -prune -exec rm -rf {} +
# type stubs aren't needed, except __init__.pyi: lazy_loader packages (librosa, scikit-image) import from it,
# and without it Gemma's eyes (mlx-vlm -> transformers -> librosa) can't load
find "$RES/python" -name "*.pyi" ! -name "__init__.pyi" -delete
"$PY" -m compileall -q -j 0 -o 1 "$RES/backend" "$LIB" >/dev/null || true   # faster cold start; bundle is read-only later

echo "==> smoke test"
PYTHONHOME="$RES/python" PYTHONPATH="$RES/backend" PYTHONNOUSERSITE=1 \
  "$PY" -c 'import autm.server, autm.models.clef, autm.models.embedder, autm.models.gemma, mlx.core, mlx_lm, mlx_vlm, mlx_embeddings; print("imports ok")'

du -sh "$RES/python" "$RES/backend"
