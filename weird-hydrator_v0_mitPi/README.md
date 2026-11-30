# Weird Hydrator 💧

Wasserspender, der aus absurd zusammenhangslosen Live-Daten bestimmt, wann/wie viel
du trinken musst. Läuft komplett am Mac (Mock-Hardware) und später auf einem
Raspberry Pi mit 12V-Pumpe (MOSFET/PWM) + WS2812B-LEDs + Display.

## Regeln (das "Regelwerk")

| # | Trigger | Wirkung |
|---|---|---|
| 1 | Rheinpegel Köln + 24h-Regen an täglichem Zufallsort | Tagesbudget 0,5–5 L (Hochwasser+viel Regen = mehr Wasser) |
| 2 | Elon postet auf X / „Wasser" im ksta.de-Volltext | „You have to drink now!"-Shot (4 s), zählt aufs Budget |
| 3 | Nestlé-Kursänderung ≥ 0,5 % vs. letzte Auslösung | Shot-Dauer 0,5–10 s (bis 5 % Delta → 10 s) |
| 4 | Verspätete Züge Köln Hbf (DB „OpenBoards“, offiziell) | Intervall 3–10 min; mehr Verspätung = längeres Warten |
| 5 | Verkehrsfluss Zoobrücke (TomTom) | PWM-Duty: frei 100 %, stockend 70 %, stau 40 % |
| 6 | Temperatur am Zufallsort | LED-Farbe: ≥30 rot, 20–30 orange, 10–20 grün, ≤10 blau |
| 7 | Tagesbudget erreicht | Gar kein Wasser mehr (auch keine YHTDN-Shots) |
| 7b | 23:00 Uhr, Budget nicht erreicht | Beleidigungsmodus auf dem Dashboard |

## Am Mac testen

```bash
cd "/Users/till/Documents/KISD/KISD Master/computerroom/weird-hydrator"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Demo: synthetische Daten + beschleunigte Uhr (1 Tag = 24 reale Minuten)
.venv/bin/python main.py --demo --time-factor 60
# -> http://localhost:8000

# Live-Daten (echte APIs), weiterhin Mock-Pumpe, echte Zeit:
.venv/bin/python main.py

# Mapping-Tests:
.venv/bin/python test_engine.py
```

Wichtig: Demo-Modus + Faktor 60 → Shots kommen im Sekundentakt, Nestlé triggert
oft, der Beleidigungsmodus startet nach ~23 realen Minuten. Log: `data/log.jsonl`.

Port ist absichtlich 8000 (macOS belegt 5000 für AirPlay).

## Hardware am Laptop (Prototyp)

Die 12V-Pumpe ist binär (nur AN/AUS). Der "Druck" aus Regel 5 wird über
**Stotterbetrieb** simuliert: innerhalb der Shot-Dauer läuft die Pumpe
anteilig (Zyklus `pump_pwm_cycle_s`, Standard 1,5 s – z. B. Duty 40 %:
0,6 s AN, 0,9 s AUS, …). Die Mengenrechnung (Duty-Faktor) bleibt gültig.

**Einkaufsliste:**

- 1-Kanal-USB-Relaiskarte (CH340, 16A/250V, ~10 €) – steuert die Pumpe
- 12V-Steckernetzteil (Strom laut Pumpe, typ. 1–3 A)
- Flyback-Diode 1N4007 (über die Pumpe, Ring/Kathode an Pump+)
- Schläuche passend zur Pumpe, ggf. Lüsterklemmen

**Verkabelung:**

```text
12V+ ── COM (Relais)          Relaiskarte per USB an den Laptop
NO (Relais) ── Pump+          (nur Logik, von der 12V-Seite getrennt)
Pump− ── 12V−
Diode parallel zur Pumpe: Kathode (Ring) an Pump+
```

**Start:** `.venv/bin/python main.py --hardware hardware` (MockPump/LEDs
bleiben simuliert, nur die Pumpe ist echt). Autodetect findet
`/dev/cu.usbserial*` etc. selbst; abweichende Relais-Protokolle via
`pump_serial_mode` ("hex"/"text") und `pump_serial_cmd_on/off`.

**Nicht trocken laufen lassen** – 12V-Pumpen vertragen das meist nicht.

## Auf dem Pi (später)

1. Gleicher Code, `main.py` ohne `--demo` → Hardware-Erkennung wählt RealPump (gpiozero, GPIO 18 als an/aus, MOSFET IRLZ44N oder Relais + Flyback-Diode; Stotterbetrieb wie am Laptop).
2. Dashboard im Kiosk-Modus (Chromium `--kiosk http://localhost:8000`).
3. LEDs: `hardware/leds.py::RealLEDs` implementieren (WS2812B, GPIO 21, rpi-ws281x).
4. Elon-Quelle: `musk_rss_url` in `config.json` setzen (RSS-Bridge-Instanz mit Twitter-Bridge). Ohne URL bleibt der Trigger offline – nicht schlimm.

## Noch offen (Hardware-/Setup-Abhängig)

- [x] **Rheinpegel** läuft über infranode.dev (Fallback WSV eingebaut, live getestet)
- [x] Verspätete Züge laufen über DB „OpenBoards“ (POST-Endpoint, Client-ID + API-Key). Alte Quellen (IRIS, Timetables, transport.rest) sind tot – der `ris-boards/public`-Pfad aus der Doku gehört zu keiner abonnierten API (401); der echte Weg ist POST `/db-api-marketplace/apis/open-boards/v1/arrivals` mit JSON-Body.
- [ ] **Pumpen-Kalibrierung** (Regel 8): Tasse unter die Pumpe, 10 s bei 100 % pumpe,
  ml eintragen → `flow_l_per_min` in `config.json` anpassen. Alternativ YF-S201
  Durchflusssensor einbauen.
- [x] **TomTom-Key** live getestet; Punkt auf echter Brücke korrigiert (`zoobruecke_point: 50.9541,6.9761`).
- [ ] **ksta-RSS-URL** prüfen (falls 0 neue Artikel: aktuelle Feed-URL suchen).
- [ ] Elon-RSS-Quelle (RSS-Bridge) suchen und eintragen.

## Architektur

```
collectors/  -> 7 Sammler (je eigener Abrufintervall, demo/live)
rules/engine -> Mappings (reine Funktionen) + Budget-/Shot-Zustandsmaschine
hardware/    -> Mock vs. Real (Pumpe, LEDs), Auswahl per Pi-Erkennung
dashboard/   -> Flask, pollt /api/status alle 2 s
core/clock   -> virtuelle Zeit (Test-Beschleunigung)
```

Erweiterungen, die sich anbieten: SQLite-Statistik, Durchflusssensor,
Push-Button für „Ich bin schon nass", Sound bei YHTDN.
