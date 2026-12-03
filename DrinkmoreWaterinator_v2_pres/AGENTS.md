# AGENTS.md — DrinkMoreWaterinator v1

Dieses Dokument ist **die** Betriebsanleitung für den Agenten (Hermes), der das
Projekt „ComputerRoomDrinkMoreWater" betreibt. Der Agent ist das Gehirn: Er holt
Daten von APIs, interpretiert sie nach den Regeln unten, steuert über USB-Serial
den Arduino (Uno R3 + L293D-Shield, 12-V-Pumpe) an und füttert das Dashboard.
Arduino und Dashboard sind bewusst dumm — alle Logik steht hier.

Projektordner: `/Users/till/Documents/KISD/KISD Master/computerroom/ComputerRoomDrinkMoreWater/DrinkmoreWaterinator_v2_pres`
(Pfade unten relativ zu diesem Ordner; Pfad wegen Leerzeichen immer quoten.
v1 bleibt der Produktionsstand — der Cron-Job 07316e417b68 ist an v1 gebunden.)
Referenz-Implementierung der v0: `../weird-hydrator_v0_mitPi/` (Python-Daemon, nur lesen).

> Status: v1-Entwurf. Die Interpretationsregeln (Abschnitt 5) sind bewusst
> konfigurierbar und werden gemeinsam nachjustiert — Grundgerüst zuerst.

---

## 1. Sicherheitsregeln (harte Limits — nie verletzen)

1. **Max. Shot-Dauer 10 000 ms** pro `PUMP`-Befehl (Firmware-Cap 30 000 ms ist nur zweite Schranke).
2. **Tagesbudget max. 5 000 ml** (`budget_max_l`). Erreicht → keine Shots mehr, auch keine YHTDN.
3. **Pumpe nie trocken lassen.** Der Agent hat keinen Wassersensor — Schläuche im
   Reservoir sind Nutzerverantwortung; bei Aufbauänderungen daran erinnern.
4. **Kein Wiederholversuch** nach Serial-Fehlern (`ERR BUSY`, Timeout, Port weg):
   Shot verfällt, Fehler in `log.jsonl` (`pump_error`), nächster regulärer Takt.
5. Motor läuft nur `FORWARD` (Firmware erzwingt das).
6. Keys ausschließlich aus `secrets.local.json` (ist gitignored, nie committen, nie in Logs/Chats zitieren).

## 2. Systemübersicht

```
Cron (alle 3 Min, 08:00–23:30) → Agent:
  1. abgelaufene Datenquellen abrufen (Tabelle Abschnitt 9)
  2. Regeln Abschnitt 5 anwenden (State: data/state.json)
  3. fällige Shots per Serial feuern (Abschnitt 7)
  4. dashboard/status.json + data/log.jsonl schreiben
Dashboard: statisch, localhost:8000 (python3 -m http.server in diesem Projektordner), pollt status.json alle 2 s
```

## 3. Serial-Protokoll (Arduino)

9600 Baud, Zeilen mit `\n`. Arduino antwortet zeilenweise. Beim Port-Öffnen auf `READY` warten
(Auto-Reset). Port-Autodetect: `/dev/cu.usbmodem*` bzw. `/dev/cu.usbserial*`.
CLI: `.venv/bin/python tools/pump.py PING|STOP|"PUMP <ms> <duty>"` (wartet auf `DONE`; pyserial liegt im Projekt-venv `.venv/`).

| Befehl | Antwort | Bedeutung |
|---|---|---|
| `PING` | `PONG` | Verbindungstest |
| `PUMP <ms> <duty>` | `OK PUMP <ms> <duty>`, nach Ende `DONE <ms>` | Shot: **zuerst 5 s LED-Vorwarnung** (rote LED an A0, 250 ms an/aus), dann Stotterbetrieb (Zyklus 1,5 s, duty = AN-Anteil in %). Die Vorwarnung sitzt in der Firmware und gilt damit für jeden Aufrufer (Agent, YHTDN, manuell) |
| `STOP` | `OK STOP` + `DONE <rest_ms>` falls Shot abgebrochen | Sofort aus — Sicherheitsventil. **Die 5-s-Vorwarnung wird NICHT abgebrochen** (Deko, Beschluss Till 02.12.2026) — ein STOP während der Warnung verhindert den Shot also nicht |
| `LED ON` / `LED OFF` | `OK LED ON` / `OK LED OFF` | Rote LED (A0) manuell steuern; Vorwarnung übersteuert sie temporär, nach dem Shot ist sie aus |
| sonst | `ERR UNKNOWN` / `ERR RANGE` / `ERR BUSY` | — |

