#!/usr/bin/env bash
# Dev helpers.
#   scripts/dev.sh gen       regenerate protocol types (Swift + Python) from the schema
#   scripts/dev.sh test      run backend tests
#   scripts/dev.sh backend   run the backend in this terminal on a fixed port; then launch the app with
#                            -AUTMBackendPort 8765 -AUTMBackendToken dev   (add AUTM_DEMO=1 for the demo)
#   scripts/dev.sh logs      stream the app's bridge/backend logs
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
  gen)     python3 protocol/gen.py ;;
  test)    (cd backend && uv run pytest -q) ;;
  backend) AUTM_PORT="${AUTM_PORT:-8765}" AUTM_TOKEN="${AUTM_TOKEN:-dev}" uv run --project backend python -m autm ;;
  logs)    /usr/bin/log stream --level info --style compact --predicate 'subsystem == "autm"' ;;
  *)       sed -n '2,7p' "$0"; exit 1 ;;
esac
