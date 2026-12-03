#!/usr/bin/env python3
"""collect.py — ein Tick des DrinkMoreWaterinator.

Holt alle 7 Datenquellen (AGENTS.md Abschnitt 4), wendet die Interpretations-
regeln (Abschnitt 5) an, feuert fällige Shots über die Serial-CLI (Abschnitt 3)
und schreibt data/state.json, dashboard/status.json und data/log.jsonl
(Abschnitt 6/7). Der Cron-Job ruft dieses Skript alle 3 Minuten auf.

Usage: .venv/bin/python tools/collect.py [--demo]            # Formel-Tick (Regelbetrieb, Abschnitt 5)
       .venv/bin/python tools/collect.py --collect [--demo]  # Agent-Modus: nur Daten + YHTDN; Snapshot-JSON auf stdout
       .venv/bin/python tools/collect.py --record-shot <ms> <duty%> <trigger> [begruendung...]
       .venv/bin/python tools/collect.py --record-decision [begruendung...] [--next-consult-min N]
       .venv/bin/python tools/collect.py --agent-unavailable [grund...]   (Agent-Modus: AGENTS.md Abschnitt 11)
"""
import argparse
import json
import random
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # DrinkmoreWaterinator_v1
DASH, DATA, TOOLS = ROOT / "dashboard", ROOT / "data", ROOT / "tools"
STATE_F, LOG_F, STATUS_F = DATA / "state.json", DATA / "log.jsonl", DASH / "status.json"

GENERIC_UA = "Mozilla/5.0 (weird-hydrator/1.0; private dev project)"
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CONTENT_NS = "{http://purl.org/rss/1.0/modules/content/}encoded"
WORD = re.compile(r"\bwasser\b", re.IGNORECASE)
TAGS = re.compile(r"(?s)<[^>]+>")
SCRIPT = re.compile(r"(?is)<(script|style).*?</\1>")

# Konstanten (AGENTS.md Abschnitt 5)
PEGEL_MIN, PEGEL_MAX = 100.0, 600.0
RAIN_NORM_MM = 30.0
BUDGET_MIN_L, BUDGET_MAX_L = 0.5, 5.0
NESTLE_TRIGGER_PCT, NESTLE_NORM_PCT = 0.5, 5.0
SHOT_MIN_S, SHOT_MAX_S = 0.5, 10.0
YHTDN_MS, YHTDN_S = 4000, 4.0
INTERVAL_MIN_MIN, INTERVAL_MAX_MIN = 3, 10
DELAY_MIN_MINUTES, DELAY_NORM_COUNT = 5, 12
FLOW_L_PER_MIN = 1.2
DEFAULT_DUTY = 0.7
# Agent-Entscheidungsmodus (AGENTS.md Abschnitt 11)
AGENT_MARKER = ROOT / "agent_mode.on"     # Datei vorhanden → Agent entscheidet, Formelwerk schläft
SHOT_MIN_MS, SHOT_MAX_MS = 500, 10000     # harte Schiene §11.2 (Firmware-Cap 30000 bleibt zweite Schranke)
DUTY_MIN_PCT, DUTY_MAX_PCT = 20, 100      # harte Schiene §11.2
# Präsentationsmodus (AGENTS.md Abschnitt 12): ein Präsentationstag = ~15 Minuten.
PRES_MARKER = ROOT / "pres_mode.on"
PRES_DEFAULTS = {
    "tick_s": 15,
    "source_interval_s": {"pegel": 60, "rain": 180, "nestle": 30, "trains": 48,
                          "traffic": 30, "ksta": 600, "musk": 15},
    "consult_min_min": 1.0, "consult_min_max": 1.25,
    "budget_range_ml": [1650, 1950],       # pro Show neu gewürfelt, ganze ml (§12.2)
    "show_minutes": 15,                    # Showende = erster Tick + show_minutes
    "finale_window_s": 120,                # Rest-Budget wird garantiert ausgepumpt (§12.6)
    "forced_ksta": 4, "forced_musk": 3,    # erzwungene Beats (Beschluss Till 03.12.)
    "forced_first_min": 1.0, "forced_last_min": 13.0,
    "forced_gap_min": 1.0,
}


