# ComputerRoomDrinkMoreWater

Der **DrinkMoreWaterinator** 💧: Ein Wasserspender fürs Computerzimmer, dessen
Trinkmengen aus absurdt zusammenhangslosen Live-Daten berechnet werden —
Rheinpegel Köln, Regen an einem täglich neu gewürfelten Zufallsort, Nestlé-Kurs,
verspätete Züge am Hbf, Stau auf der Zoobrücke, „Wasser“-Artikel im KSTA und
Elon-Musk-Posts.

- **Aktuelle Generation:** `DrinkmoreWaterinator_v1/` — ein Agent ist das Gehirn
  (Regelwerk: [`DrinkmoreWaterinator_v1/AGENTS.md`](DrinkmoreWaterinator_v1/AGENTS.md)),
  ein Arduino Uno R3 + L293D-Motor-Shield schaltet die 12-V-Pumpe, ein lokales
  Dashboard zeigt alle Daten.
- **Referenz-Draft der v0:** `weird-hydrator_v0_mitPi/` (Python-Daemon, Keys redigiert).

## Setup für Mitwirkende (eigener Mac)

```bash
git clone https://github.com/snow500/ComputerRoomDrinkMoreWater.git
cd ComputerRoomDrinkMoreWater/DrinkmoreWaterinator_v1

# 1. Python-Umgebung (nur stdlib + pyserial)
python3 -m venv .venv
.venv/bin/pip install pyserial

# 2. Secrets: von Till per AirDrop/Nachricht die secrets.local.json besorgen
#    (tomtom_key, db_api_key, db_client_ID) und in diesen Ordner legen.
#    NIE committen — die Datei ist gitignored. Alternativ eigene Keys holen:
#    TomTom → developer.tomtom.com · DB → developers.deutschebahn.com

# 3. Arduino per USB anstecken, Schlauch ins Wasser (nie trocken laufen lassen!)
.venv/bin/python tools/pump.py PING             # -> READY, PONG
.venv/bin/python tools/pump.py PUMP 2000 100    # begrenzter Testshot (~40 ml)

# 4. Dashboard
python3 -m http.server 8000 --directory dashboard   # -> http://localhost:8000

# 5. Daten-Tick (manuell …)
.venv/bin/python tools/collect.py
# … oder automatisch, per crontab -e (alle 3 Min, 8–23 Uhr):
# */3 8-23 * * * cd "<absoluter Pfad>/DrinkmoreWaterinator_v1" && .venv/bin/python tools/collect.py >> /tmp/hydrator_tick.log 2>&1
```

**Arduino flashen:** Sketch `arduino/pump_controller/pump_controller.ino` über die
Arduino IDE hochladen (Motorport **M2**, 12 V-Netzteil am Shield) — oder per CLI:

```bash
arduino-cli lib install "Adafruit Motor Shield library"
arduino-cli compile --fqbn arduino:avr:uno arduino/pump_controller
arduino-cli upload  --fqbn arduino:avr:uno -p /dev/cu.usbmodemXXXX arduino/pump_controller
```

**Ohne Hardware/Keys testen:** `.venv/bin/python tools/collect.py --demo`
(synthetische Daten, Pumpe mockt) — reicht komplett fürs Dashboard.

**Regeln:** Keys leben ausschließlich in `secrets.local.json` (gitignored, wird
nie gepusht). Das Betriebsregelwerk mit allen Datenquellen, Formeln und dem
Serial-Protokoll steht in [`AGENTS.md`](DrinkmoreWaterinator_v1/AGENTS.md).
