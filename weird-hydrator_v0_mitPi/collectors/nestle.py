"""Regel 3: Nestle-Aktienkurs (Yahoo Finance, Fallback Stooq)."""
import logging

from .base import Collector, http_json, http_text


class NestleCollector(Collector):
    name = "nestle"

    def _fetch(self):
        symbol = self.cfg["yahoo_symbol"]
        try:
            url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
                   f"?range=1d&interval=5m")
            data = http_json(url)
            price = float(data["chart"]["result"][0]["meta"]["regularMarketPrice"])
            source = "yahoo"
        except Exception as exc:  # noqa: BLE001 - Fallback auf Stooq
            logging.info("Yahoo fehlgeschlagen (%s), nutze Stooq", exc)
            s = symbol.split(".")[0].lower() + "." + symbol.split(".")[1].lower()
            csv_text = http_text(f"https://stooq.com/q/l/?s={s}&f=sd2t2ohlcv&h&e=csv")
            price = float(csv_text.strip().splitlines()[1].split(",")[6])
            source = "stooq"
        return {"price": price, "currency": "CHF", "source": source}

    def _demo(self):
        if not hasattr(self, "_p"):
            self._p = 85.0
        self._p *= 1.0 + random_delta()
        return {"price": round(self._p, 2), "currency": "CHF", "source": "demo"}


def random_delta():
    import random
    # haeufig klein, gelegentlich gross genug (>0.5%) fuer Trigger
    return random.choice([random.uniform(-0.002, 0.002)] * 5 + [random.uniform(-0.008, 0.008)])
