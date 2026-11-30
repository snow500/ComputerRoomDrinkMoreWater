"""Echte Pumpe auf dem Raspberry Pi: 12V über MOSFET/Relais, GPIO an/aus.

Die Pumpe ist binär (nur AN/AUS) - Druck = Stotterbetrieb, siehe
binary_pump.BinaryPump. Verkabelung: GPIO (pump_pin) -> Gate -> MOSFET
(IRLZ44N) oder Relais-Modul; Flyback-Diode (1N4007) über die Pumpe;
GND Pi + GND Netzteil verbinden.
"""
from .binary_pump import BinaryPump


class RealPump(BinaryPump):
    def __init__(self, cfg):
        super().__init__(cfg)
        from gpiozero import DigitalOutputDevice  # noqa: späte ImportError ok
        self._dev = DigitalOutputDevice(int(cfg["pump_pin"]))
        self._dev.off()

    def _set_output(self, on):
        if on:
            self._dev.on()
        else:
            self._dev.off()
