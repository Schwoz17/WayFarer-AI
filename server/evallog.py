"""Append every alert, instruction and measurement to tests/eval_log.csv.

One row per event: wall-clock ISO time, unix time, kind, text, JSON extras.
Used afterwards to fill in the evaluation table in SPEC.md.
"""
from __future__ import annotations

import csv
import json
import threading
import time
from datetime import datetime
from pathlib import Path

from . import config

HEADER = ["iso_time", "t", "session", "event", "text", "extra"]
_lock = threading.Lock()


def log_event(event: str, text: str = "", session: str = "", path: Path | None = None, **extra) -> None:
    """event: alert | guide | answer | user | heard | latency | observation | trip | error"""
    if not config.LOG_EVENTS:
        return
    path = Path(path or config.EVAL_LOG)
    now = time.time()
    row = [datetime.fromtimestamp(now).isoformat(timespec="milliseconds"), f"{now:.3f}",
           session, event, text, json.dumps(extra, ensure_ascii=False, default=str) if extra else ""]
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists() or path.stat().st_size == 0
        with path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(HEADER)
            w.writerow(row)


if __name__ == "__main__":
    import tempfile
    p = Path(tempfile.gettempdir()) / "wayfarer_eval_demo.csv"
    log_event("alert", "Person approaching, left", session="demo", path=p, urgency=2)
    log_event("guide", "Stairs ahead, slightly left", session="demo", path=p)
    print(p.read_text(encoding="utf-8"))
