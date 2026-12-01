#!/usr/bin/env python3
"""collect.py — ein Tick des DrinkMoreWaterinator.

Holt alle 7 Datenquellen (AGENTS.md Abschnitt 4), wendet die Interpretations-
regeln (Abschnitt 5) an, feuert fällige Shots über die Serial-CLI (Abschnitt 3)
und schreibt data/state.json, dashboard/status.json und data/log.jsonl
(Abschnitt 6/7). Der Cron-Job ruft dieses Skript alle 3 Minuten auf.

Usage: .venv/bin/python tools/collect.py [--demo]
"""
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
DEMO_PLACES = [("Kyoto, Japan", 35.01, 135.77), ("Reykjavik, Island", 64.14, -21.94),
               ("Windhoek, Namibia", -22.56, 17.08), ("Manaus, Brasilien", -3.12, -60.02),
               ("Longyearbyen, Spitzbergen", 78.22, 15.65), ("Perth, Australien", -31.95, 115.86)]
INSULTS = [
    "Du hast heute {missing} von {budget} Litern verpasst. Der Rhein wäre enttäuscht von dir.",
    "{missing} Liter bleiben ungetrunken. Musk hat heute mehr gepostet als du getrunken hast.",
    "Dein Wasserstand heute: peinlich. {missing} Liter TRINKWASSER habe ich für dich verschwendet.",
    "Die Bahn war heute verspätet, aber du bist der eigentliche Hauptbahnhof: {missing} Liter fehlen.",
    "Ich pumpe hier fleißig und du trinkst wie ein Kaktus. {missing} Liter Restschuld.",
    "Fazit des Tages: {missing} Liter zu wenig. Nestlé würde sagen: Umsatzverlust.",
    "Offiziell beleidigt. {missing} Liter ungeachtet. Der Regen am Zufallsort war für NICHTS.",
]
COLORS = {"rot": "#ff3b30", "orange": "#ff9500", "grün": "#34c759", "blau": "#3478f6"}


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
    return {"name": "Mitten im Nirgendwo", "lat": round(lat, 3), "lon": round(lon, 3)}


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
        cat = random.choice(["frei", "frei", "stockend", "stau"])
        return {"category": cat, "source": "demo"}
    secrets = json.loads((ROOT / "secrets.local.json").read_text(encoding="utf-8"))
    d = http_json("https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json"
                  f"?key={secrets['tomtom_key']}&point=50.9541,6.9761")["flowSegmentData"]
    ratio = float(d["currentSpeed"]) / max(1.0, float(d["freeFlowSpeed"]))
    cat = "frei" if ratio >= 0.75 else ("stockend" if ratio >= 0.4 else "stau")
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
            return {"hit": True, "checked": 3, "hit_article": "Demo-Artikel über den Rhein-Wasserstand",
                    "new": 3, "source": "demo"}
        return {"hit": False, "checked": 3, "new": 3, "source": "demo"}
    xml_text = http("https://feed.ksta.de/feed/rss/fulltext.rss", timeout=60)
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
    return {"stau": 0.4, "stockend": 0.7, "frei": 1.0}.get(category, DEFAULT_DUTY)


def color_of(temp_c):
    if temp_c is None:
        return {"name": "unbekannt", "hex": "#8e8e93"}
    name = "rot" if temp_c >= 30 else "orange" if temp_c >= 20 else "grün" if temp_c >= 10 else "blau"
    return {"name": name, "hex": COLORS[name]}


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
            print(f"[PUMP-FEHLER] exit={r.returncode}: {r.stdout.strip()} {r.stderr.strip()}")
        return ok
    except Exception as exc:
        print(f"[PUMP-FEHLER] {exc}")
        return False


# ---------------- State / Log / Status ----------------