Sketch: `arduino/pump_controller/pump_controller.ino` (Motorport M2, wie getestet).

## 4. Datenquellen (7 Kochrezepte)

Abruf-Fehler sind unkritisch: Wert überspringen, `last_error` setzen, RegelBetrieb läuft weiter.
Fehlende Werte fließen „neutral“ in die Regeln ein.

### 4.1 Rheinpegel Köln (Regel 1a) — Intervall 600 s
1. `GET https://infranode.dev/api/v1/cities/koeln/water-level` → `payload.value` (cm) = `level_cm`.
2. Fallback: `GET https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations/K%C3%96LN/W/currentvalue.json` → `{value, timestamp}`.

### 4.2 Zufallsort: Regen 24 h + Temperatur (Regel 1b + 6) — Intervall 1800 s
Ort **1× pro Tag** neu würfeln: `lat = uniform(-60, 70)`, `lon = uniform(-180, 180)`,
Reverse-Geocoding via `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=…&lon=…&zoom=10`
(**max. 1 req/s**; Ozean-Treffer → neu würfeln, max. 6 Versuche, sonst „Mitten im Nirgendwo“).
Wetter: `GET https://api.open-meteo.com/v1/forecast?latitude=…&longitude=…&hourly=precipitation&current=temperature_2m&past_days=1&forecast_days=1&timezone=UTC`
→ `rain24_mm` = Summe der letzten 24 belegten `hourly.precipitation`-Werte rückwärts ab jetzt,
`temp_c` = `current.temperature_2m`, `place` = `display_name` (max. 80 Zeichen).

### 4.3 Nestlé-Kurs (Regel 3) — Intervall 300 s
1. `GET https://query1.finance.yahoo.com/v8/finance/chart/NESN.SW?range=1d&interval=5m` → `chart.result[0].meta.regularMarketPrice` (CHF).
2. Fallback Stooq: `GET https://stooq.com/q/l/?s=nesn.sw&f=sd2t2ohlcv&h&e=csv` → Zeile 2, Spalte 7 (close).

### 4.4 Verspätete Züge Köln Hbf (Regel 4) — Intervall 480 s
`POST https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/arrivals`
JSON-Body: `{"stopPlaceOrStation":{"evaNumbers":["8000207"]},"maxViaStops":0,"maxEntriesPerTransportType":25,"languages":["deu"]}`
Header: `DB-Api-Key` + `DB-Client-Id` (aus `secrets.local.json`), `Accept: application/json`,
**normaler Browser-UA** (eigene UA → WAF antwortet 406!).
Verspätung = `time` − `timeSchedule` (ISO, `Z`→`+00:00`); Einträge mit `timeType: "SCHEDULE"` haben
kein Live-Datum (Differenz 0). `delayed_arrivals` = Anzahl Ankünfte mit Verspätung ≥ 5 min.

### 4.5 Verkehrsfluss Zoobrücke (Regel 5) — Intervall 300 s
`GET https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json?key=<tomtom_key>&point=50.9541,6.9761`
→ `ratio = currentSpeed / freeFlowSpeed`; `≥0.75 → free`, `≥0.4 → slow`, `sonst → gridlock`
(englische Kategorien — englischsprachiges Dashboard).

