#!/usr/bin/env bash
# Runs the live framework cycle in the Codespace, at the framework's own interval (config/framework.json
# cycle_interval_minutes, 1 for M1), 30 s after each bar closes, while the codespace is up.
#
# Loop mode (audit 2026-12-16): when automation is on, one Python process runs the whole session
# (`pipeline --loop`), so the terminal connection and Python start are paid once, not once per cycle.
# When automation is off, a single cycle still runs if a position may be open (management continues),
# and otherwise the call exits at once.
#
# It goes through scripts/wine/wine_python.sh, so the same gates as on the servers apply: the kill switch,
# DRY_RUN, the enabled strategies and the validation gate. It places no order unless all of them allow it.
# Started and stopped by scripts/codespace.sh.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGS="$HOME/.cache/algolab-run"
mkdir -p "$LOGS"

INTERVAL_MIN="$(python3 -c "import json,sys; print(int(json.load(open(sys.argv[1]))['cycle_interval_minutes']))" "$ROOT/config/framework.json")" || INTERVAL_MIN=""
if [[ -z "$INTERVAL_MIN" || "$INTERVAL_MIN" -le 0 ]]; then
  echo "cannot read cycle_interval_minutes from config/framework.json; scheduler not started" >&2
  exit 1
fi
INTERVAL=$(( INTERVAL_MIN * 60 ))

automation_on() {
  (cd "$ROOT" && PYTHONPATH=src python3 -c "import sys; from algolab.ops import automation; \
    sys.exit(0 if automation.is_enabled() else 1)") >/dev/null 2>&1
}

while true; do
  now=$(date +%s)
  next=$(( (now / INTERVAL + 1) * INTERVAL + 30 ))
  sleep $(( next - now ))
  if automation_on; then
    # Loop until automation or the kill switch turns the session off; then wait for the next bar.
    bash "$ROOT/scripts/wine/wine_python.sh" -m algolab.live.pipeline --loop >>"$LOGS/framework.log" 2>&1 || true
  else
    bash "$ROOT/scripts/wine/wine_python.sh" -m algolab.live.pipeline >>"$LOGS/framework.log" 2>&1 || true
  fi
done