def load_state():
    if STATE_F.exists():
        return json.loads(STATE_F.read_text(encoding="utf-8"))
    return {"day": None, "budget_ml": 0, "consumed_ml": 0, "exhausted": False,
            "yhtdn_count": 0, "next_shot_at": None, "nestle_ref": None,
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


def main():
    demo = "--demo" in sys.argv
    now = datetime.now()
    state = load_state()
    DATA.mkdir(exist_ok=True)
    secrets_exists = (ROOT / "secrets.local.json").exists()

    collectors, values = {}, {}
    for name, fn in [("pegel", fetch_pegel), ("rain", fetch_rain), ("nestle", fetch_nestle),
                     ("trains", fetch_trains), ("traffic", fetch_traffic),
                     ("ksta", fetch_ksta), ("musk", fetch_musk)]:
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
            print(f"[{name}] Abruf fehlgeschlagen: {meta['error']}")
        collectors[name] = meta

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
        state["duty"] = duty_of(i["traffic_category"])

    # ---- Budget (Regel 1) ----
    if not state["budget_locked"] and i["pegel_cm"] is not None and i["rain24_mm"] is not None:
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

    # ---- YHTDN (Regel 2) ----
    yhtdn_sources = []
    if values["ksta"] and values["ksta"].get("hit"):
        yhtdn_sources.append(f"ksta: {values['ksta'].get('hit_article', 'KSTA')}")
    if values["musk"] and values["musk"].get("trigger"):
        yhtdn_sources.append(f"musk: {values['musk'].get('latest', 'X-Post')}")
    for src in yhtdn_sources:
        if state["exhausted"]:
            log("yhtdn_denied", source=src)
            continue
        if demo or fire_pump(YHTDN_MS, round(state["duty"] * 100)):
            ml = est_ml(YHTDN_S, state["duty"])
            state["consumed_ml"] += ml
            state["yhtdn_count"] += 1
            state["last_shot"] = {"trigger": "you-have-to-drink-now", "duration_s": YHTDN_S,
                                  "duty": state["duty"], "ml": ml,
                                  "at": now.isoformat(timespec="seconds")}
            state["next_shot_at"] = (now + timedelta_min(state["interval_min"])).isoformat(timespec="seconds")
            log("shot", trigger="you-have-to-drink-now", duration_s=YHTDN_S,
                duty=state["duty"], ml=ml, consumed_ml=state["consumed_ml"], source=src)
        else:
            log("shot_skipped_pump_busy", trigger="you-have-to-drink-now")

    # ---- Regelbetrieb ----
    if state["next_shot_at"] is None:
        state["next_shot_at"] = (now + timedelta_min(state["interval_min"])).isoformat(timespec="seconds")
    next_shot = datetime.fromisoformat(state["next_shot_at"])
    if not state["exhausted"] and now >= next_shot:
        dur = state["shot_duration_s"]
        if demo or fire_pump(int(dur * 1000), round(state["duty"] * 100)):
            ml = est_ml(dur, state["duty"])
            state["consumed_ml"] += ml
            state["last_shot"] = {"trigger": "regelbetrieb", "duration_s": dur,
                                  "duty": state["duty"], "ml": ml,
                                  "at": now.isoformat(timespec="seconds")}
            log("shot", trigger="regelbetrieb", duration_s=dur, duty=state["duty"],
                ml=ml, consumed_ml=state["consumed_ml"], source="regelbetrieb")
        else:
            log("shot_skipped_pump_busy", trigger="regelbetrieb")
        state["next_shot_at"] = (now + timedelta_min(state["interval_min"])).isoformat(timespec="seconds")

    # ---- Feierabend / Beleidigung (Regel 7/7b) ----
    if state["consumed_ml"] >= state["budget_ml"]:
        state["exhausted"] = True
    insult_active = (not state["exhausted"] and now.hour >= 23
                     and state["consumed_ml"] < state["budget_ml"] * 0.999)
    insult_text = ""
    if insult_active:
        missing = max(0, state["budget_ml"] - state["consumed_ml"]) / 1000.0
        insult_text = random.choice(INSULTS).format(
            missing=f"{missing:.2f} L", budget=f"{state['budget_ml'] / 1000:.2f} L")

    # ---- Status schreiben ----
    remaining = max(0, state["budget_ml"] - state["consumed_ml"])
    nxt = (datetime.fromisoformat(state["next_shot_at"]) - now).total_seconds() \
        if state["next_shot_at"] else None
    status = {
        "now": now.isoformat(timespec="seconds"), "day": state["day"], "demo": demo,
        "budget_ml": state["budget_ml"], "consumed_ml": state["consumed_ml"],
        "remaining_ml": remaining,
        "progress_pct": round(100 * state["consumed_ml"] / state["budget_ml"], 1) if state["budget_ml"] else 0,
        "exhausted": state["exhausted"], "insult_active": insult_active,
        "insult_text": insult_text, "yhtdn_count": state["yhtdn_count"],
        "next_shot_in_s": round(nxt, 1) if nxt is not None and nxt > 0 else 0,
        "interval_min": state["interval_min"],
        "shot_duration_s": state["shot_duration_s"],
        "duty_pct": round(state["duty"] * 100),
        "inputs": i,
        "pump": {"running": False},
        "last_shot": state["last_shot"],
        "color": color_of(i["temp_c"]),
        "collectors": collectors,
    }
    STATUS_F.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    STATE_F.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Tick fertig: {sum(1 for c in collectors.values() if not c['error'])}/7 Quellen ok, "
          f"Budget {state['budget_ml']} ml, verbraucht {state['consumed_ml']} ml")


def timedelta_min(m):
    from datetime import timedelta
    return timedelta(minutes=m)


if __name__ == "__main__":
    main()
