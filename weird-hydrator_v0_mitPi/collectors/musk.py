"""Regel 2a: "You have to drink now!" wenn Elon Musk auf X postet.

Variante (b): ein generischer RSS/Atom-Feed (z. B. via RSS-Bridge-Instanz),
der Musks Posts spiegelt. Konfiguration: musk_rss_url in config.json.
Wenn keine URL gesetzt ist oder der Feed bricht: egal - es geht nur ein
YHTDN-Shot verloren, der Regelbetrieb laeuft weiter.
"""
from .base import Collector
from .ksta import _parse_rss


class MuskCollector(Collector):
    name = "musk"

    def __init__(self, cfg, demo=False):
        super().__init__(cfg, demo)
        self._last_guid = None

    def _fetch(self):
        url = self.cfg.get("musk_rss_url", "")
        if not url:
            return {"enabled": False, "trigger": False}
        items = _parse_rss(http_text(url))
        if not items:
            return {"enabled": True, "trigger": False}
        guid = items[0][0]
        trigger = self._last_guid is not None and guid != self._last_guid
        self._last_guid = guid
        return {"enabled": True, "trigger": trigger,
                "latest": items[0][1][:100]}

    def _demo(self):
        return {"enabled": False, "trigger": False}
