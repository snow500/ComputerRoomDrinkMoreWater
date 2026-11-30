"""Virtuelle Uhr: Echtzeit * factor.

factor=1  -> echte Zeit (Produktivbetrieb auf dem Pi)
factor=60 -> 1 virtueller Tag = 24 reale Minuten (Testen am Mac)
"""
import time
from datetime import datetime, timedelta


class VirtualClock:
    def __init__(self, factor: float = 1.0):
        self.factor = max(1.0, float(factor))
        self._start = time.monotonic()
        self._start_wall = datetime.now()

    def now(self) -> datetime:
        elapsed = time.monotonic() - self._start
        return self._start_wall + timedelta(seconds=elapsed * self.factor)
