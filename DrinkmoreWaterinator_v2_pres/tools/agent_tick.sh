#!/bin/bash
# agent_tick.sh — ein Tick im Agent-Entscheidungsmodus (AGENTS.md Abschnitt 11).
# 1) Daten-Tick ohne Regelbetrieb (collect.py --collect; YHTDN feuert im Code)
# 2) Fällige Konsultation (state.next_consult_at) → consult.py (headless Agent)
# Ohne Marker-Datei agent_mode.on: verhält sich wie tick.sh (Formelbetrieb).
# Start: bash tools/agent_tick.sh [--demo]
cd "$(dirname "$0")/.." || { echo "Projektordner nicht gefunden"; exit 1; }

DEMO_FLAG=""
[ "$1" = "--demo" ] && DEMO_FLAG="--demo"

if [ ! -f agent_mode.on ]; then
  exec bash tools/tick.sh $DEMO_FLAG
fi

OUT=$(.venv/bin/python tools/collect.py --collect $DEMO_FLAG 2>&1)
RC=$?
if [ $RC -ne 0 ]; then
  echo "$(date '+%F %T') collect --collect exit=$RC"
  echo "$OUT"
  exit 0
fi
if echo "$OUT" | grep -q "PUMP ERROR"; then
  echo "$(date '+%F %T') $OUT"
fi

DUE=$(.venv/bin/python - <<'PY'
import json
from datetime import datetime
try:
    s = json.load(open("data/state.json"))
    n = s.get("next_consult_at")
    # Frischer State (kein next_consult_at) → sofort konsultieren (Show-Start, §12)
    due = (n is None or datetime.now() >= datetime.fromisoformat(n)) and not s.get("exhausted")
    print(1 if due else 0)
except Exception:
    print(0)
PY
)
if [ "$DUE" = "1" ]; then
  COUT=$(.venv/bin/python tools/consult.py $DEMO_FLAG 2>&1)
  [ -n "$COUT" ] && echo "$(date '+%F %T') $COUT"
fi
