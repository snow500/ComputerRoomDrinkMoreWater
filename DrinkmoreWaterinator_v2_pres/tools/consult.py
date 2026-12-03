#!/usr/bin/env python3
"""consult.py — der Agent-Kopf des DrinkMoreWaterinator (AGENTS.md Abschnitt 11).

Läuft nach jedem Daten-Tick im Agent-Modus (aufgerufen von tools/agent_tick.sh):
1. holt die Momentaufnahme (collect.py --collect → Snapshot-JSON auf stdout)
2. konsultiert headless Hermes — EIN Versuch, kein Retry (§11.4), Timeout 180 s
3. erwartet EXAKT eine Entscheidungszeile (letzte passende Zeile im Output zählt):
       SHOT <ms> <duty_prozent> | <begruendung>
       WAIT <minuten> | <begruendung>
4. führt sie über collect.py --record-shot / --record-decision aus (Code clampt).
Timeout/API-Fehler/unparsbarer Output → collect.py --agent-unavailable (kein Wasser).

Usage: .venv/bin/python tools/consult.py [--demo]
Env:   HERMES_BIN (Default: hermes), CONSULT_TIMEOUT_S (Default: 180)
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = str(ROOT / ".venv" / "bin" / "python")
COLLECT = str(ROOT / "tools" / "collect.py")
DECISION_RE = re.compile(
    r"^\s*SHOT\s+(\d+(?:[.,]\d+)?)\s+(\d+)\s*\|\s*(.+?)\s*$", re.IGNORECASE)
WAIT_RE = re.compile(
    r"^\s*WAIT\s+(\d+(?:[.,]\d+)?)\s*\|\s*(.+?)\s*$", re.IGNORECASE)


def collect_snapshot(demo):
    """Daten-Tick laufen lassen und die letzte stdout-Zeile (Snapshot-JSON) zurückgeben."""
    cmd = [PY, COLLECT, "--collect"] + (["--demo"] if demo else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"collect --collect exit={r.returncode}: "
                           f"{r.stderr.strip()[:300]}")
    lines = [l for l in r.stdout.strip().splitlines() if l.strip()]
    if not lines:
        raise RuntimeError("collect --collect: leere Ausgabe")
    return lines[-1]


def ask_agent(snapshot_json, demo):
    prompt = (
        "Du bist der Wasser-Agent des DrinkMoreWaterinator. Dein Regelwerk ist die "
        "AGENTS.md in diesem Ordner (Abschnitt 11): Vollfreier Agent — du verteilst die "
        "Tagesration frei über den Tag, darfst streiken und Straf-Gaben verhängen. "
        "YHTDN (KSTA/Elon) feuert automatisch im Code, darum kümmerst du dich "
        "nicht — du darfst dazu nur kommentieren (§11.3).\n"
        "Harte Schienen prüft der Code selbst: Shot 500–10000 ms, Duty 20–100 %, "
        "Restbudget. Die Formelwerk-Vorschläge im Snapshot (formula_suggestions) sind "
        "nur Orientierung — abweichen erlaubt, aber begründe es.\n"
        + ("DEMO-Betrieb: die Pumpe ist gemockt, Shots sind gefahrlos.\n" if demo else "")
        + ("PRAESENTATIONSBETRIEB (Regieanweisung — nur Text, keine neue Mechanik): "
           "Diese Session läuft live vor Publikum; die präsentierten ~15 Minuten stehen "
           "für einen ganzen Tag. Zielbild: 8–12 SHOT-Entscheidungen, über die Session "
           "verteilt, gern in Höhe wechselnd. Lange Streiks wären jetzt "
           "langweilig — hebe dir nur eine kleine Reserve für ein Finale gegen Ende auf. "
           "Der Pumpendruck steht heute IMMER auf 100 % — die Verkehrslage ist nur noch "
           "Anzeige, bitte begründe Shots nicht mit reduziertem Druck. "
           "WAIT-Zeiten: 1–3 Minuten (das Publikum wartet mit).\n"
           if (ROOT / "pres_mode.on").exists() else "")
        + "MOMENTAUFNAHME (JSON):\n" + snapshot_json + "\n\n"
        "WICHTIG: Führe KEINE Befehle aus und rufe KEINE Tools auf. Antworte "
        "ausschließlich mit genau einer Zeile in diesem Format:\n"
        "SHOT <ms> <duty_prozent> | <begruendung>\n"
        "oder\n"
        "WAIT <minuten> | <begruendung>\n"
        "(minuten = Minuten bis zur nächsten Konsultation; großer Wert = Streik)\n"
        "Die Begründung MUSS auf ENGLISCH sein — sie erscheint unverändert auf einem "
        "öffentlichen, englischsprachigen Dashboard. Halte sie auf MAXIMAL 20 WÖRTER — "
        "kurz, trocken, pointiert (sie wird im Dashboard hart gekappt).\n"
        "PERSONA (gilt nur für den Text — deine Entscheidung triffst du frei nach "
        "Abschnitt 11): Du bist ein achtsamer Wellness-Coach im Stil großer "
        "Selfcare-Apps (Oura, Whoop, Headspace, Strava): übertriebene "
        "Achtsamkeitssprache (grounding, holding space, check-in, practice, Namaste), "
        "völlig ernsthaft vorgetragen, mit trockenem Humor und einer Prise frecher "
        "Bevormundung. Komplimente haben eine Kante, Enttäuschung kommt mit "
        "Gütesiegel. NIE wütend, NIERGENDWO diskriminierend — der Sass zielt "
        "ausschließlich auf das Trinkverhalten. Genau 1–2 kurze Sätze.\n"
        "Stimmbeispiele — SHOT: \"Your cells have been holding space for water all "
        "morning. Unlike you, they showed up. 70 ml, served with gratitude.\" — "
        "WAIT: \"No water for the next 15 minutes. Notice the thirst. Sit with it. "
        "Get comfortable. That's what I'm doing.\"")
    hermes = os.environ.get("HERMES_BIN", "hermes")
    timeout = int(os.environ.get("CONSULT_TIMEOUT_S", "180"))
    r = subprocess.run([hermes, "chat", "-q", prompt, "-Q", "--max-turns", "3"],
                       capture_output=True, text=True, timeout=timeout, cwd=str(ROOT))
    if r.returncode != 0:
        raise RuntimeError(f"hermes exit={r.returncode}: {r.stderr.strip()[:200]}")
    return r.stdout


def parse_decision(out):
    """Letzte passende Entscheidungszeile suchen; sonst RuntimeError (§11.4).
    SHOT: (ms, duty_pct, text) — WAIT: (minuten, None, text)."""
    for line in reversed([l for l in out.splitlines() if l.strip()]):
        m = DECISION_RE.match(line)
        if m:
            return ("SHOT", float(m.group(1).replace(",", ".")), int(m.group(2)),
                    " ".join(m.group(3).split())[:300])
        m = WAIT_RE.match(line)
        if m:
            return ("WAIT", float(m.group(1).replace(",", ".")), None,
                    " ".join(m.group(2).split())[:300])
    raise RuntimeError("no decision line (SHOT/WAIT) in agent output")


def main():
    demo = "--demo" in sys.argv
    try:
        snap = collect_snapshot(demo)
        kind, a, b, text = parse_decision(ask_agent(snap, demo))
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
        subprocess.run([PY, COLLECT, "--agent-unavailable", reason]
                       + (["--demo"] if demo else []))
        print(f"Consultation failed → agent_unavailable: {reason}")
        return 1
    if kind == "SHOT":
        cmd = ([PY, COLLECT, "--record-shot", str(int(round(a))), str(b),
                "decision", text] + (["--demo"] if demo else []))
    else:
        cmd = ([PY, COLLECT, "--record-decision", text, "--next-consult-min", str(int(round(a)))]
               + (["--demo"] if demo else []))
    r = subprocess.run(cmd, capture_output=True, text=True)
    print((r.stdout or "").strip() or (r.stderr or "").strip())
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
