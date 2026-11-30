"""Regel 4: Verspätete Züge am Köln Hbf - offizielle DB-API "OpenBoards".

Wichtig gelernt: Die API ist ein POST-Endpoint mit JSON-Body (nicht GET!),
Basis: https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/
Auth über die Marketplace-Header DB-Client-Id + DB-Api-Key (beide nötig!).

Verspätung = time (Prognose) minus timeSchedule (Plan). Entries mit
timeType "SCHEDULE" haben keine Live-Daten (Differenz = 0).
"""
from datetime import datetime

from .base import Collector, http_json, http_post_json

_OPENBOARDS_BASE = "https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1"
# Der DB-WAF lehnt unsere eigene UA-Zeile ab (HTTP 406) -> normaler Browser-UA
_BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
               "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _parse_iso(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _delay_minutes(entry):
    a = _parse_iso(entry.get("time"))
    b = _parse_iso(entry.get("timeSchedule"))
    if not a or not b:
        return None
    return (a - b).total_seconds() / 60.0


class TrainsCollector(Collector):
    name = "trains"

    def _fetch(self):
        eva = self.cfg["db_station_eva"]
        cid = self.cfg.get("db_client_ID", "")
        key = self.cfg.get("db_api_key", "")

        if cid and key:
            data = http_post_json(
                f"{_OPENBOARDS_BASE}/arrivals",
                json_body={
                    "stopPlaceOrStation": {"evaNumbers": [eva]},
                    "maxViaStops": 0,
                    "maxEntriesPerTransportType": 25,
                    "languages": ["deu"],
                },
                headers={"DB-Api-Key": key, "DB-Client-Id": cid,
                         "Accept": "application/json",
                         "User-Agent": _BROWSER_UA})
            arrivals = data.get("arrivals", [])
            count = 0
            for a in arrivals:
                d = _delay_minutes(a)
                if d is not None and d >= float(self.cfg["delay_min_minutes"]):
                    count += 1
            return {"delayed_arrivals": count, "source": "open-boards",
                    "board_size": len(arrivals)}

        # Fallback ohne Key (inoffiziell, Zustand unklar)
        try:
            data = http_json(f"https://v6.db.transport.rest/stops/{eva}/arrivals"
                             f"?duration=90&results=50")
            count = 0
            for a in data.get("arrivals", []):
                d = self._rest_delay_minutes(a)
                if d is not None and d >= float(self.cfg["delay_min_minutes"]):
                    count += 1
            return {"delayed_arrivals": count, "source": "transport.rest"}
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                "Keine Bahn-Quelle: db_client_ID + db_api_key in config.json "
                "setzen (OpenBoards auf developers.deutschebahn.com).") from exc

    @staticmethod
    def _rest_delay_minutes(arrival):
        when, planned = arrival.get("when"), arrival.get("plannedWhen")
        if not when or not planned:
            return None
        try:
            w = datetime.fromisoformat(when.replace("Z", "+00:00"))
            p = datetime.fromisoformat(planned.replace("Z", "+00:00"))
        except ValueError:
            return None
        return (w - p).total_seconds() / 60.0

    def _demo(self):
        import random
        return {"delayed_arrivals": max(0, int(random.gauss(6, 5))), "source": "demo"}
