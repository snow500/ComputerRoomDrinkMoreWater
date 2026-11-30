"""Regel 1a: Rheinpegel Köln.

Primär: infranode.dev (Proxy für den offiziellen WSV-Pegelonline-Datensatz).
Fallback: WSV Pegelonline direkt (falls infranode mal down ist).
"""
from urllib.parse import quote

from .base import Collector, http_json


class RheinCollector(Collector):
    name = "pegel"

    def _fetch(self):
        # 1) infranode
        try:
            data = http_json(self.cfg["pegel_url"])
            payload = data["payload"] if "payload" in data else data["data"]["payload"]
            return {"level_cm": float(payload["value"]),
                    "unit": payload.get("unit", "cm"),
                    "observed": data.get("observed_at"),
                    "source": "infranode"}
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        # 2) WSV Pegelonline direkt
        station = quote(self.cfg.get("pegel_station", "KÖLN"))
        data = http_json(f"https://www.pegelonline.wsv.de/webservices/rest-api/v2/"
                         f"stations/{station}/W/currentvalue.json")
        return {"level_cm": float(data["value"]), "unit": "cm",
                "observed": data.get("timestamp"), "source": "pegelonline",
                "infranode_error": str(last_err)}

    def _demo(self):
        import random
        if not hasattr(self, "_v"):
            self._v = random.uniform(150.0, 500.0)
        self._v = min(700.0, max(60.0, self._v + random.uniform(-45, 45)))
        return {"level_cm": round(self._v, 1), "unit": "cm", "observed": None,
                "source": "demo"}
