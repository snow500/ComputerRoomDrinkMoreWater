#!/bin/bash
# Tick-Wrapper für den Cron-Job (no_agent): still bei Erfolg, Output nur bei Anomalien.
cd "/Users/till/Documents/KISD/KISD Master/computerroom/ComputerRoomDrinkMoreWater/DrinkmoreWaterinator_v1" || { echo "Projektordner nicht gefunden"; exit 1; }

OUT=$(.venv/bin/python tools/collect.py 2>&1)
RC=$?

# collect.py selbst gecrasht
if [ $RC -ne 0 ]; then
  echo "collect.py exit=$RC"
  echo "$OUT"
  exit 0
fi

# Aktuator-Probleme (sicherheitsrelevant) -> laut; reine Quellen-Fehler stehen im Dashboard
if echo "$OUT" | grep -q "PUMP-FEHLER"; then
  echo "$OUT"
fi
