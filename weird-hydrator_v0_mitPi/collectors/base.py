"""Basis fuer alle Daten-Sammler: HTTP-Helfer + Fehlerbehandlung + Demo-Modus."""
import logging

import requests

UA = {"User-Agent": "Mozilla/5.0 (weird-hydrator/0.1; private dev project)"}


def http_json(url: str, timeout: int = 12, headers=None):
    r = requests.get(url, headers={**UA, **(headers or {})}, timeout=timeout)
    r.raise_for_status()
    return r.json()


def http_post_json(url: str, json_body=None, timeout: int = 20, headers=None):
    r = requests.post(url, json=json_body, headers={**UA, **(headers or {})}, timeout=timeout)
    r.raise_for_status()
    return r.json()


def http_text(url: str, timeout: int = 12, headers=None):
    r = requests.get(url, headers={**UA, **(headers or {})}, timeout=timeout)
    r.raise_for_status()
    return r.text


class Collector:
    name = "base"

    def __init__(self, cfg: dict, demo: bool = False):
        self.cfg = cfg
        self.demo = demo
        self.last_value = None    # letzter erfolgreicher Wert
        self.last_error = None
        self.last_poll = None     # virtuelle Zeit
        self.next_poll = None

    def poll(self):
        """Liefert dict mit Werten oder None (bei Fehler)."""
        try:
            value = self._demo() if self.demo else self._fetch()
            self.last_value = value
            self.last_error = None
        except Exception as exc:  # noqa: BLE001 - Sammler duerfen nichts kaputt machen
            self.last_error = f"{type(exc).__name__}: {exc}"
            logging.warning("[%s] Abruf fehlgeschlagen: %s", self.name, self.last_error)
            value = None
        return value

    def meta(self) -> dict:
        return {
            "last_poll": self.last_poll.isoformat(timespec="seconds") if self.last_poll else None,
            "error": self.last_error,
            "demo": self.demo,
        }

    # --- Implementierung in Unterklassen ---
    def _fetch(self):
        raise NotImplementedError

    def _demo(self):
        raise NotImplementedError
