"""Startpunkt: python main.py --demo --time-factor 60

  --demo          Sammler liefern synthetische Werte (keine echten API-Calls)
  --time-factor   virtuelle Zeit beschleunigen (60 -> 1 Tag = 24 reale Minuten)
  --hardware      mock | auto | hardware
                  (mock = Simulation, hardware = USB-Relais/Pi,
                   auto = echt nur auf dem Raspberry Pi)
  --port          Dashboard-Port (Default 8000; bewusst nicht 5000 -> macOS AirPlay)
"""
import argparse
import json
import threading
from datetime import timedelta

from core.clock import VirtualClock
from dashboard.app import create_app
from collectors.rhein import RheinCollector
from collectors.rain import RainCollector
from collectors.nestle import NestleCollector
from collectors.trains import TrainsCollector
from collectors.traffic import TrafficCollector
from collectors.ksta import KstaCollector
from collectors.musk import MuskCollector
from hardware import make_pump, make_leds
from rules.engine import Engine


def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class Scheduler(threading.Thread):
    def __init__(self, clock, engine, refs):
        super().__init__(daemon=True)
        self.clock = clock
        self.engine = engine
        self.refs = refs  # (collector, interval_s)
        self._stop = threading.Event()

    def run(self):
        now = self.clock.now()
        for c, _ in self.refs:
            c.next_poll = now  # alle sofort beim Start abrufen
        while not self._stop.is_set():
            now = self.clock.now()
            for c, interval_s in self.refs:
                if c.next_poll is None or now >= c.next_poll:
                    c.last_poll = now
                    value = c.poll()
                    c.next_poll = now + timedelta(seconds=interval_s)
                    self.engine.apply(c.name, value, now)
            self.engine.tick(now)
            self._stop.wait(0.4)

    def stop(self):
        self._stop.set()


def main():
    ap = argparse.ArgumentParser(description="Weird Hydrator")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--demo", action="store_true", help="synthetische Daten statt echter APIs")
    ap.add_argument("--time-factor", type=float, default=1.0)
    ap.add_argument("--hardware", choices=["mock", "auto", "hardware"],
                    default="auto")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()

    cfg = load_config(args.config)
    clock = VirtualClock(args.time_factor)
    pump = make_pump(cfg, args.hardware, time_factor=args.time_factor)
    leds = make_leds(cfg, args.hardware)
    engine = Engine(cfg, pump, leds)

    refs = [
        (RheinCollector(cfg, demo=args.demo), cfg["poll_seconds"]["pegel"]),
        (RainCollector(cfg, demo=args.demo, clock=clock), cfg["poll_seconds"]["rain"]),
        (NestleCollector(cfg, demo=args.demo), cfg["poll_seconds"]["nestle"]),
        (TrainsCollector(cfg, demo=args.demo), cfg["poll_seconds"]["trains"]),
        (TrafficCollector(cfg, demo=args.demo), cfg["poll_seconds"]["traffic"]),
        (KstaCollector(cfg, demo=args.demo), cfg["poll_seconds"]["ksta"]),
        (MuskCollector(cfg, demo=args.demo), cfg["poll_seconds"]["musk"]),
    ]

    sched = Scheduler(clock, engine, refs)
    sched.start()
    print(f"Weird Hydrator läuft. Demo={args.demo}, Faktor={args.time_factor}x")
    print(f"Dashboard: http://localhost:{args.port}")

    app = create_app(clock, engine, [c for c, _ in refs], sched)
    try:
        app.run(host="0.0.0.0", port=args.port, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        pass
    finally:
        sched.stop()
        pump.stop()


if __name__ == "__main__":
    main()
