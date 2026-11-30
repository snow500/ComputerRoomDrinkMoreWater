"""LEDs (Regel 6). Mock: merkt sich nur die Farbe.
Real: WS2812B-Strip am led_pin (Pi, spaeter via rpi-ws281x anzubinden)."""


class MockLEDs:
    def __init__(self, cfg=None):
        self.current = {"name": "unbekannt", "hex": "#8e8e93"}

    def set_color(self, name, hex_color):
        self.current = {"name": name, "hex": hex_color}
        print(f"[LED-MOCK] Farbe: {name} ({hex_color})")

    def status(self):
        return dict(self.current)


class RealLEDs:
    def __init__(self, cfg, num_leds=4):
        # TODO bei Pi-Inbetriebnahme: rpi-ws281x anbinden
        raise NotImplementedError("RealLEDs noch nicht implementiert - erst bei Hardware-Bau")

    def set_color(self, name, hex_color):
        raise NotImplementedError