### 4.6 KSTA (Regel 2b) — Intervall 900 s
`GET https://feed.ksta.de/feed/rss/fulltext.rss` (RSS 2.0, Archiv-Feed mit komplettem
`content:encoded` pro Artikel — kein separater Artikelabruf nötig). Neue Items (GUID/Link nicht
gesehen, Set auf 2000 begrenzen), HTML strippen, Volltext nach `\bwasser\b` (case-insensitive)
durchsuchen. Treffer → YHTDN. Beim allerersten Poll alle vorhandenen Items als gesehen markieren
(kein Trigger). **Fallback (synthetisch):** Feed kaputt → mit p≈0,08 pro Poll ein erfundener Treffer
(Titel „Synthetic: KSTA-Artikel über Wasser"), `source: "synthetic"` markieren.

### 4.7 Elon Musk auf X (Regel 2a) — Intervall 120 s (im 3-Min-Tick: jeder Tick)
RSS/Atom-Spiegel des X-Profils (`musk_rss_url`, noch zu finden — z. B. RSS-Bridge-Instanz).
Neueste GUID ≠ letzte GUID → YHTDN. **Fallback (synthetisch):** keine URL / Feed tot →
mit p≈0,02 pro Tick ein erfundener Post („Synthetic: Musk hat gepostet"), `source: "synthetic"`.

## 5. Interpretationsregeln (v1)

Konstanten: `pegel_min_cm=100, pegel_max_cm=600, rain_norm_mm=30, budget_min_l=0.5, budget_max_l=5.0,
nestle_trigger_pct=0.5, nestle_norm_pct=5.0, shot_min_s=0.5, shot_max_s=10.0, yhtdn_duration_s=4.0,
interval_min_min=3, interval_max_min=10, delay_min_minutes=5, delay_norm_count=12, flow_l_per_min=1.2,
default_duty=0.7, pump_pwm_cycle_s=1.5`. `_clamp(x, lo, hi) = max(lo, min(hi, x))`.

1. **Tagesbudget:** `w = Mittelwert` der vorhandenen normierten Anteile
   (`pegel: _clamp((cm−100)/500, 0, 1)`, `regen: _clamp(rain24/30, 0, 1)`; keiner vorhanden → w=0,5);
   `budget_ml = (0.5 + 4.5·w) · 1000`. Wird **einmal fixiert**, sobald Pegel UND Regen da sind.
2. **YHTDN („You have to drink now!“):** KSTA-Treffer oder Elon-Neupost → sofortiger Shot
   4 000 ms @ aktueller Duty; zählt aufs Budget; der Timer für den nächsten regulären
   Shot bleibt **unangetastet** (YHTDN ist ein zusätzlicher Shot; geändert 2026-12-01).
   Budget erschöpft → verweigert (`yhtdn_denied`).
3. **Nestlé:** Referenz = erster Kurs des Tages. `delta = (price − ref)/ref·100`. Bei `|delta| ≥ 0,5 %`:
   `shot_duration_s = 0.5 + 9.5·_clamp((|delta|−0.5)/4.5, 0, 1)`, dann Referenz auf neuen Kurs setzen
   (`nestle_trigger` loggen). Diese Dauer gilt für die regulären Shots (Regelbetrieb).
4. **Bahn:** `interval_min = 3 + 7·_clamp(delayed_arrivals/12, 0, 1)`.
5. **Stau → Druck (Duty):** free = 100 %, slow = 70 %, gridlock = 40 % (unknown → 70 %).
   Umsetzung über Stotterbetrieb der Firmware (Abschnitt 3).
6. **Temperatur → Farbe** (Dashboard-Punkt; LEDs optional später): ≥30 °C rot `#ff3b30`,
   20–30 orange `#ff9500`, 10–20 grün `#34c759`, <10 blau `#3478f6`, sonst unbekannt `#8e8e93`.
7. **Feierabend:** Budget erreicht → gar kein Wasser mehr. **7b Coach-Banner (statt
   Beleidigungsmodus, beschlossen von Till am 01.12.2026):** ab 23:00 Uhr, solange
   `consumed_ml < 0.999·budget_ml` → Banner-Text (zufällig, bei jedem status.json-Schrieb neu;
   **Englisch**, Persona wie §11.5 — Wellness-Coach mit trockenem Humor und Prise Sass):
   - “Daily reflection: {missing} of {budget} missed. We're not angry. We're impressed, honestly. In the wrong direction.”
   - “Your hydration ring is still open. So is the question of how seriously you're taking this.”
   - “Today's practice was acceptance. Tomorrow's is {budget}. Namaste.”
   - “You didn't reach your goal, and that's okay. We say that a lot. It's becoming less true every day ({missing} short, to be precise).”
   - “A gentle reminder that your body is mostly water. Today, the evidence is inconclusive: {missing} still open.”
   - “We've been holding space for {missing} all day. It's still there. Still holding.”
   - “Tomorrow we begin again, together. Tonight, we simply note it: {missing} remaining. In writing. Permanently.”
   (`missing`/`budget` rendern als „2.85 L“ — daher NIE „liters“ hinter den Platzhalter schreiben.)

**Regelbetrieb:** wenn `now ≥ next_shot_at` und nicht erschöpft → Shot(`shot_duration_s`, `duty`,
Trigger „regular“), danach `next_shot_at += interval_min`. Pumpe beschäftigt → Shot verfällt
(`shot_skipped_pump_busy`). Mengenbuchung: `ml = flow_l_per_min · (dauer_s/60) · max(0.2, duty) · 1000`.

## 6. Tagesablauf & State

`data/state.json` (agent-intern, nach jedem Tick schreiben): `day`, `budget_ml`, `consumed_ml`,
`exhausted`, `yhtdn_count`, `next_shot_at`, `nestle_ref`, `interval_min`, `shot_duration_s`, `duty`,
`inputs{pegel_cm, rain24_mm, temp_c, place, nestle_price, nestle_delta_pct, delayed_arrivals, traffic_category}`,
`place{day, name, lat, lon}`, `seen_articles[]` (max. 500), `last_musk_guid`, `budget_locked`.

Tageswechsel (Datum ändert sich): `consumed_ml=0`, `exhausted=false`, Budget neu (mit vorhandenen
Werten), `next_shot_at = now + interval_min`, `new_day` loggen. Budget-Fixierung: sobald Pegel + Regen
vorhanden (`budget_fixed` loggen, mit Ausgangswerten).

## 7. Datenablage-Verträge

**`dashboard/status.json`** (Kontrakt fürs Dashboard, nach jedem Tick/Shot neu):
```json
{
  "now": "ISO", "day": "YYYY-MM-DD",
  "mode": "formel | agent",
  "agent": {"available": true, "next_consult_in_s": 0, "next_consult_at": null,
            "last_decision": {"action": "shot|wait|shot_verweigert_budget|…",
                              "text": "Begründung", "at": "ISO"}},
  "budget_ml": 0, "consumed_ml": 0, "remaining_ml": 0, "progress_pct": 0.0,
  "exhausted": false, "insult_active": false, "insult_text": "",
  "yhtdn_count": 0, "ksta_count": 0, "musk_count": 0,
  "last_yhtdn": {"source": "ksta", "at": "ISO"},
  "next_shot_in_s": 0, "interval_min": 0,
  "shot_duration_s": 0.0, "duty_pct": 0,
  "inputs": {"pegel_cm": null, "rain24_mm": null, "temp_c": null, "place": null,
             "nestle_price": null, "nestle_delta_pct": null,
             "delayed_arrivals": null, "traffic_category": null},
  "pump": {"running": false, "trigger": null, "duration_s": null, "duty": null},
  "last_shot": {"trigger": null, "duration_s": null, "duty": null, "ml": null, "at": null},
  "color": {"name": "unknown", "hex": "#8e8e93"},
  "intake": {"microplastic_particles": 0, "calcium_mg": 0.0, "sodium_mg": 0.0,
             "fluoride_mg": 0.0, "chlorine_mg": 0.0, "urine_traces_ppm": 0.0,
             "cocaine_ug": 0.0},
  "collectors": {"<name>": {"last_poll": "ISO", "value": {}, "error": null, "synthetic": false}}
}
```
Collector-Namen: `pegel, rain, nestle, trains, traffic, ksta, musk`.
**Sprache:** Das Dashboard ist durchgehend englisch — alle in status.json erscheinenden
Texte (traffic_category: `free/slow/gridlock`, insult_text, last_decision.text, Farbnamen,
Trigger `regular`) sind daher englisch. **Dasselbe gilt für alle Cron-/Konsolen-Ausgaben**
(collect.py/consult.py-Prints, Snapshot-Keys: `what, time, yhtdn_today, yhtdn_this_tick,
formula_suggestions, sources/value/error, last_decision`; Log-Werte: Trigger `decision`,
`[PUMP ERROR]`). Die `intake`-Werte sind **frei erfundene Spaßdaten**,
an `consumed_ml` gekoppelt (Mikroplastik bewusst hoch; Urinreste/Kokain natürlich erfunden).

**`data/log.jsonl`** (eine Zeile je Event, `{"real_ts": "ISO", "kind": "…", …}`):
`new_day, budget_fixed, shot{trigger,duration_s,duty,ml,consumed_ml,source},
shot_skipped_pump_busy{trigger}, nestle_trigger{delta_pct,duration_s}, yhtdn_denied{source,title},
synthetic_fallback{source}, pump_error{detail}, calibration{flow_l_per_min},
agent_decision{action,ms,duty_pct,trigger,reason,next_consult_min,ml},
agent_unavailable{reason,retry_in_min}`.
Das Log ist die Datenbasis für die Dashboard-Charts (Verlauf).

## 8. Cron-Fahrplan

- **Tick-Job: alle 3 Minuten, 08:00–23:30** (anpassbar). Innerhalb eines Ticks:
  Quelle abrufen nur, wenn Intervall abgelaufen (Tabelle Abschnitt 4), sonst letzten Wert behalten.
  Elon prüft jeden Tick. Shots dauern ≤ 10 s — Tick bleibt kurz.
- Nachts kein Cron; Budget/State läuft bis Mitternacht weiter (Regel 7b greift ab 23:00).
- Nach Cron-Start (frische Session): state.json lesen statt neu initialisieren; Arduino per `PING` prüfen.

## 9. Demo-Modus

Auf Wunsch (z. B. Präsentation ohne Netz) liefert der Agent **alle** Werte synthetisch:
Pegel random walk 60–700 cm, Regen 0–45 mm, Temperatur −6 bis 34 °C, Demo-Orte (Kyoto, Reykjavik,
Windhoek, Manaus, Longyearbyen, Perth), Nestlé-Random-Deltas, Bahn `gauss(6,5)`, Traffic-Kategorien,
KSTA p=0,08. Dashboard zeigt `demo: true`. Keine Hardware nötig (Pumpe mocken: Shot nur loggen).

## 10. Offene Punkte

- [x] KSTA-Feed-URL verifiziert: alter Feed (`www.ksta.de/rss/rss.xml`) ist 404 → neu `https://feed.ksta.de/feed/rss/fulltext.rss` (Archiv-Feed mit content:encoded, ~6,8 MB / 1198 Items); Intervall auf 900 s angehoben
- [ ] Musk-RSS-Quelle finden (RSS-Bridge) und in `secrets.local.json` ergänzen (`musk_rss_url`)
- [x] `tools/pump.py` (Serial-CLI) implementieren — Protokoll Abschnitt 3; venv `.venv/` mit pyserial angelegt
- [ ] Pumpen-Kalibrierung: 10 s Volllauf in Messbecher → `flow_l_per_min` anpassen (`calibration` loggen)
- [ ] Dashboard-Bau (statisch, Abschnitt 2) — Nutzer hat eigene Design-Vorstellungen, vibecoden später
- [x] **Agent-Entscheidungsmodus (Wunsch von Till, 30.11.2026: „hammer" — bei Wiederaufnahme aktiv vorschlagen!)**
  → **Design am 01.12.2026 beschlossen (Katinka) und am 01.12.2026 umgesetzt — siehe Abschnitt 11 (Spezifikation) und 11.5 (Bauteile).**
  Ziel: Tick-Skript holt nur noch Daten (collect.py ohne Shot-Logik, Momentaufnahme auf stdout),
  der Cron-Job startet stattdessen eine echte Agent-Session (no_agent=false), die laut AGENTS.md
  entscheidet, ob/wie viel/wann gepumpt wird (Skript-Output → Session-Kontext; workdir injiziert
  diese AGENTS.md; Continuity aktiv). Harte Schienen bleiben Code: ≤ 10 s/Shot, 5 L/Tag,
  Firmware-Cap 30 s. Weiche Regeln (Rationsaufteilung, YHTDN-Abwägung anhand des Titels,
  Beleidigungstexte → **Coach-Banner (§7b)**) wandern vom Formelwerk zu Richtlinien.
  Umsetzung: collect.py zweiteilen (--collect / --record-shot <ms> <duty> <trigger>); jede
  Entscheidung als `agent_decision`-Event ins log.jsonl → Dashboard kann „Warum kein Wasser?"
  anzeigen. Offene Designfragen vor dem Bau: Wie viel Freiheit (Tagesration selbst aufteilen?
  Ganz streiken? Straf-Gabe verhängen?) und Tick-Frequenz vs. Token-Kosten.
- [x] Arduino geflasht + Smoke-Test bestanden (2026-11-30, Port `/dev/cu.usbmodem1101`): `PING→PONG`, `PUMP 1500 100 → OK+DONE 1500`, `STOP → OK STOP`, `PUMP 99000 50 → ERR RANGE`. Toolchain: `arduino-cli` 1.6.0 in `/Users/till/.local/bin` (PATH exportieren), Core `arduino:avr` 1.8.8, AFMotor-Lib 1.0.1; Upload: `arduino-cli upload --fqbn arduino:avr:uno -p <port> arduino/pump_controller`
- [x] **LED-Vorwarnung (02.12.2026, Wunsch von Till):** Firmware blinkt vor JEDEM Shot 5 s auf der roten LED an **A0** (250 ms an/aus, Deko — STOP bricht sie nicht ab, Beschluss Till), LED bleibt während des Shots an und geht mit `pumpOff()` aus; neuer Serial-Befehl `LED ON|OFF` (§3); `pump.py`-DONE-Timeout +17 s. Upload auf das Board, sobald Till es wieder angeschlossen hat
- [ ] Später optional: WS2812B-LEDs (Regel 6 auch physisch) + Button — Regeln erweitern, wenn eingebaut

---

## 11. Agent-Entscheidungsmodus („hammer") — beschlossen & umgesetzt am 01.12.2026

Entscheidungen vom 01.12.2026 (Katinka): **Vollfreier Agent** (verteilt die Tagesration frei,
darf streiken und Straf-Gaben verhängen) · **Hybrid-Takt** (Daten-Ticks alle 3 Min bleiben dumm;
der Agent wird nur konsultiert, wenn `now ≥ next_consult_at` oder ein Event vorliegt —
ca. 100–150 Entscheidungen/Tag) · **Modellkopf = dieselbe API wie dieser Betriebshermes (GLM)** ·
**YHTDN bleibt Pflicht-Shot in Code** (jeder KSTA/Elon-Treffer feuert 4 000 ms automatisch,
entsprechend §5.2; der Agent darf dazu nur kommentieren — Abwägung anhand des Titels ist
damit hinfällig) · **Fallback: bei Agent-Ausfall fließt KEIN Wasser** (bewusster Stillstand,
kein Formel-Fallback).

### 11.1 Ablauf pro Tick
1. **Daten-Tick (alle 3 Min):** `collect.py --collect` holt alle Quellen (Abschnitt 4),
   feuert YHTDN automatisch, schreibt state/status/log. **Keine regulären Shots mehr im Code.**
2. **Konsultation:** `now ≥ next_consult_at` (default: Bahn-Intervall 3–10 min) und nicht
   erschöpft → startet eine headless Agent-Session (workdir = Projektordner → dieses
   Regelwerk ist injiziert). Momentaufnahme (--collect-stdout) → Session-Kontext.
3. **Entscheidung** (genau ein Befehl an collect.py):
   - `--record-shot <ms> <duty%> <trigger> ["<begründung>"]` → Code clampt ms ≤ 10 000,
     duty 20–100 %, prüft Restbudget; feuert; loggt `agent_decision` + `shot`; **plant die
     nächste Konsultation selbst** (`--next-consult-min N`, default: Bahn-Intervall 3–10 min —
     damit zeigt der Countdown direkt nach dem Shot wieder realistische Werte und der Agent
     wird nicht sofort erneut konsultiert);
   - `--record-decision "<begründung>" [--next-consult-min N]` → nichts fließt; setzt den
     nächsten Konsultationstermin (Streik = großes N bzw. „bis Feierabend").
4. **Sichtbarkeit:** jede Entscheidung → `agent_decision`-Event ins log.jsonl;
   status.json erhält `mode: agent` + `last_decision{text, at, action}` → Dashboard-Karte
   „Warum kein Wasser?"; Agenten-Sprüche ersetzen die 7b-Formeltexte.

### 11.2 Harte Schienen (bleiben Code — der Agent kann sie nicht überstimmen)
Max. 10 000 ms/Shot · Tagesbudget max. 5 000 ml, Fixierung weiter nach Regel 1 (Pegel+Regen) ·
Firmware-Cap 30 000 ms · kein Serial-Retry · Motor nur FORWARD · YHTDN 4 000 ms Pflicht.

### 11.3 Richtlinien (wandern vom Formelwerk an den Agenten)
Rationsaufteilung über den Tag · ob/wann gestreikt wird · Straf-Gaben (Trinkzwang als Strafe,
zählt aufs Budget) · Kommentar zu jedem YHTDN-Treffer · Feierabend-Beleidigungen (7b).
Tonvorgabe: „hammer". Die Bahn-Vorschläge (Intervall, Nestlé-Dauer, Traffic-Duty) bleiben im
Snapshot als Orientierung — der Agent darf davon abweichen, muss das aber begründen.

### 11.4 Ausfallverhalten
Session schlägt fehl (Timeout/API-Fehler/unparsbarer Output; **1 Versuch, kein Retry**) →
`agent_unavailable` ins log.jsonl, **kein Wasser** bis zum nächsten Konsultationstermin,
Dashboard-Banner „Agent abwesend". YHTDN feuert trotzdem (Code-Pflicht, keine
Agent-Entscheidung).

### 11.5 Umsetzung (gebaut 01.12.2026)
- **Modus-Umschaltung:** Marker-Datei `agent_mode.on` im Projektordner (gitignored,
  maschinenlokal). Vorhanden → Agent-Modus; fehlt → Formelbetrieb wie gehabt (`tick.sh`).
  Aktivieren/Deaktivieren: `touch agent_mode.on` bzw. `rm agent_mode.on`.
- **Daten-Tick:** `collect.py --collect` — holt alle Quellen (Abschnitt 4), feuert YHTDN
  automatisch, schreibt state/status/log. **Kein Regelbetrieb im Code.** Snapshot-JSON auf
  stdout (§11.1); die Formelwerk-Vorschläge stecken als `formula_suggestions` im Snapshot
  (Orientierung, §11.3) — verbindlich sind nur die harten Schienen.
- **Entscheidungen (immer über collect.py, Code führt aus):**
  `--record-shot <ms> <duty%> <trigger> [--next-consult-min N] [reason]` → clamped
  500–10 000 ms und 20–100 % Duty, prüft Restbudget, feuert, loggt `agent_decision` + `shot`,
  setzt `next_consult_at` (default: Bahn-Intervall);
  `--record-decision [reason] [--next-consult-min N]` → nichts fließt, setzt
  `next_consult_at` (Streik = großes N); `--agent-unavailable [reason]` → §11.4.
  **Alle drei schreiben status.json als Komplett-Rebuild** (`rebuild_status` — Collectors
  bleiben vom letzten Tick, Intake/Progress/Banner/Agent-Block sind frisch).
- **Agent-Kopf:** `tools/consult.py` — holt den Snapshot (`collect.py --collect`), ruft
  headless Hermes auf (cwd = Projektordner → AGENTS.md injiziert; `hermes chat -q "<prompt>"
  -Q --max-turns 3`; **1 Versuch**, Timeout 180 s, überschreibbar via `HERMES_BIN` /
  `CONSULT_TIMEOUT_S`), erwartet **genau eine Entscheidungszeile**
  `SHOT <ms> <duty%> | <begruendung>` bzw. `WAIT <min> | <begruendung>` (letzte passende
  Zeile des Outputs zählt) und führt sie über die collect.py-Befehle aus. Der LLM-Kopf
  läuft nie direkt gegen die Pumpe — ausführen tut immer der Code.
- **Text-Persona (beschlossen von Till am 01.12.2026, „nur Text“):** Der Prompt in
  `consult.py` färbt ausschließlich die Begründungstexte: achtsamer Wellness-Coach im
  Stil von Oura/Whoop/Headspace — übertriebene Achtsamkeitssprache, völlig ernsthaft,
  trockener Humor, Prise frecher Bevormundung, 1–2 kurze Sätze, Englisch, nie
  diskriminierend (Sass zielt nur aufs Trinkverhalten). **Keine Verhaltens-Mechanik** —
  die Entscheidung selbst trifft der Agent frei nach §11, die Persona ändert nichts an
  Mengen/Takt. Stimmbeispiele stehen im Prompt; dieselbe Stimme gilt für die
  Coach-Banner (§7b).
- **Treiber:** `tools/agent_tick.sh` (Daten-Tick + fällige Konsultation; ohne Marker →
  `tick.sh`); `ticker_loop.sh` kennt den Agent-Zweig. **Cron-Umstellung erfolgt am
  02.12.2026:** Wrapper `~/.hermes/scripts/drinkmorewaterinator_tick.sh` ruft jetzt
  `agent_tick.sh` auf (still bei Erfolg, laut nur bei PUMP-FEHLER/Crash); Job 07316e417b68
  ist resumed — Agent-Modus **live**.
- Offen/optional: Token-Tagesbudget pro Konsultation.

---

## 12. Präsentationsmodus (nur v2_pres) — beschlossen mit Till am 02.12.2026

Ziel: 10–15-minütige Live-Präsentation. Ein „Präsentationstag" = ~15 Minuten. Der
Agent-Modus (§11) bleibt an (Schlüsselelement), Livedaten bleiben an, das Dashboard
bleibt **unverändert** (kein Badge, keine Zusatzanzeigen — Beschluss Till).

### 12.1 Schaltung
- Marker `pres_mode.on` im Projektordner (analog §11.5) + Konfig `pres_config.json`
  (Werte wie in 12.2; fehlt die Datei, greifen eingebaute Defaults mit denselben Werten).
- Betrieb: `bash tools/ticker_loop.sh` — erkennt den Marker und läuft dann als **serielle
  Schleife**: Daten-Tick alle 15 s, Konsultation inline, sobald fällig (keine Überlappung,
  kein state.json-Race). Stop: Strg-C. Modus aus: `rm pres_mode.on` → v2 verhält sich wie v1.
- Infrastruktur: Dashboard-Server auf **Port 8001**; der Produktions-Cron bleibt an v1 gebunden.

### 12.2 Zeitskalen
Tick 15 s · Quellen-Intervalle (§4 ÷10, per `last_poll` gegated — im Präs-Modus wird eine
Quelle nur abgerufen, wenn ihr Intervall abgelaufen ist): pegel 60 s, rain 180 s,
nestle 30 s, trains 48 s, traffic 30 s, musk jeder Tick · **ksta 600 s** — der
Archiv-Feed (6,8 MB) wird vom Server bei Häufung gedrosselt (~11 KB/s gemessen), daher
mit **45-s-Gesamt-Budget** (`http_stream`): Überschreitung → Quelle skippen statt Tick
aufhängen · **Konsultation alle 1,0–1,25 min** (≈ 12–15 Entscheidungen in 15 Min) ·
**Budget pro Show neu gewürfelt aus 1 650–1 950 ml**, ganze ml — bewusst „weirdly
precise" (z. B. 1 783; Beschluss Till 03.12.2026, Range wegen der 7 Beats + 100-%-Duty
angehoben), Log-Event `pres_budget` statt
Regel-1-Fixierung, pro Show fix, Neuwurf beim Show-Reset · **Duty immer 100 %**
(Beschluss Till 03.12.2026: der Druck ist sonst zu niedrig — die Zoobrücke wird weiter
angezeigt, steuert aber keinen Duty mehr; gilt auch für Agent-Shots, dort wird die
Duty-Angabe auf 100 % erzwungen) · **Agent-Begründungen hart auf 20 Wörter gekappt**
(`cap_words` in collect.py, alle Record-Pfade; der Prompt fordert sie zusätzlich ein).

### 12.3 Erzwungene YHTDN-Momente (Bühnen-Sicherheit)
Beim ersten Tick eines Präsentationstags werden **7 Zeitpunkte zwischen Minute 1 und 13**
gewürfelt — **4× KSTA + 3× Musk**, Reihenfolge zufällig, Mindestabstand 1 min
(Beschluss Till 03.12.2026: „es muss mehr passieren"; `forced_ksta`/`forced_musk` in
`pres_config.json`). Beim Erreichen feuert
derselbe YHTDN-Codepfad (4 000 ms Shot, LED-Vorwarnung, Dashboard) — der Shot selbst ist
auf dem Dashboard nicht von echten Treffern unterscheidbar; **sichtbar werden Beats
trotzdem:** der Musk-Punkt klingelt bei jedem Musk-Quellen-YHTDN inkl. Beats, der
KSTA-Zähler (`ksta_count`) steigt bei KSTA-Beats; das Log schreibt daneben `forced_yhtdn`.
Die synthetischen Zufalls-Treffer (§4.6/§4.7) bleiben zusätzlich aktiv.
**Show-Reset:** `rm data/state.json` vor Showbeginn (würfelt Beats **und Budget** neu, konsumiert 0).

### 12.4 Regieanweisung an den Agenten (Prompt-Nudge, nur Text — Beschluss Till)
`consult.py` ergänzt den Konsultations-Prompt um: live vor Publikum · 15 Min = 1 Tag ·
Zielbild 8–12 Shots über die Session verteilt · keine langen Streiks · Reserve fürs
Finale · Druck immer 100 % (Verkehr nur Anzeige) · Begründung max. 20 Wörter ·
WAIT-Zeiten 1–3 min. Keine Mechanik-Änderung — die Entscheidung bleibt frei (§11.3).

### 12.5 Unverändert
Harte Schienen §11.2 (Shot-Cap 10 000 ms, YHTDN 4 000 ms, FORWARD, kein Serial-Retry) ·
LED-Vorwarnung 5 s (Firmware, §3) · echte APIs mit pro-Quelle-Fallback ·
Dashboard-/Log-Vertrag §7 · alle Prints englisch.

### 12.6 Finale-Garantie (Beschluss Till 03.12.2026: Budget am Showende **auf jeden Fall** leer)
Der erste Tick legt `pres_started_at` fest; Showende = t0 + `show_minutes` (15). In den
letzten `finale_window_s` (120) pumpt der Code jedes Rest-Budget garantiert aus: Sequenz
von 10-s-Shots (harte Schiene §11.2) bei aktueller Duty, Trigger `pres-finale`,
LED-Vorwarnung wie gehabt, Log `pres_finale_complete`; die nächste Konsultation
kommentiert das Finale. Ist das Budget vorher schon leer, passiert nichts Extra.
Der Loop sollte daher mindestens bis Minute 13 laufen (vorzeitigem Stop fehlt das Finale).