def pres_config():
    """Marker pres_mode.on vorhanden → Präsentations-Zahlen (§12); sonst None.
    pres_config.json im Projektordner überschreibt einzelne Defaults."""
    if not PRES_MARKER.exists():
        return None
    cfg = dict(PRES_DEFAULTS)
    f = ROOT / "pres_config.json"
    if f.exists():
        try:
            cfg.update(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def plan_beats(cfg, now):
    """§12.3: erzwungene YHTDN-Zeitpunkte würfeln (Minute 1–13, Abstand ≥ forced_gap_min).
    forced_ksta KSTA-Beats + forced_musk Musk-Beats, Reihenfolge zufällig. Absolut geplant,
    damit State-Neustarts weiterlaufen."""
    lo = cfg.get("forced_first_min", 1.0) * 60
    hi = cfg.get("forced_last_min", 13.0) * 60
    gap = cfg.get("forced_gap_min", 1.0) * 60
    n_ksta = max(0, int(cfg.get("forced_ksta", 4)))
    n_musk = max(0, int(cfg.get("forced_musk", 3)))
    n = n_ksta + n_musk
    sources = ["ksta"] * n_ksta + ["musk"] * n_musk
    random.shuffle(sources)
    times = []
    for _ in range(300):
        cand = sorted(random.uniform(lo, hi) for _ in range(n))
        if all(b - a >= gap for a, b in zip(cand, cand[1:])):
            times = cand
            break
    if not times:  # Fallback: gleichmäßig verteilt
        times = [lo + (hi - lo) * (i + 1) / (n + 1) for i in range(n)]
    return [{"at": (now + timedelta_min(t / 60.0)).isoformat(timespec="seconds"),
             "source": sources[i], "fired": False} for i, t in enumerate(times)]
DEMO_PLACES = [("Kyoto, Japan", 35.01, 135.77), ("Reykjavik, Iceland", 64.14, -21.94),
               ("Windhoek, Namibia", -22.56, 17.08), ("Manaus, Brazil", -3.12, -60.02),
               ("Longyearbyen, Svalbard", 78.22, 15.65), ("Perth, Australia", -31.95, 115.86)]
BANNERS = [
    "Daily reflection: {missing} of {budget} missed. We're not angry. We're impressed, honestly. In the wrong direction.",
    "Your hydration ring is still open. So is the question of how seriously you're taking this.",
    "Today's practice was acceptance. Tomorrow's is {budget}. Namaste.",
    "You didn't reach your goal, and that's okay. We say that a lot. It's becoming less true every day ({missing} short, to be precise).",
    "A gentle reminder that your body is mostly water. Today, the evidence is inconclusive: {missing} still open.",
    "We've been holding space for {missing} all day. It's still there. Still holding.",
    "Tomorrow we begin again, together. Tonight, we simply note it: {missing} remaining. In writing. Permanently.",
]
COLORS = {"red": "#ff3b30", "orange": "#ff9500", "green": "#34c759", "blue": "#3478f6"}
# Erfundene Intake-Daten (Dashboard-Spaß, AGENTS.md §7): alles pro ml Wassermenge.
# Mikroplastik bewusst absurd hoch; Kokain/Urinreste natürlich frei erfunden.
INTAKE_PER_ML = {
    "microplastic_particles": (3.0, 4.5, 0),      # Partikel — soll hoch sein
    "calcium_mg": (0.10, 0.14, 1),                # Mineralwasser-Niveau
    "sodium_mg": (0.010, 0.016, 2),
    "fluoride_mg": (0.0006, 0.0010, 3),
    "chlorine_mg": (0.0012, 0.0020, 3),
    "urine_traces_ppm": (0.0002, 0.0005, 3),      # ppm — winzig, aber nicht null
    "cocaine_ug": (0.012, 0.025, 1),              # µg — das Köln-Klischee zahlt sich ein
}


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


# ---------------- HTTP ----------------

def http(url, method="GET", body=None, headers=None, timeout=20):
    import urllib.request
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("User-Agent", BROWSER_UA)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def http_stream(url, timeout=20, total_s=45):
    """GET mit hartem Gesamt-Zeitbudget (Lektion 02.12.: der KSTA-Archivfeed trickelt
    bei Drosselung mit ~11 KB/s — urlopen-Timeouts kappten nur einzelne Recvs, der
    Download lief minutenlang weiter und hing den Tick). Bei Überschreiten: Fehler
    → Quelle wird geskippt (§4: Abruf-Fehler sind unkritisch)."""
    import time as _time
    import urllib.request
    req = urllib.request.Request(url)
    req.add_header("User-Agent", BROWSER_UA)
    end = _time.monotonic() + total_s
    with urllib.request.urlopen(req, timeout=timeout) as r:
        parts = []
        while True:
            if _time.monotonic() > end:
                raise TimeoutError(f"body exceeded {total_s}s total")
            chunk = r.read(65536)
            if not chunk:
                break
            parts.append(chunk)
        return b"".join(parts).decode("utf-8", "replace")


def http_json(url, **kw):
    return json.loads(http(url, **kw))


# ---------------- Quellen (AGENTS.md Abschnitt 4) ----------------

def fetch_pegel(demo, state):
    if demo:
        v = state.get("demo_pegel_v", random.uniform(150, 500))
        v = min(700.0, max(60.0, v + random.uniform(-45, 45)))
        state["demo_pegel_v"] = v
        return {"level_cm": round(v, 1), "source": "demo"}
    try:
        d = http_json("https://infranode.dev/api/v1/cities/koeln/water-level")
        p = d.get("payload") or d["data"]["payload"]
        return {"level_cm": float(p["value"]), "source": "infranode"}
    except Exception:
        d = http_json("https://www.pegelonline.wsv.de/webservices/rest-api/v2/"
                      "stations/K%C3%96LN/W/currentvalue.json")
        return {"level_cm": float(d["value"]), "source": "pegelonline"}


def roll_place():
    lat = lon = 0.0
    for i in range(10):
        lat, lon = random.uniform(-60.0, 70.0), random.uniform(-180.0, 180.0)
        try:
            d = http_json(f"https://nominatim.openstreetmap.org/reverse"
                          f"?format=jsonv2&lat={lat:.4f}&lon={lon:.4f}&zoom=10", timeout=10)
            name = (d.get("display_name") or "")[:80]
            if name:
                return {"name": name, "lat": round(lat, 3), "lon": round(lon, 3)}
        except Exception:
            pass
        time.sleep(1.1)  # Nominatim: max ~1 req/s
    return {"name": "The Middle of Nowhere", "lat": round(lat, 3), "lon": round(lon, 3)}


def fetch_rain(demo, state):
    today = str(datetime.now().date())
    place = state.get("place") or {}
    if demo:
        if place.get("day") != today or place.get("lat") is None:
            name, lat, lon = random.choice(DEMO_PLACES)
            place = {"name": name, "lat": lat, "lon": lon, "day": today}
            state["place"] = place
        return {"rain24_mm": round(random.uniform(0, 45), 1),
                "temp_c": round(random.uniform(-6, 34), 1), "place": place["name"]}
    if place.get("day") != today or place.get("lat") is None:
        place = {**roll_place(), "day": today}
        state["place"] = place
    lat, lon = place["lat"], place["lon"]
    d = http_json(f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                  f"&hourly=precipitation&current=temperature_2m&past_days=1"
                  f"&forecast_days=1&timezone=UTC")
    vals = [mm for mm in d["hourly"]["precipitation"] if mm is not None]
    return {"rain24_mm": round(sum(vals[-24:]), 1),
            "temp_c": d["current"]["temperature_2m"], "place": place["name"]}


def fetch_nestle(demo, state):
    if demo:
        p = state.get("demo_nestle_p", 85.0)
        p *= 1.0 + random.choice([random.uniform(-0.002, 0.002)] * 5
                                 + [random.uniform(-0.008, 0.008)])
        state["demo_nestle_p"] = p
        return {"price": round(p, 2), "source": "demo"}
    try:
        d = http_json("https://query1.finance.yahoo.com/v8/finance/chart/NESN.SW"
                      "?range=1d&interval=5m", timeout=15)
        return {"price": float(d["chart"]["result"][0]["meta"]["regularMarketPrice"]),
                "source": "yahoo"}
    except Exception:
        # Fallback: Google-Finance-Quote (servergerendert, "CHF\xa086.82")
        page = http("https://www.google.com/finance/quote/NESN:SWX", timeout=20)
        m = re.search(r'class="N6SYTe"><span[^>]*><span>CHF(?:\s|\xa0)*([0-9]+(?:[.,][0-9]+)?)<', page) \
            or re.search(r'>CHF(?:\s|\xa0)*([0-9]+(?:[.,][0-9]+)?)<', page)
        if not m:
            raise RuntimeError("kein Preis auf Google-Finance-Seite gefunden")
        return {"price": float(m.group(1).replace(",", ".")), "source": "google-finance"}


def parse_iso(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def fetch_trains(demo, state):
    if demo:
        return {"delayed_arrivals": max(0, int(random.gauss(6, 5))), "source": "demo"}
    secrets = json.loads((ROOT / "secrets.local.json").read_text(encoding="utf-8"))
    body = json.dumps({"stopPlaceOrStation": {"evaNumbers": ["8000207"]},
                       "maxViaStops": 0, "maxEntriesPerTransportType": 25,
                       "languages": ["deu"]}).encode()
    d = http_json("https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1/arrivals",
                  method="POST", body=body,
                  headers={"DB-Api-Key": secrets["db_api_key"],
                           "DB-Client-Id": secrets["db_client_ID"],
                           "Accept": "application/json", "Content-Type": "application/json",
                           "User-Agent": BROWSER_UA})
    n = 0
    for a in d.get("arrivals", []):
        w, p = parse_iso(a.get("time")), parse_iso(a.get("timeSchedule"))
        if w and p and (w - p).total_seconds() / 60.0 >= DELAY_MIN_MINUTES:
            n += 1
    return {"delayed_arrivals": n, "source": "open-boards"}


def fetch_traffic(demo, state):
    if demo:
        cat = random.choice(["free", "free", "slow", "gridlock"])
        return {"category": cat, "source": "demo"}
    secrets = json.loads((ROOT / "secrets.local.json").read_text(encoding="utf-8"))
    d = http_json("https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json"
                  f"?key={secrets['tomtom_key']}&point=50.9541,6.9761")["flowSegmentData"]
    ratio = float(d["currentSpeed"]) / max(1.0, float(d["freeFlowSpeed"]))
    # Dashboard ist englisch → Kategorien englisch (deutsche Aliase bleiben lesbar)
    cat = "free" if ratio >= 0.75 else ("slow" if ratio >= 0.4 else "gridlock")
    return {"category": cat, "ratio": round(ratio, 2), "road": d.get("roadName"),
            "source": "tomtom"}


def parse_rss_items(xml_text):
    root = ET.fromstring(xml_text)
    items = []
    if root.tag.endswith("rss"):
        for it in root.iter("item"):
            link = (it.findtext("link") or "").strip()
            guid = (it.findtext("guid") or link).strip()
            title = (it.findtext("title") or "").strip()
            content = (it.findtext(CONTENT_NS) or it.findtext("description") or "")
            if link or guid:
                items.append((guid, title, content))
    elif root.tag.endswith("{http://www.w3.org/2005/Atom}feed"):
        for e in root:
            if e.tag.endswith("entry"):
                link = title = content = ""
                for c in e:
                    if c.tag.endswith("link"):
                        link = c.get("href", "")
                    elif c.tag.endswith("title"):
                        title = c.text or ""
                    elif c.tag.endswith("content") or c.tag.endswith("summary"):
                        content = c.text or ""
                if link:
                    items.append((link, title.strip(), content))
    return items


def strip_html(page):
    return re.sub(r"\s+", " ", TAGS.sub(" ", SCRIPT.sub(" ", page))).strip()


def fetch_ksta(demo, state):
    if demo:
        if random.random() < 0.08:
            return {"hit": True, "checked": 3, "hit_article": "Demo article about the Rhine water level",
                    "new": 3, "source": "demo"}
        return {"hit": False, "checked": 3, "new": 3, "source": "demo"}
    xml_text = http_stream("https://feed.ksta.de/feed/rss/fulltext.rss",
                           timeout=30, total_s=45)
    items = parse_rss_items(xml_text)
    seen = set(state.get("seen_articles", []))
    if not state.get("ksta_initialized"):
        state["seen_articles"] = [g for g, _, _ in items][-2000:]
        state["ksta_initialized"] = True
        return {"hit": False, "new": 0, "checked": len(items),
                "note": "initial: alle als gesehen markiert", "source": "fulltext.rss"}
    new = [(g, t, c) for g, t, c in items if g not in seen]
    for g, _, _ in new:
        seen.add(g)
    state["seen_articles"] = list(seen)[-2000:]
    hits = [t or g for g, t, c in new if WORD.search(strip_html(c) + " " + t)]
    return {"hit": bool(hits), "new": len(new), "checked": len(new),
            "hit_article": hits[0] if hits else None, "source": "fulltext.rss"}


def fetch_musk(demo, state):
    secrets_path = ROOT / "secrets.local.json"
    url = ""
    if secrets_path.exists():
        url = json.loads(secrets_path.read_text(encoding="utf-8")).get("musk_rss_url", "")
    if demo or not url:
        trigger = random.random() < 0.02  # synthetic fallback (Abschnitt 4.7)
        return {"enabled": True, "trigger": trigger, "synthetic": not demo,
                "latest": "Synthetic: Musk hat geposted" if trigger else None}
    items = parse_rss_items(http(url, timeout=20))
    if not items:
        return {"enabled": True, "trigger": False}
    guid = items[0][0]
    trigger = state.get("last_musk_guid") is not None and guid != state.get("last_musk_guid")
    state["last_musk_guid"] = guid
    return {"enabled": True, "trigger": trigger, "latest": items[0][1][:100]}


# ---------------- Regeln (AGENTS.md Abschnitt 5) ----------------

def budget_ml_of(pegel_cm, rain_mm):
    parts = []
    if pegel_cm is not None:
        parts.append(clamp((pegel_cm - PEGEL_MIN) / (PEGEL_MAX - PEGEL_MIN), 0, 1))
    if rain_mm is not None:
        parts.append(clamp(rain_mm / RAIN_NORM_MM, 0, 1))
    w = sum(parts) / len(parts) if parts else 0.5
    return int(round((BUDGET_MIN_L + (BUDGET_MAX_L - BUDGET_MIN_L) * w) * 1000))


def shot_duration_s(delta_pct):
    d = abs(delta_pct)
    if d <= NESTLE_TRIGGER_PCT:
        return SHOT_MIN_S
    return round(SHOT_MIN_S + (SHOT_MAX_S - SHOT_MIN_S)
                 * clamp((d - NESTLE_TRIGGER_PCT) / (NESTLE_NORM_PCT - NESTLE_TRIGGER_PCT), 0, 1), 2)


def interval_min_of(delayed):
    if delayed is None:
        return (INTERVAL_MIN_MIN + INTERVAL_MAX_MIN) / 2
    t = clamp(delayed / DELAY_NORM_COUNT, 0, 1)
    return round(INTERVAL_MIN_MIN + (INTERVAL_MAX_MIN - INTERVAL_MIN_MIN) * t, 2)


def duty_of(category):
    return {"gridlock": 0.4, "stau": 0.4, "slow": 0.7, "stockend": 0.7,
            "free": 1.0, "frei": 1.0}.get(category, DEFAULT_DUTY)


def color_of(temp_c):
    if temp_c is None:
        return {"name": "unknown", "hex": "#8e8e93"}
    name = "red" if temp_c >= 30 else "orange" if temp_c >= 20 else "green" if temp_c >= 10 else "blue"
    return {"name": name, "hex": COLORS[name]}


def intake_of(consumed_ml):
    """Erfundene Aufnahmewerte, an die ausgegebene Wassermenge gekoppelt (AGENTS.md §7)."""
    out = {}
    for key, (lo, hi, digits) in INTAKE_PER_ML.items():
        val = consumed_ml * random.uniform(lo, hi)
        out[key] = round(val) if digits == 0 else round(val, digits)
    return out


def est_ml(duration_s, duty):
    return round(FLOW_L_PER_MIN * (duration_s / 60.0) * max(0.2, duty) * 1000)


def fire_pump(ms, duty):
    """Shot über die Serial-CLI; True bei DONE."""
    cmd = [str(ROOT / ".venv" / "bin" / "python"), str(TOOLS / "pump.py"),
           "PUMP", str(ms), str(duty)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=ms / 1000 + 40)
        ok = r.returncode == 0 and "DONE" in r.stdout
        if not ok:
            # stderr: --collect muss stdout-rein-JSON bleiben (Snapshot für consult.py)
            print(f"[PUMP ERROR] exit={r.returncode}: {r.stdout.strip()} {r.stderr.strip()}",
                  file=sys.stderr)
        return ok
    except Exception as exc:
        print(f"[PUMP ERROR] {exc}", file=sys.stderr)
        return False


# ---------------- State / Log / Status ----------------

def load_state():
    if STATE_F.exists():
        return json.loads(STATE_F.read_text(encoding="utf-8"))
    return {"day": None, "budget_ml": 0, "consumed_ml": 0, "exhausted": False,
            "yhtdn_count": 0, "yhtdn_by_source": {"ksta": 0, "musk": 0},
            "last_yhtdn": None, "next_shot_at": None, "nestle_ref": None,
            "interval_min": interval_min_of(None), "shot_duration_s": SHOT_MIN_S,
            "duty": DEFAULT_DUTY, "inputs": {"pegel_cm": None, "rain24_mm": None,
            "temp_c": None, "place": None, "nestle_price": None, "nestle_delta_pct": None,
            "delayed_arrivals": None, "traffic_category": None},
            "place": None, "seen_articles": [], "last_musk_guid": None,
            "budget_locked": False, "ksta_initialized": False,
            "last_shot": None, "pump": {"running": False}}


def log(kind, **data):
    DATA.mkdir(exist_ok=True)
    entry = {"real_ts": datetime.now().isoformat(timespec="seconds"), "kind": kind}
    entry.update(data)
    with LOG_F.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def parse_args():
    p = argparse.ArgumentParser(description="DrinkMoreWaterinator tick (AGENTS.md sections 4/5/11)")
    p.add_argument("--demo", action="store_true", help="Demo mode: synthetic data, pump mocked")
    p.add_argument("--collect", action="store_true",
                   help="Agent mode: data + YHTDN only, no rule engine; snapshot JSON on stdout")
    p.add_argument("--record-shot", nargs="+", dest="record_shot",
                   help="<ms> <duty_percent> <trigger> [--next-consult-min N] [reason...] — agent shot (clamped)")
    p.add_argument("--record-decision", nargs="+", dest="record_decision",
                   help="[reason...] — nothing flows; schedules the next consultation")
    p.add_argument("--next-consult-min", type=float, default=None, dest="next_consult_min")
    p.add_argument("--agent-unavailable", nargs="+", dest="agent_unavailable",
                   help="[reason...] — log agent outage (no water until the next consultation)")
    return p.parse_args()


def main():
    args = parse_args()
    demo = args.demo
    if args.record_shot:
        return record_shot(demo, args.record_shot)
    if args.record_decision is not None:
        return record_decision(demo, args.record_decision, args.next_consult_min)
    if args.agent_unavailable is not None:
        return agent_unavailable(demo, args.agent_unavailable)
    now = datetime.now()
    state = load_state()
    DATA.mkdir(exist_ok=True)
    secrets_exists = (ROOT / "secrets.local.json").exists()
    pres = pres_config()
    prev_collectors = {}
    if pres:
        try:
            prev_collectors = json.loads(
                STATUS_F.read_text(encoding="utf-8")).get("collectors", {})
        except Exception:
            prev_collectors = {}
        if not state.get("pres_beats"):
            state["pres_beats"] = plan_beats(pres, now)
            log("pres_beats_planned", beats=[b["at"] for b in state["pres_beats"]])

    collectors, values = {}, {}
    for name, fn in [("pegel", fetch_pegel), ("rain", fetch_rain), ("nestle", fetch_nestle),
                     ("trains", fetch_trains), ("traffic", fetch_traffic),
                     ("ksta", fetch_ksta), ("musk", fetch_musk)]:
        if pres:
            # §12.2: Quelle nur abrufen, wenn ihr Intervall abgelaufen ist — sonst den
            # letzten Stand (Collectors aus status.json) unverändert weiterzeigen.
            last = state.get("last_polls", {}).get(name)
            if last and (now - datetime.fromisoformat(last)).total_seconds() \
                    < pres["source_interval_s"].get(name, 15):
                collectors[name] = prev_collectors.get(name) or {
                    "last_poll": last, "value": None, "error": None, "synthetic": False}
                values[name] = None
                continue
        meta = {"last_poll": now.isoformat(timespec="seconds"), "value": None,
                "error": None, "synthetic": False}
        try:
            v = fn(demo, state)
            if isinstance(v, dict):
                v.setdefault("source", "demo" if demo else "live")
                if v.get("synthetic"):
                    meta["synthetic"] = True
                    log("synthetic_fallback", source=name)
            values[name] = v
            meta["value"] = v
        except Exception as exc:
            meta["error"] = f"{type(exc).__name__}: {exc}"
            values[name] = None
            print(f"[{name}] Abruf fehlgeschlagen: {meta['error']}", file=sys.stderr)
        collectors[name] = meta
        state.setdefault("last_polls", {})[name] = now.isoformat(timespec="seconds")

    # ---- Tageswechsel ----
    today = now.date()
    if state["day"] != str(today):
        state.update(day=str(today), consumed_ml=0, exhausted=False, budget_locked=False)
        state["nestle_ref"] = None
        log("new_day", budget_ml=state["budget_ml"])

    # ---- Inputs ----
    i = state["inputs"]
    if values["pegel"]:
        i["pegel_cm"] = values["pegel"]["level_cm"]
    if values["rain"]:
        i["rain24_mm"], i["temp_c"], i["place"] = (values["rain"]["rain24_mm"],
                                                   values["rain"]["temp_c"],
                                                   values["rain"]["place"])
    if values["trains"]:
        i["delayed_arrivals"] = values["trains"]["delayed_arrivals"]
        state["interval_min"] = interval_min_of(i["delayed_arrivals"])
    if values["traffic"]:
        i["traffic_category"] = values["traffic"]["category"]
    if pres:
        state["duty"] = 1.0    # §12.2: Präsentation schießt immer 100 % (Beschluss Till 03.12.)
    elif values["traffic"]:
        state["duty"] = duty_of(i["traffic_category"])

    # ---- Budget (Regel 1) — im Präsentationsmodus gewürfelt, pro Show fix (§12.2) ----
    if pres:
        target = state.get("pres_budget_target")
        if not target:
            lo, hi = pres.get("budget_range_ml", [1350, 1650])
            target = int(random.uniform(lo, hi))   # weirdly precise, z. B. 1473 ml
            state["pres_budget_target"] = target
            log("pres_budget", budget_ml=target)
        state["budget_ml"] = target
        state["budget_locked"] = True
    elif not state["budget_locked"] and i["pegel_cm"] is not None and i["rain24_mm"] is not None:
        state["budget_ml"] = budget_ml_of(i["pegel_cm"], i["rain24_mm"])
        state["budget_locked"] = True
        log("budget_fixed", budget_ml=state["budget_ml"], pegel_cm=i["pegel_cm"],
            rain24_mm=i["rain24_mm"])

    # ---- Nestlé (Regel 3) ----
    if values["nestle"]:
        price = values["nestle"]["price"]
        i["nestle_price"] = price
        if state["nestle_ref"] is None:
            state["nestle_ref"] = price
            i["nestle_delta_pct"] = 0.0
        else:
            delta = (price - state["nestle_ref"]) / state["nestle_ref"] * 100.0
            i["nestle_delta_pct"] = round(delta, 3)
            if abs(delta) >= NESTLE_TRIGGER_PCT:
                state["shot_duration_s"] = shot_duration_s(delta)
                state["nestle_ref"] = price
                log("nestle_trigger", delta_pct=round(delta, 3),
                    duration_s=state["shot_duration_s"])

    # ---- Finale-Garantie (§12.6): Rest-Budget wird in den letzten 2 Minuten ausgepumpt ----
    if pres and not state.get("pres_finale_done"):
        if not state.get("pres_started_at"):
            state["pres_started_at"] = now.isoformat(timespec="seconds")
        t0 = datetime.fromisoformat(state["pres_started_at"])
        show_end = t0 + timedelta_min(float(pres.get("show_minutes", 15)))
        remaining = state["budget_ml"] - state["consumed_ml"]
        if now >= show_end - timedelta_min(int(pres.get("finale_window_s", 120)) / 60.0) \
                and remaining > 0:
            duty = state["duty"]
            duty_pct = round(duty * 100)
            for _ in range(8):        # Sicherheitskappe; real 1–3 Shots
                rem = state["budget_ml"] - state["consumed_ml"]
                if rem <= 0:
                    break
                # ms = ml·1000/(20·duty); Cap 10 000 ms = harte Schiene §11.2
                ms = int(clamp(rem * 50.0 / max(0.2, duty), SHOT_MIN_MS, SHOT_MAX_MS))
                if demo or fire_pump(ms, duty_pct):
                    dur = ms / 1000.0
                    ml = est_ml(dur, duty)
                    state["consumed_ml"] += ml
                    state["last_shot"] = {"trigger": "pres-finale", "duration_s": dur,
                                          "duty": duty, "ml": ml,
                                          "at": now.isoformat(timespec="seconds")}
                    log("shot", trigger="pres-finale", duration_s=dur, duty=duty, ml=ml,
                        consumed_ml=state["consumed_ml"], source="finale")
                else:
                    log("shot_skipped_pump_busy", trigger="pres-finale")
                    break
            state["pres_finale_done"] = True
            log("pres_finale_complete", consumed_ml=state["consumed_ml"],
                budget_ml=state["budget_ml"])

    # ---- YHTDN (Regel 2) — zuerst die geplanten Präsentations-Beats (§12.3) ----
    yhtdn_sources = []
    for beat in state.get("pres_beats", []):
        if not beat.get("fired") and now >= datetime.fromisoformat(beat["at"]):
            beat["fired"] = True
            title = ("Synthetic: KSTA article about water" if beat["source"] == "ksta"
                     else "Synthetic: Musk posted")
            yhtdn_sources.append(f"{beat['source']}: {title}")
            log("forced_yhtdn", source=beat["source"], scheduled=beat["at"])
    if values["ksta"] and values["ksta"].get("hit"):
        yhtdn_sources.append(f"ksta: {values['ksta'].get('hit_article', 'KSTA')}")
    if values["musk"] and values["musk"].get("trigger"):
        yhtdn_sources.append(f"musk: {values['musk'].get('latest', 'X-Post')}")
    for src in yhtdn_sources:
        origin = src.split(":", 1)[0]     # "ksta" | "musk" — Widget-Split (§7)
        if state["exhausted"]:
            log("yhtdn_denied", source=src)
            continue
        if demo or fire_pump(YHTDN_MS, round(state["duty"] * 100)):
            ml = est_ml(YHTDN_S, state["duty"])
            state["consumed_ml"] += ml
            state["yhtdn_count"] += 1
            by_src = state.setdefault("yhtdn_by_source", {})
            by_src[origin] = by_src.get(origin, 0) + 1
            state["last_yhtdn"] = {"source": origin,
                                   "at": now.isoformat(timespec="seconds")}
            state["last_shot"] = {"trigger": "you-have-to-drink-now", "duration_s": YHTDN_S,
                                  "duty": state["duty"], "ml": ml,
                                  "at": now.isoformat(timespec="seconds")}
            log("shot", trigger="you-have-to-drink-now", duration_s=YHTDN_S,
                duty=state["duty"], ml=ml, consumed_ml=state["consumed_ml"], source=src)
        else:
            log("shot_skipped_pump_busy", trigger="you-have-to-drink-now")

    # ---- Agent-Modus: Daten-Tick endet hier — kein Regelbetrieb im Code (§11.1) ----
    if args.collect:
        finish_collect(demo, now, state, collectors, values)
        return

    # ---- Regelbetrieb ----
    if state["next_shot_at"] is None:
        state["next_shot_at"] = (now + timedelta_min(state["interval_min"])).isoformat(timespec="seconds")
    next_shot = datetime.fromisoformat(state["next_shot_at"])
    if not state["exhausted"] and now >= next_shot:
        dur = state["shot_duration_s"]
        if demo or fire_pump(int(dur * 1000), round(state["duty"] * 100)):
            ml = est_ml(dur, state["duty"])
            state["consumed_ml"] += ml
            state["last_shot"] = {"trigger": "regular", "duration_s": dur,
                                  "duty": state["duty"], "ml": ml,
                                  "at": now.isoformat(timespec="seconds")}
            log("shot", trigger="regular", duration_s=dur, duty=state["duty"],
                ml=ml, consumed_ml=state["consumed_ml"], source="regular")
        else:
            log("shot_skipped_pump_busy", trigger="regular")
        state["next_shot_at"] = (now + timedelta_min(state["interval_min"])).isoformat(timespec="seconds")

    # ---- Feierabend / Coach-Banner (Regel 7/7b, Persona statt Beleidigung) ----
    if state["consumed_ml"] >= state["budget_ml"]:
        state["exhausted"] = True
    insult_active, insult_text = insult_block(state, now)

    # ---- Status schreiben (Formel-Modus) ----
    status = build_status(state, now, demo, collectors, "formel",
                          insult_active, insult_text, agent_status_block(state, now))
    STATUS_F.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    STATE_F.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Tick done: {sum(1 for c in collectors.values() if not c['error'])}/7 sources ok, "
          f"budget {state['budget_ml']} ml, consumed {state['consumed_ml']} ml")


# ---------------- Agent-Entscheidungsmodus (AGENTS.md Abschnitt 11) ----------------

def agent_status_block(state, now):
    nca = state.get("next_consult_at")
    secs = 0.0
    if nca:
        try:
            secs = max(0.0, round((datetime.fromisoformat(nca) - now).total_seconds(), 1))
        except ValueError:
            secs = 0.0
    return {"available": bool(state.get("agent_available", True)),
            "next_consult_in_s": secs,
            "next_consult_at": nca,
            "last_decision": state.get("last_decision")}


def build_status(state, now, demo, collectors, mode, insult_active, insult_text, agent):
    remaining = max(0, state["budget_ml"] - state["consumed_ml"])
    nxt = (datetime.fromisoformat(state["next_shot_at"]) - now).total_seconds() \
        if state["next_shot_at"] else None
    next_shot_in_s = round(nxt, 1) if (mode != "agent" and nxt is not None and nxt > 0) else 0
    return {
        "now": now.isoformat(timespec="seconds"), "day": state["day"], "demo": demo,
        "mode": mode,
        "budget_ml": state["budget_ml"], "consumed_ml": state["consumed_ml"],
        "remaining_ml": remaining,
        "progress_pct": round(100 * state["consumed_ml"] / state["budget_ml"], 1) if state["budget_ml"] else 0,
        "exhausted": state["exhausted"], "insult_active": insult_active,
        "insult_text": insult_text, "yhtdn_count": state["yhtdn_count"],
        "ksta_count": (state.get("yhtdn_by_source") or {}).get("ksta", 0),
        "musk_count": (state.get("yhtdn_by_source") or {}).get("musk", 0),
        "last_yhtdn": state.get("last_yhtdn"),
        "next_shot_in_s": next_shot_in_s,
        "interval_min": state["interval_min"],
        "shot_duration_s": state["shot_duration_s"],
        "duty_pct": round(state["duty"] * 100),
        "inputs": state["inputs"],
        "pump": {"running": False},
        "last_shot": state["last_shot"],
        "color": color_of(state["inputs"]["temp_c"]),
        "intake": intake_of(state["consumed_ml"]),
        "collectors": collectors,
        "agent": agent,
    }


def save_state(state):
    STATE_F.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def insult_block(state, now):
    """Regel 7b: (banner_active, banner_text) — vom Tick und von rebuild_status genutzt."""
    if state["exhausted"] or now.hour < 23 or state["consumed_ml"] >= state["budget_ml"] * 0.999:
        return False, ""
    missing = max(0, state["budget_ml"] - state["consumed_ml"]) / 1000.0
    text = random.choice(BANNERS).format(
        missing=f"{missing:.2f} L", budget=f"{state['budget_ml'] / 1000:.2f} L")
    return True, text


def rebuild_status(state, now, mode="agent"):
    """Record-Befehle: status.json KOMPLETT neu bauen statt Teil-Patch — Collectors/Demo
    aus dem letzten Stand übernommen, alles andere frisch (intake, progress, Banner,
    Agent-Block mit next_consult_in_s). Fix für hängengebliebenen Countdown nach Shots."""
    try:
        old = json.loads(STATUS_F.read_text(encoding="utf-8")) if STATUS_F.exists() else {}
    except Exception:
        old = {}
    active, text = insult_block(state, now)
    status = build_status(state, now, bool(old.get("demo")), old.get("collectors") or {},
                          mode, active, text, agent_status_block(state, now))
    STATUS_F.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")


def finish_collect(demo, now, state, collectors, values):
    """Agent-Modus (§11.1): Status schreiben + Momentaufnahme als JSON auf stdout."""
    if state["consumed_ml"] >= state["budget_ml"]:
        state["exhausted"] = True
    state.setdefault("agent_available", True)
    status = build_status(state, now, demo, collectors, "agent", False, "",
                          agent_status_block(state, now))
    STATUS_F.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    save_state(state)
    yhtdn = []
    ksta_v = values.get("ksta") or {}
    if ksta_v.get("hit"):
        yhtdn.append("ksta: " + str(ksta_v.get("hit_article") or "KSTA hit"))
    musk_v = values.get("musk") or {}
    if musk_v.get("trigger"):
        yhtdn.append("musk: " + str(musk_v.get("latest") or "X-Post"))
    snapshot = {
        "what": "Snapshot for the agent consultation (AGENTS.md §11.1)",
        "now": status["now"], "day": status["day"], "time": now.strftime("%H:%M"),
        "demo": demo,
        "budget_ml": state["budget_ml"], "consumed_ml": state["consumed_ml"],
        "remaining_ml": status["remaining_ml"], "exhausted": state["exhausted"],
        "yhtdn_today": state["yhtdn_count"], "yhtdn_this_tick": yhtdn,
        "formula_suggestions": {
            "interval_min": state["interval_min"],
            "shot_duration_s": state["shot_duration_s"],
            "duty_pct": round(state["duty"] * 100)},
        "inputs": state["inputs"],
        "place": state["place"],
        "sources": {k: ({"error": c["error"]} if c["error"] else {"value": c["value"]})
                    for k, c in collectors.items()},
        "last_decision": state.get("last_decision"),
    }
    print(json.dumps(snapshot, ensure_ascii=False))


def cap_words(text, n=20):
    """Agent-Begründungen hart auf n Wörter kappen (Beschluss Till 03.12.2026)."""
    words = text.split()
    return " ".join(words[:n]) + ("…" if len(words) > n else "")


def record_shot(demo, parts):
    """§11.3: --record-shot <ms> <duty%> <trigger> [--next-consult-min N] [reason...] —
    Agent-Shot, geclampt; plant selbst die nächste Konsultation (default: Bahn-Intervall)."""
    parts = list(parts)
    next_min = None
    if "--next-consult-min" in parts:
        i = parts.index("--next-consult-min")
        next_min = float(parts[i + 1])
        del parts[i:i + 2]
    if len(parts) < 3:
        print("Usage: --record-shot <ms> <duty_percent> <trigger> "
              "[--next-consult-min N] [reason...]", file=sys.stderr)
        return 2
    ms = int(float(parts[0]))
    duty_pct = float(parts[1])
    trigger = parts[2]
    reason = " ".join(parts[3:]).strip() or "-"
    now = datetime.now()
    state = load_state()
    ms = int(clamp(ms, SHOT_MIN_MS, SHOT_MAX_MS))            # harte Schiene §11.2
    duty_pct = clamp(duty_pct, DUTY_MIN_PCT, DUTY_MAX_PCT)   # harte Schiene §11.2
    if pres_config():
        duty_pct = 100.0         # §12.2: Präsentationsmodus schießt immer voll (Till 03.12.)
    duty = duty_pct / 100.0
    reason = cap_words(reason)
    if state["day"] != str(now.date()):
        state.update(day=str(now.date()), consumed_ml=0, exhausted=False, budget_locked=False)
    if next_min is None:
        pres = pres_config()
        if pres:   # §12.2: Präsentationstakt 1,0–1,25 min
            next_min = random.uniform(pres["consult_min_min"], pres["consult_min_max"])
        else:
            next_min = state["interval_min"]      # §11.1-Default: Bahn-Intervall (3–10 min)
    next_min = clamp(next_min, 1.0, 240.0)
    state["next_consult_at"] = (now + timedelta_min(next_min)).isoformat(timespec="seconds")
    action, ml = "shot", None
    if state["consumed_ml"] >= state["budget_ml"]:
        action = "shot_denied_budget"        # harte Schiene §11.2
    elif demo or fire_pump(ms, round(duty_pct)):
        dur = ms / 1000.0
        ml = est_ml(dur, duty)
        state["consumed_ml"] += ml
        state["last_shot"] = {"trigger": f"agent:{trigger}", "duration_s": dur,
                              "duty": duty, "ml": ml,
                              "at": now.isoformat(timespec="seconds")}
        log("shot", trigger=f"agent:{trigger}", duration_s=dur, duty=duty, ml=ml,
            consumed_ml=state["consumed_ml"], source="agent")
    else:
        action = "shot_pump_error"           # kein Retry (§1.4)
    state["last_decision"] = {"action": action, "text": reason,
                              "at": now.isoformat(timespec="seconds")}
    log("agent_decision", action=action, ms=ms, duty_pct=round(duty_pct), trigger=trigger,
        reason=reason, ml=ml, next_consult_min=round(next_min, 1))
    if state["consumed_ml"] >= state["budget_ml"]:
        state["exhausted"] = True
    save_state(state)
    rebuild_status(state, now)
    print(f"Agent shot: {action} — {ms} ms @ {round(duty_pct)} % — {reason}")
    return 0


def record_decision(demo, parts, next_consult_min):
    """§11.3: --record-decision [reason...] [--next-consult-min N] — nichts fließt."""
    reason = " ".join(parts).strip() or "-"
    reason = cap_words(reason)
    now = datetime.now()
    state = load_state()
    minutes = next_consult_min
    if minutes is None:
        pres = pres_config()
        if pres:   # §12.2: Präsentationstakt 1,0–1,25 min
            minutes = random.uniform(pres["consult_min_min"], pres["consult_min_max"])
        else:
            minutes = interval_min_of(state["inputs"].get("delayed_arrivals"))
    minutes = clamp(minutes, 1.0, 240.0)
    state["next_consult_at"] = (now + timedelta_min(minutes)).isoformat(timespec="seconds")
    state["agent_available"] = True
    state["last_decision"] = {"action": "wait", "text": reason,
                              "at": now.isoformat(timespec="seconds")}
    log("agent_decision", action="wait", reason=reason,
        next_consult_min=round(minutes, 1))
    save_state(state)
    rebuild_status(state, now)
    print(f"Agent decision: nothing flows ({reason}) — next consultation "
          f"in {round(minutes)} min")
    return 0


def agent_unavailable(demo, parts):
    """§11.4: Ausfall loggen; kein Wasser bis zur nächsten Konsultation (1 Versuch, kein Retry)."""
    reason = " ".join(parts).strip() or "unknown"
    now = datetime.now()
    state = load_state()
    pres = pres_config()
    if pres:   # §12.2: auch der Ausfall-Fallback folgt dem Präsentationstakt
        minutes = random.uniform(pres["consult_min_min"], pres["consult_min_max"])
    else:
        minutes = random.uniform(INTERVAL_MIN_MIN, INTERVAL_MAX_MIN)
    state["agent_available"] = False
    state["next_consult_at"] = (now + timedelta_min(minutes)).isoformat(timespec="seconds")
    log("agent_unavailable", reason=reason, retry_in_min=round(minutes, 1))
    save_state(state)
    rebuild_status(state, now)
    print(f"Agent absent ({reason}) — next attempt in {round(minutes)} min")
    return 0


def timedelta_min(m):
    from datetime import timedelta
    return timedelta(minutes=m)


if __name__ == "__main__":
    sys.exit(main())
