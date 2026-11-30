"""Hardware-Fabrik: waehlt Mock, USB-Relais (Laptop) oder GPIO (Pi)."""
import os

from .mock_pump import MockPump
from .leds import MockLEDs


def _on_pi():
    try:
        with open("/proc/device-tree/model", "r") as f:
            return "Raspberry" in f.read()
    except Exception:
        return False


def make_pump(cfg, mode, time_factor=1.0):
    """mode: 'mock' (immer fake), 'hardware' (echt: USB-Relais am Laptop,
    GPIO am Pi), 'auto' (echt nur auf dem Pi, sonst Mock)."""
    pi = _on_pi()
    if mode == "mock":
        return MockPump(cfg, time_factor)
    if mode == "hardware" or (mode == "auto" and pi):
        if pi:
            from .real_pump import RealPump
            return RealPump(cfg)
        from .binary_pump import USBSerialPump
        return USBSerialPump(cfg)
    return MockPump(cfg, time_factor)


def make_leds(cfg, mode):
    if mode == "mock" or (mode != "hardware" and not _on_pi()):
        return MockLEDs(cfg)
    from .leds import RealLEDs
    return RealLEDs(cfg)
