#!/usr/bin/env python3
"""pump.py — Mini-CLI für die Pumpe (Uno R3 + L293D-Shield).

Protokoll: AGENTS.md Abschnitt 3 (9600 Baud, Zeilen mit \\n).
Der Arduino antwortet nach Öffnen des Ports zuerst READY (Auto-Reset durch DTR).

Usage:
  python3 tools/pump.py PING
  python3 tools/pump.py PUMP 4000 70     # 4 s Shot bei 70 % Duty
                                         # (Firmware blinkt vorher 5 s auf LED A0)
  python3 tools/pump.py LED ON|OFF      # rote LED manuell (Vorwarnung nutzt sie ebenfalls)
  python3 tools/pump.py STOP             # Sicherheitsventil: sofort aus
  python3 tools/pump.py --port /dev/cu.usbmodemXXXX PING

Exit-Code: 0 = DONE/PONG/OK, 1 = ERR/Timeout/kein Board. Zeilen werden als
"<< <zeile>" ausgegeben, damit der Agent sie direkt parsen kann.
"""
import argparse
import glob
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial fehlt: python3 -m pip install pyserial  (oder venv nutzen)")

PORT_PATTERNS = (
    "/dev/cu.usbmodem*",
    "/dev/cu.usbserial*",
    "/dev/tty.usbmodem*",
    "/dev/tty.usbserial*",
)
READY_TIMEOUT_S = 8.0    # Uno-Bootloader braucht nach Auto-Reset ~2 s
QUIET_S = 1.0            # Ende, wenn nach letzter Zeile diese Zeit nichts kommt


def detect_port():
    for pat in PORT_PATTERNS:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[0]
    return None


def normalize(command):
    """Verb großschreiben (Firmware ist case-sensitiv), Werte unverändert lassen."""
    parts = command.strip().split()
    if not parts:
        sys.exit("ERR: leerer Befehl")
    return " ".join([parts[0].upper()] + parts[1:])


def wait_ready(ser):
    deadline = time.monotonic() + READY_TIMEOUT_S
    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        line = raw.decode(errors="replace").strip()
        if not line:
            continue
        print(f"<< {line}")
        if line == "READY":
            return True
    return False


def run(ser, command, total_timeout_s):
    verb = command.split()[0]
    ser.write((command + "\n").encode())
    ser.flush()
    print(f">> {command}")
    end = time.monotonic() + total_timeout_s
    quiet_deadline = None
    got_ack = False
    while time.monotonic() < end:
        raw = ser.readline()
        if raw:
            line = raw.decode(errors="replace").strip()
            if line:
                print(f"<< {line}")
                quiet_deadline = time.monotonic() + QUIET_S
                if line.startswith("ERR"):
                    return 1
                if line == "PONG" or line.startswith("DONE"):
                    return 0
                if line.startswith("OK"):
                    got_ack = True
        # Quiet-Abbruch nur für PING/STOP (DONE bei PUMP kommt erst nach Shot-Ende)
        if verb != "PUMP" and quiet_deadline and time.monotonic() > quiet_deadline:
            break
    if verb == "PUMP":
        print("ERR: timeout ohne DONE")
        return 1
    return 0 if got_ack else 1


def main():
    ap = argparse.ArgumentParser(description="Pumpen-CLI (Protokoll: AGENTS.md Abschnitt 3)")
    ap.add_argument("command", nargs="+", help='PING | STOP | PUMP <ms> <duty>  (auch als "PUMP <ms> <duty>")')
    ap.add_argument("--port", default=None, help="Default: Autodetect /dev/cu.usb*")
    ap.add_argument("--baud", type=int, default=9600)
    args = ap.parse_args()

    port = args.port or detect_port()
    if not port:
        sys.exit("ERR: kein Arduino-Port gefunden (/dev/cu.usbmodem*, /dev/cu.usbserial*) — Board angesteckt?")

    command = normalize(" ".join(args.command))
    if command.split()[0] == "PUMP":
        ms = int(command.split()[1]) if len(command.split()) > 1 else 0
        # +17 s: 12 s Puffer + 5 s LED-Vorwarnung der Firmware vor dem eigentlichen Shot
        total_timeout_s = ms / 1000.0 + 17.0
    else:
        total_timeout_s = 10.0

    try:
        ser = serial.Serial(port, args.baud, timeout=0.5)
    except serial.SerialException as exc:
        sys.exit(f"ERR: Port {port} nicht offen: {exc}")

    try:
        if not wait_ready(ser):
            sys.exit(f"ERR: kein READY vom Board ({port})")
        sys.exit(run(ser, command, total_timeout_s))
    except KeyboardInterrupt:
        print("ERR: abgebrochen")
        sys.exit(1)
    finally:
        ser.close()


if __name__ == "__main__":
    main()
