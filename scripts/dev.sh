#!/usr/bin/env bash
# Dev helpers.
#   scripts/dev.sh gen       regenerate protocol types (Swift + Python) from the schema
#   scripts/dev.sh test      run backend tests
#   scripts/dev.sh backend   run the backend in this terminal on a fixed port; then launch the app with
#                            -AUTMBackendPort 8765 -AUTMBackendToken dev   (add AUTM_DEMO=1 for the demo)
#   scripts/dev.sh logs      stream the app's bridge/backend logs
#   scripts/dev.sh bench     actor benchmark over snapshot fixtures (add --laya on the Mac for the real double-check)
#   scripts/dev.sh train     train Laya's head on the decision log + taught skills (keeps it only if better)
#   scripts/dev.sh package   release build with embedded Python, signed -> dist/ (what CI publishes)
#   scripts/dev.sh synth     generate synthetic Laya training data (in-app navigation, routing, guard)
#   scripts/dev.sh laya-bench  benchmark Laya: shipped head vs the current one, on the synthetic sets
set -euo pipefail
cd "$(dirname "$0")/.."

case "${1:-}" in
  gen)     python3 protocol/gen.py ;;
  test)    (cd backend && uv run pytest -q) ;;
  backend) AUTM_PORT="${AUTM_PORT:-8765}" AUTM_TOKEN="${AUTM_TOKEN:-dev}" uv run --project backend python -m autm ;;
  logs)    /usr/bin/log stream --level info --style compact --predicate 'subsystem == "autm"' ;;
  bench)   shift; (cd backend && uv run python -m autm.actor.bench "$@") ;;
  train)   shift; (cd backend && uv run python -m autm.learn.train --from-log $(ls "${AUTM_DATA_DIR:-$HOME/Library/Application Support/Autm}"/skills/*.examples.jsonl 2>/dev/null | sed 's/^/--data /') "$@") ;;
  package) scripts/package.sh ;;
  synth)   shift; (cd backend && uv run python -m autm.learn.synth "$@") ;;
  laya-bench)
    D="${AUTM_DATA_DIR:-$HOME/Library/Application Support/Autm}/synth"
    for a in base current; do
      echo "== $a"; (cd backend && uv run python -m autm.learn.evaluate --data "$D/synth-heldout.jsonl" --adapter "$a")
      (cd backend && uv run python -m autm.learn.evaluate --data "$D/synth-train.jsonl" --heldout-only --adapter "$a")
    done ;;
  *)       sed -n '2,12p' "$0"; exit 1 ;;
esac
