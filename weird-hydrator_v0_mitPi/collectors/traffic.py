"""Regel 5: Verkehrsfluss Zoobruecke Koeln - TomTom Traffic Flow API (Key noetig).

Kategorie: frei / stockend / stau (ueber Verhaeltnis aktuelle Geschwindigkeit
zu freier Geschwindigkeit). Ohne Key liefert der Sammler 'unbekannt'.
"""
from .base import Collector, http_json


class TrafficCollector(Collector):
    name = "traffic"

    def _fetch(self):
        key = self.cfg.get("tomtom_key", "")
        if not key:
            return {"category": "unbekannt", "ratio": None, "road": None}
        url = (f"https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json"
               f"?key={key}&point={self.cfg['zoobruecke_point']}")
        data = http_json(url)["flowSegmentData"]
        ratio = float(data["currentSpeed"]) / max(1.0, float(data["freeFlowSpeed"]))
        if ratio >= 0.75:
            cat = "frei"
        elif ratio >= 0.4:
            cat = "stockend"
        else:
            cat = "stau"
        return {"category": cat, "ratio": round(ratio, 2), "road": data.get("roadName")}

    def _demo(self):
        import random
        cat = random.choice(["frei", "frei", "stockend", "stau"])
        ratio = {"frei": random.uniform(0.8, 1.0),
                 "stockend": random.uniform(0.45, 0.75),
                 "stau": random.uniform(0.1, 0.4)}[cat]
        return {"category": cat, "ratio": round(ratio, 2), "road": "Zoobrücke (demo)"}
