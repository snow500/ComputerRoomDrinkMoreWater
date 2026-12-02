#!/bin/bash
# ticker_loop.sh — Dauer-Betrieb des DrinkMoreWaterinator.
# Alle 60 s: Ist ein Shot fällig? (nur state.json lesen, kein Netz) → sofort voller Tick.
# Alle 180 s: voller Daten-Tick (tools/tick.sh). Fenster 08:00–23:30 (AGENTS.md §8).
# Start: bash tools/ticker_loop.sh — Ausgabe (nur Anomalien) landet auf stdout.
cd "$(dirname "$0")/.." || exit 1

# Präsentationsmodus (AGENTS.md §12): serielle Schleife — Daten-Tick alle 15 s,
# Konsultation inline, sobald fällig (agent_tick.sh prüft next_consult_at selbst).
# Kein Tageszeit-Fenster; Stop mit Strg-C.
if [ -f pres_mode.on ]; then
  TICK_S=$(.venv/bin/python -c 'import json;print(json.load(open("pres_config.json")).get("tick_s",15))' 2>/dev/null || echo 15)
  while true; do
    OUT=$(bash tools/agent_tick.sh 2>&1)
    [ -n "$OUT" ] && echo "$(date '+%F %T') $OUT"
    sleep "$TICK_S"
  done
fi

N=0
while true; do
  H=$(date +%H)
  M=$(date +%M)
  # Fenster 08:00–23:30
  if [ "$H" -ge 8 ] && [ "$H" -le 22 ] || { [ "$H" -eq 23 ] && [ "$M" -lt 30 ]; }; then
    if [ -f agent_mode.on ]; then
      # Agent-Entscheidungsmodus (AGENTS.md §11): Daten-Tick alle 180 s,
      # Konsultation sobald next_consult_at fällig (Prüfung jede Minute).
      DUE=$(python3 - <<'PY'
import json
from datetime import datetime
try:
    s = json.load(open("data/state.json"))
    n = datetime.fromisoformat(s["next_consult_at"]) if s.get("next_consult_at") else None
    print(1 if n and not s.get("exhausted") and datetime.now() >= n else 0)
except Exception:
    print(0)
PY
)
      if [ "$DUE" = "1" ] || [ $((N % 3)) -eq 0 ]; then
        OUT=$(bash tools/agent_tick.sh 2>&1)
        [ -n "$OUT" ] && echo "$(date '+%F %T') $OUT"
      fi
    else
      DUE=$(python3 - <<'PY'
import json
from datetime import datetime
try:
    s = json.load(open("data/state.json"))
    n = datetime.fromisoformat(s["next_shot_at"]) if s.get("next_shot_at") else None
    print(1 if n and not s.get("exhausted") and datetime.now() >= n else 0)
except Exception:
    print(0)
PY
)
      if [ "$DUE" = "1" ] || [ $((N % 3)) -eq 0 ]; then
        OUT=$(bash tools/tick.sh 2>&1)
        [ -n "$OUT" ] && echo "$(date '+%F %T') $OUT"
      fi
    fi
  fi
  N=$((N + 1))
  sleep 60
done
