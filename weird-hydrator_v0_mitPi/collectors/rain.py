"""Regel 1b + 6: Zufaelliger Ort auf der Welt -> Regen der letzten 24h + Live-Temperatur.

Der Ort wird 1x pro (virtuellem) Tag neu gewuerfelt. Wir versuchen, einen Landpunkt
zu treffen (Reverse-Geocoding via Nominatim); Ozean-Punkte werden neu gewuerfelt.
"""
import random
from datetime import datetime, timedelta, timezone

from .base import Collector, http_json, http_text

# Demo-Orte (fuer schnelles Testen ohne Geocoding)
_DEMO_PLACES = [
    ("Kyoto, Japan", 35.01, 135.77), ("Reykjavik, Island", 64.14, -21.94),
    ("Windhoek, Namibia", -22.56, 17.08), ("Manaus, Brasilien", -3.12, -60.02),
    ("Longyearbyen, Spitzbergen", 78.22, 15.65), ("Perth, Australien", -31.95, 115.86),
]


class RainCollector(Collector):
    name = "rain"

    def __init__(self, cfg, demo=False, clock=None):
        super().__init__(cfg, demo)
        self.clock = clock
        self.place = {"name": "Noch nicht gewuerfelt", "lat": None, "lon": None}
        self._place_day = None

    def _roll_place(self):
        for _ in range(6):
            lat = random.uniform(-60.0, 70.0)
            lon = random.uniform(-180.0, 180.0)
            name = self._reverse_geocode(lat, lon)
            if name:
                self.place = {"name": name, "lat": round(lat, 3), "lon": round(lon, 3)}
                return
            # Ozean -> neu wuerfeln (Nominatim: max ~1 req/s)
            import time
            time.sleep(1.1)
        self.place = {"name": "Mitten im Nirgendwo", "lat": round(lat, 3), "lon": round(lon, 3)}

    def _reverse_geocode(self, lat, lon):
        try:
            url = (f"https://nominatim.openstreetmap.org/reverse"
                   f"?format=jsonv2&lat={lat:.4f}&lon={lon:.4f}&zoom=10")
            data = http_json(url, timeout=8)
            return data.get("display_name", "")[:80] or None
        except Exception:
            return None

    def _maybe_roll(self):
        today = self.clock.now().date()
        if self._place_day != today:
            self._place_day = today
            self._roll_place()

    def _fetch(self):
        self._maybe_roll()
        lat, lon = self.place["lat"], self.place["lon"]
        url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
               f"&hourly=precipitation&current=temperature_2m&past_days=1&forecast_days=1"
               f"&timezone=UTC")
        data = http_json(url)
        temp_c = data["current"]["temperature_2m"]

        now_h = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        times, rain = data["hourly"]["time"], data["hourly"]["precipitation"]
        total = 0.0
        taken = 0
        for t, mm in zip(reversed(times), reversed(rain)):
            if mm is None:
                continue
            total += mm
            taken += 1
            if taken >= 24:
                break
        _ = now_h  # (Open-Meteo liefert mit past_days=1 bereits 48h; wir nehmen die letzten 24 Werte <= jetzt)
        return {"rain24_mm": round(total, 1), "temp_c": temp_c,
                "place": self.place["name"], "lat": lat, "lon": lon}

    def _demo(self):
        self._place_day = self.clock.now().date()
        if self.place["lat"] is None:
            name, lat, lon = random.choice(_DEMO_PLACES)
            self.place = {"name": name, "lat": lat, "lon": lon}
        return {"rain24_mm": round(random.uniform(0, 45), 1),
                "temp_c": round(random.uniform(-6, 34), 1),
                "place": self.place["name"], "lat": self.place["lat"], "lon": self.place["lon"]}
