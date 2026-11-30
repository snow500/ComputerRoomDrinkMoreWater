"""Regel-Engine: mappt Daten auf Budget, Shot-Dauer, Intervall, Druck, LEDs.

Alle Mappings sind reine Funktionen (testbar), der Engine-Zustand verwaltet
Tagesbudget, Verbrauch, "You have to drink now" und den Beleidigungsmodus.
"""
import logging
import random
import threading
from datetime import timedelta

from core import journal

INSULTS = [
    "Du hast heute {missing} von {budget} Litern verpasst. Der Rhein wäre enttäuscht von dir.",
    "{missing} Liter bleiben ungetrunken. Musk hat heute mehr gepostet als du getrunken hast.",
    "Dein Wasserstand heute: peinlich. {missing} Liter TRINKWASSER habe ich für dich verschwendet.",
    "Die Bahn war heute verspätet, aber du bist der eigentliche Hauptbahnhof: {missing} Liter fehlen.",
    "Ich pumpe hier fleißig und du trinkst wie ein Kaktus. {missing} Liter Restschuld.",
    "Fazit des Tages: {missing} Liter zu wenig. Nestlé würde sagen: Umsatzverlust.",
    "Offiziell beleidigt. {missing} Liter ungeachtet. Der Regen am Zufallsort war für NICHTS.",
]

LED_COLORS = {
    "rot": "#ff3b30", "orange": "#ff9500", "grün": "#34c759",
    "blau": "#3478f6", "unbekannt": "#8e8e93",
}


# ---------------- reine Mappings ----------------

def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def budget_l(pegel_cm, rain_mm, cfg):
    """Regel 1: Pegel + 24h-Regen -> Tagesbudget 0.5..5 L. Fehlende Werte = neutral."""
    parts = []
    if pegel_cm is not None:
        t = _clamp((pegel_cm - cfg["pegel_min_cm"]) / (cfg["pegel_max_cm"] - cfg["pegel_min_cm"]), 0, 1)
        parts.append(t)
    if rain_mm is not None:
        parts.append(_clamp(rain_mm / cfg["rain_norm_mm"], 0, 1))
    w = sum(parts) / len(parts) if parts else 0.5
    return round(cfg["budget_min_l"] + (cfg["budget_max_l"] - cfg["budget_min_l"]) * w, 3)


def shot_duration_s(delta_pct, cfg):
    """Regel 3: |Kursdelta| ab 0.5% -> 0.5..10 s (linear, gekappt bei nestle_norm_pct)."""
    d = abs(delta_pct)
    lo_d, hi_d = cfg["nestle_trigger_pct"], cfg["nestle_norm_pct"]
    lo_s, hi_s = cfg["shot_min_s"], cfg["shot_max_s"]
    if d <= lo_d:
        return lo_s
    return round(lo_s + (hi_s - lo_s) * _clamp((d - lo_d) / (hi_d - lo_d), 0, 1), 2)


def interval_min(delayed_count, cfg):
    """Regel 4: mehr Verspätungen -> längere Wartezeit. 3..10 Minuten."""
    if delayed_count is None:
        return (cfg["interval_min_min"] + cfg["interval_max_min"]) / 2
    t = _clamp(delayed_count / cfg["delay_norm_count"], 0, 1)
    return round(cfg["interval_min_min"] + (cfg["interval_max_min"] - cfg["interval_min_min"]) * t, 2)


def duty_for(category, cfg):
    """Regel 5: stau -> sanfter Strahl (niedriger PWM-Duty), frei -> volle Pulle."""
    return {"stau": 0.4, "stockend": 0.7, "frei": 1.0}.get(category, cfg["default_duty"])


def led_color(temp_c):
    """Regel 6: Temperatur-Farben am Zufallsort."""
    if temp_c is None:
        return "unbekannt"
    if temp_c >= 30:
        return "rot"
    if temp_c >= 20:
        return "orange"
    if temp_c >= 10:
        return "grün"
    return "blau"


def est_ml(duration_s, duty, cfg):
    """Grobe Mengenschaetzung; wird nach der Pumpen-Kalibrierung ersetzt."""
    return round(cfg["flow_l_per_min"] * (duration_s / 60.0) * max(0.2, duty) * 1000)


# ---------------- Engine-Zustand ----------------

