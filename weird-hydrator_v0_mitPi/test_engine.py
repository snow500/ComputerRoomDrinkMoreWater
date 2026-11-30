"""Smoke-Tests fuer die reinen Mappings: python3 test_engine.py"""
import json

from rules.engine import budget_l, shot_duration_s, interval_min, duty_for, led_color, est_ml

cfg = json.load(open("config.json"))

# Regel 1: Budget 0.5..5 L, mehr Pegel/Regen -> mehr Wasser
assert budget_l(600, 30, cfg) == 5.0, budget_l(600, 30, cfg)
assert budget_l(100, 0, cfg) == 0.5, budget_l(100, 0, cfg)
assert budget_l(600, 0, cfg) > budget_l(100, 0, cfg)
assert budget_l(100, 30, cfg) > budget_l(100, 0, cfg)
assert 0.5 <= budget_l(None, None, cfg) <= 5.0
assert budget_l(350, 15, cfg) == round(0.5 + 4.5 * 0.5, 3)

# Regel 3: Shot-Dauer 0.5..10 s
assert shot_duration_s(0.3, cfg) == 0.5          # unter 0.5% -> Minimum
assert shot_duration_s(0.5, cfg) == 0.5          # genau Trigger -> Minimum
assert shot_duration_s(5.0, cfg) == 10.0         # Kappe
assert shot_duration_s(9.0, cfg) == 10.0
assert shot_duration_s(2.75, cfg) == 5.25        # Mitte
assert shot_duration_s(-3.0, cfg) == shot_duration_s(3.0, cfg)  # Richtung egal

# Regel 4: mehr Verspaetungen -> laengeres Intervall, 3..10 min
assert interval_min(0, cfg) == 3.0
assert interval_min(12, cfg) == 10.0
assert interval_min(100, cfg) == 10.0
assert interval_min(None, cfg) == 6.5
assert interval_min(6, cfg) > interval_min(3, cfg)

# Regel 5: Stau -> sanfter, frei -> voll
assert duty_for("stau", cfg) < duty_for("stockend", cfg) < duty_for("frei", cfg)
assert duty_for("unbekannt", cfg) == cfg["default_duty"]

# Regel 6: LED-Farben inkl. Grenzfaelle
assert led_color(31) == "rot"
assert led_color(30) == "rot"
assert led_color(29.9) == "orange"
assert led_color(20) == "orange"
assert led_color(19.9) == "grün"
assert led_color(10) == "grün"
assert led_color(9.9) == "blau"
assert led_color(-12) == "blau"
assert led_color(None) == "unbekannt"

# Mengenschaetzung plausibel
assert est_ml(10, 1.0, cfg) == 200
assert est_ml(4, 0.4, cfg) < est_ml(4, 1.0, cfg)

print("Alle Mapping-Tests bestanden. ✅")
