"""Mini-Event-Log (JSONL) fuer Shots und besondere Ereignisse."""
import json
import os
from datetime import datetime

LOGFILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "log.jsonl")


def append(kind: str, virtual_ts=None, **data):
    os.makedirs(os.path.dirname(LOGFILE), exist_ok=True)
    entry = {"real_ts": datetime.now().isoformat(timespec="seconds"),
             "virtual_ts": virtual_ts.isoformat(timespec="seconds") if virtual_ts else None,
             "kind": kind}
    entry.update(data)
    with open(LOGFILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
