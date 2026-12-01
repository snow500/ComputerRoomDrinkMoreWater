#!/bin/bash
# ticker_loop.sh — Dauer-Betrieb des DrinkMoreWaterinator auf Rechnern ohne cron-Zugriff.
# Alle 3 Minuten ein Tick (tools/tick.sh), nur 08:00–23:30 (AGENTS.md §8).
# Start: bash tools/ticker_loop.sh   — Ausgabe (nur Anomalien) landet auf stdout.
cd "$(dirname "$0")/.." || exit 1

while true; do
  H=$(date +%H)
  M=$(date +%M)
  # Fenster 08:00–23:30
  if [ "$H" -ge 8 ] && [ "$H" -le 22 ] || { [ "$H" -eq 23 ] && [ "$M" -lt 30 ]; }; then
    OUT=$(bash tools/tick.sh 2>&1)
    [ -n "$OUT" ] && echo "$(date '+%F %T') $OUT"
  fi
  sleep 180
done