class Engine:
    def __init__(self, cfg, pump, leds):
        self.cfg = cfg
        self.pump = pump
        self.leds = leds
        self.lock = threading.Lock()

        self.day = None
        self.budget_ml = 0
        self.consumed_ml = 0
        self.exhausted = False
        self.insult_active = False
        self._budget_locked = False

        self.inputs = {"pegel_cm": None, "rain24_mm": None, "temp_c": None,
                       "place": None, "nestle_price": None, "nestle_delta_pct": None,
                       "delayed_arrivals": None, "traffic_category": None}
        self.shot_duration_s = cfg["shot_min_s"]
        self.interval_min = interval_min(None, cfg)
        self.duty = cfg["default_duty"]
        self.nestle_ref = None
        self.next_shot_at = None
        self.last_shot = None
        self.yhtdn_count = 0

    # -- Tageswechsel --
    def _new_day(self, now):
        self.day = now.date()
        self.consumed_ml = 0
        self.exhausted = False
        self.insult_active = False
        self._budget_locked = False
        self.budget_ml = int(budget_l(self.inputs["pegel_cm"], self.inputs["rain24_mm"], self.cfg) * 1000)
        self.next_shot_at = now + timedelta(minutes=self.interval_min)
        journal.append("new_day", virtual_ts=now, budget_ml=self.budget_ml)

    def _maybe_recompute_budget(self, now):
        """Budget wird fixiert, sobald Pegel UND Regen des Tages da sind."""
        if not self._budget_locked and self.inputs["pegel_cm"] is not None \
                and self.inputs["rain24_mm"] is not None:
            self.budget_ml = int(budget_l(self.inputs["pegel_cm"], self.inputs["rain24_mm"], self.cfg) * 1000)
            self._budget_locked = True
            journal.append("budget_fixed", virtual_ts=now, budget_ml=self.budget_ml,
                           pegel_cm=self.inputs["pegel_cm"], rain24_mm=self.inputs["rain24_mm"])

    # -- Daten von Sammlern --
    def apply(self, source, value, now):
        if value is None:
            return
        with self.lock:
            if source == "pegel":
                self.inputs["pegel_cm"] = value["level_cm"]
                self._maybe_recompute_budget(now)
            elif source == "rain":
                self.inputs["rain24_mm"] = value["rain24_mm"]
                self.inputs["temp_c"] = value["temp_c"]
                self.inputs["place"] = value["place"]
                color = led_color(value["temp_c"])
                self.leds.set_color(color, LED_COLORS[color])
                self._maybe_recompute_budget(now)
            elif source == "nestle":
                self._on_price(value["price"], now)
            elif source == "trains":
                self.inputs["delayed_arrivals"] = value["delayed_arrivals"]
                self.interval_min = interval_min(value["delayed_arrivals"], self.cfg)
            elif source == "traffic":
                self.inputs["traffic_category"] = value["category"]
                self.duty = duty_for(value["category"], self.cfg)
            elif source == "ksta":
                if value.get("hit"):
                    self._yhtdn("ksta", value.get("hit_article", {}).get("title", "KSTA"), now)
            elif source == "musk":
                if value.get("trigger"):
                    self._yhtdn("musk", value.get("latest", "X-Post"), now)

    def _on_price(self, price, now):
        self.inputs["nestle_price"] = price
        if self.nestle_ref is None:
            self.nestle_ref = price
            self.inputs["nestle_delta_pct"] = 0.0
            return
        delta = (price - self.nestle_ref) / self.nestle_ref * 100.0
        self.inputs["nestle_delta_pct"] = round(delta, 3)
        if abs(delta) >= self.cfg["nestle_trigger_pct"]:
            self.shot_duration_s = shot_duration_s(delta, self.cfg)
            self.nestle_ref = price
            journal.append("nestle_trigger", virtual_ts=now, delta_pct=round(delta, 3),
                           duration_s=self.shot_duration_s)

    # -- Taktgeber --
    def tick(self, now):
        with self.lock:
            if self.day is None or now.date() != self.day:
                self._new_day(now)
            if self.next_shot_at is None:
                self.next_shot_at = now + timedelta(minutes=self.interval_min)
            if not self.exhausted and now >= self.next_shot_at:
                self._shot(self.shot_duration_s, self.duty, trigger="regelbetrieb", now=now)
                self.next_shot_at = now + timedelta(minutes=self.interval_min)
            # Regel 7: am Abend beleidigt, wenn Budget nicht erreicht
            self.insult_active = (not self.exhausted
                                  and now.hour >= 23
                                  and self.consumed_ml < self.budget_ml * 0.999)

    def _shot(self, duration_s, duty, trigger, now, source=None):
        ml = est_ml(duration_s, duty, self.cfg)
        if not self.pump.start_shot(duration_s, duty, trigger):
            journal.append("shot_skipped_pump_busy", virtual_ts=now, trigger=trigger)
            return False
        self.consumed_ml += ml
        self.last_shot = {"trigger": trigger, "duration_s": duration_s,
                          "duty": duty, "ml": ml, "at": now.isoformat(timespec="seconds")}
        if self.consumed_ml >= self.budget_ml:
            self.exhausted = True
        journal.append("shot", virtual_ts=now, trigger=trigger, duration_s=duration_s,
                       duty=duty, ml=ml, consumed_ml=self.consumed_ml, source=source)
        return True

    def _yhtdn(self, source, title, now):
        """Regel 2 + 7: zählt aufs Budget; bei erschöpftem Budget gibt es NICHTS."""
        if self.exhausted:
            journal.append("yhtdn_denied", virtual_ts=now, source=source, title=title)
            return
        ok = self._shot(self.cfg["yhtdn_duration_s"], self.duty, trigger="you-have-to-drink-now",
                        now=now, source=f"{source}: {title}")
        if ok:
            self.yhtdn_count += 1
            self.next_shot_at = now + timedelta(minutes=self.interval_min)
            logging.info("YHTDN ausgelöst durch %s (%s)", source, title)

    def insult_text(self):
        missing_ml = max(0, self.budget_ml - self.consumed_ml)
        line = random.choice(INSULTS)
        return line.format(missing=f"{missing_ml / 1000:.2f} L", budget=f"{self.budget_ml / 1000:.2f} L")

    def status(self, now=None):
        nxt = (self.next_shot_at - now).total_seconds() if (self.next_shot_at and now) else None
        return {
            "day": str(self.day) if self.day else None,
            "budget_ml": self.budget_ml,
            "consumed_ml": self.consumed_ml,
            "remaining_ml": max(0, self.budget_ml - self.consumed_ml),
            "progress_pct": round(100 * self.consumed_ml / self.budget_ml, 1) if self.budget_ml else 0,
            "exhausted": self.exhausted,
            "insult_active": self.insult_active,
            "yhtdn_count": self.yhtdn_count,
            "next_shot_in_s": round(nxt, 1) if nxt is not None else None,
            "interval_min": self.interval_min,
            "shot_duration_s": self.shot_duration_s,
            "duty_pct": round(self.duty * 100),
            "inputs": self.inputs,
            "last_shot": self.last_shot,
        }
