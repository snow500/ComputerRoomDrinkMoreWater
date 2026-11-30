"""Mock-Pumpe: tut nur so. Loggt Schaltvorgaenge und simuliert Lauffzeit.

Shots laufen in virtueller Zeit mit (duration / factor), damit im Demo-Modus
mit beschleunigter Uhr alles zusammenpasst. Mengenschaetzung macht die Engine.
"""
import threading


class MockPump:
    def __init__(self, cfg, time_factor=1.0):
        self.cfg = cfg
        self.factor = max(1.0, time_factor)
        self._timer = None
        self._lock = threading.Lock()
        self.state = {"running": False, "until": None, "trigger": None,
                      "duty": None, "duration_s": None}

    def start_shot(self, duration_s, duty, trigger):
        with self._lock:
            if self.state["running"]:
                return False  # Pumpe läuft schon -> Shot verfällt
            real_s = max(0.05, duration_s / self.factor)
            self.state.update({"running": True, "trigger": trigger,
                               "duty": duty, "duration_s": duration_s,
                               "until": f"{real_s:.1f}s real (virtuell {duration_s:.1f}s)"})
            self._timer = threading.Timer(real_s, self._stop)
            self._timer.daemon = True
            self._timer.start()
        print(f"[PUMPE-MOCK] AN  {duration_s:.1f}s @ {duty * 100:.0f}%  ({trigger})")
        return True

    def _stop(self):
        with self._lock:
            self.state["running"] = False
        print("[PUMPE-MOCK] AUS")

    def stop(self):
        if self._timer:
            self._timer.cancel()
        self._stop()

    def status(self):
        return dict(self.state)
