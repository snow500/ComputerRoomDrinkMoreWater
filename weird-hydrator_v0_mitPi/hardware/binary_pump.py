"""Binäre 12V-Pumpe (nur AN/AUS) - Druck über Stotterbetrieb simuliert.

Die Pumpe kennt nur "Strom ja/nein". Der Duty (40/70/100 % aus Regel 5)
wird daher als langsames PWM in Software umgesetzt: innerhalt der
Shot-Dauer läuft die Pumpe anteilig, z. B. Duty 0.4 bei 1.5s-Zyklus:
0.6 s AN, 0.9 s AUS, wiederholen. Die Wassermenge (flow * Zeit * Duty)
und das "weichere" Gefühl bleiben erhalten.

USBSerialPump steuert eine 1-Kanal-USB-Relaiskarte (CH340) am Laptop.
Standard-Kommandos: AN = A0 01 01 A2, AUS = A0 01 00 A3 (hex, 9600 Baud).
"""
import threading
import time


class BinaryPump:
    """Basis: Stotter-Scheduler. Subklassen setzen _set_output(bool) um."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._cycle = float(cfg.get("pump_pwm_cycle_s", 1.5))
        self._stop_evt = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self.state = {"running": False, "trigger": None, "duty": None,
                      "duration_s": None}

    def _set_output(self, on: bool):
        raise NotImplementedError

    def start_shot(self, duration_s, duty, trigger):
        with self._lock:
            if self.state["running"]:
                return False  # Pumpe läuft schon -> Shot verfällt
            self._stop_evt.clear()
            self.state.update({"running": True, "trigger": trigger,
                               "duty": duty, "duration_s": duration_s})
            self._thread = threading.Thread(
                target=self._run, args=(duration_s, duty), daemon=True)
            self._thread.start()
        return True

    def _run(self, duration_s, duty):
        try:
            deadline = time.monotonic() + max(0.05, duration_s)
            if duty >= 0.95:  # Dauerlauf
                self._set_output(True)
                print(f"[PUMPE] AN {duration_s:.1f}s @ {duty * 100:.0f}% (durchgehend)")
                self._stop_evt.wait(max(0.05, deadline - time.monotonic()))
            else:
                print(f"[PUMPE] AN {duration_s:.1f}s @ {duty * 100:.0f}% (stotternd, "
                      f"Zyklus {self._cycle:.1f}s)")
                while time.monotonic() < deadline and not self._stop_evt.is_set():
                    now = time.monotonic()
                    on_s = min(self._cycle * duty, deadline - now)
                    if on_s > 0.02:
                        self._set_output(True)
                        if self._stop_evt.wait(on_s):
                            break
                    off_s = min(self._cycle * (1 - duty),
                                deadline - time.monotonic())
                    if off_s > 0.02:
                        self._set_output(False)
                        if self._stop_evt.wait(off_s):
                            break
        finally:
            self._set_output(False)
            with self._lock:
                self.state["running"] = False
            print("[PUMPE] AUS")

    def stop(self):
        self._stop_evt.set()
        if self._thread:
            self._thread.join(timeout=2)

    def status(self):
        return dict(self.state)


class USBSerialPump(BinaryPump):
    """Pumpe über USB-Relaiskarte am Laptop (seriell, z. B. CH340)."""

    def __init__(self, cfg):
        super().__init__(cfg)
        import serial  # pyserial

        port = cfg.get("pump_serial_device") or self._autodetect()
        if not port:
            raise RuntimeError(
                "Kein USB-Serial-Gerät gefunden. USB-Relaiskarte anstecken oder "
                "'pump_serial_device' in config.json setzen (z. B. /dev/cu.usbserial-XXXX).")
        mode = cfg.get("pump_serial_mode", "hex")
        if mode == "hex":
            self._cmds = (
                bytes.fromhex(cfg.get("pump_serial_cmd_on", "A00101A2")),
                bytes.fromhex(cfg.get("pump_serial_cmd_off", "A00100A3")),
            )
        else:  # "text"
            self._cmds = (
                (cfg.get("pump_serial_cmd_on", "on") + "\n").encode(),
                (cfg.get("pump_serial_cmd_off", "off") + "\n").encode(),
            )
        self._ser = serial.Serial(port, int(cfg.get("pump_serial_baud", 9600)),
                                  timeout=0.2)
        self._set_output(False)  # sicherstellen, dass sie aus ist
        print(f"[PUMPE] USB-Relaiskarte: {port} ({mode})")

    @staticmethod
    def _autodetect():
        import glob
        pats = ["/dev/cu.usbserial*", "/dev/tty.usbserial*",
                "/dev/cu.usbmodem*", "/dev/tty.usbmodem*",
                "/dev/ttyUSB*", "/dev/ttyACM*"]
        for pat in pats:
            hits = sorted(glob.glob(pat))
            if hits:
                return hits[0]
        return None

    def _set_output(self, on):
        self._ser.write(self._cmds[0 if on else 1])
        self._ser.flush()
