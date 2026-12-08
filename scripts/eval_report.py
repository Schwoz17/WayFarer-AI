"""Summarise tests/eval_log.csv (automatic event log) and tests/eval_trials.csv (one row
per test trial you fill in by hand) into the numbers for the SPEC.md evaluation table.

    python scripts/eval_report.py
    python scripts/eval_report.py --since 2026-12-10T14:00 --session a1b2c3

eval_trials.csv columns: test,trial,date,building,target,result,value,spotter_interventions,notes
  test   = room_finding | hazard_recall | sign_reading | return_trip | ...
  result = pass | fail (for hazard_recall: announced | missed; sign_reading: correct | wrong)
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_events(path: Path, since: str | None, session: str | None) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if since and r["iso_time"] < since:
                continue
            if session and r["session"] != session:
                continue
            try:
                r["extra"] = json.loads(r["extra"]) if r.get("extra") else {}
            except json.JSONDecodeError:
                r["extra"] = {}
            r["t"] = float(r["t"])
            rows.append(r)
    return rows


def summarise_events(rows: list[dict]) -> list[str]:
    out = []
    if not rows:
        return ["(no events in tests/eval_log.csv)"]
    kinds = Counter(r["event"] for r in rows)
    span_min = max(1e-9, (rows[-1]["t"] - rows[0]["t"]) / 60)
    out.append(f"events: {dict(kinds)} over {span_min:.1f} min")
    lat = [r["extra"].get("latency_ms") for r in rows if r["event"] == "latency" and r["text"] == "alert"]
    lat = [x for x in lat if isinstance(x, (int, float))]
    if lat:
        out.append(f"alert latency (frame -> sound on phone): median {statistics.median(lat):.0f} ms, "
                   f"n={len(lat)}, max {max(lat):.0f} ms   [target < 1000 ms]")
    srv = [r["extra"].get("server_ms") for r in rows if r["event"] == "alert"]
    srv = [x for x in srv if isinstance(x, (int, float))]
    if srv:
        out.append(f"alert latency (frame -> alert sent, phone clock): median {statistics.median(srv):.0f} ms")
    alerts = [r for r in rows if r["event"] == "alert"]
    if alerts:
        out.append(f"alerts per minute: {len(alerts) / span_min:.2f}   [target < 1 on a clear corridor]")
        out.append("alerts by kind: " + str(dict(Counter(r['extra'].get('kind') for r in alerts))))
    ans = [r["extra"].get("answer_s") for r in rows if r["event"] == "latency" and r["text"] == "answer"]
    ans = [x for x in ans if isinstance(x, (int, float))]
    if ans:
        out.append(f"answer latency (question -> answer sent): median {statistics.median(ans):.1f} s, n={len(ans)}"
                   "   [target < 4 s; add speech-to-text time below]")
    stt = [r["extra"].get("stt_s") for r in rows if r["event"] == "heard"]
    stt = [x for x in stt if isinstance(x, (int, float))]
    if stt:
        out.append(f"speech-to-text time: median {statistics.median(stt):.1f} s, n={len(stt)}")
    obs = [r["extra"].get("latency_s") for r in rows if r["event"] == "observation"]
    obs = [x for x in obs if isinstance(x, (int, float))]
    if obs:
        out.append(f"slow-loop observation time: median {statistics.median(obs):.1f} s   [target 2-4 s]")
    trips = Counter(r["text"] for r in rows if r["event"] == "trip")
    out.append(f"trips: started {trips.get('navigation started', 0)}, arrived {trips.get('arrived', 0)}, "
               f"returns started {trips.get('return started', 0)}, finished {trips.get('return finished', 0)}")
    # Longest silence while navigating (guide/answer/alert gaps between start and arrival).
    gaps, nav_on, last = [], False, None
    for r in rows:
        if r["event"] == "trip" and r["text"] == "navigation started":
            nav_on, last = True, r["t"]
        elif r["event"] == "trip" and r["text"] in ("arrived", "disconnected"):
            nav_on = False
        elif nav_on and r["event"] in ("guide", "answer", "alert"):
            gaps.append(r["t"] - last)
            last = r["t"]
    if gaps:
        out.append(f"longest silence while navigating: {max(gaps):.1f} s   [rule: <= 5 s]")
    errs = [r["text"] for r in rows if r["event"] == "error"]
    if errs:
        out.append(f"errors: {len(errs)} (first: {errs[0][:120]})")
    return out


def summarise_trials(path: Path) -> list[str]:
    if not path.exists():
        return []
    by = defaultdict(list)
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r.get("result"):
                by[r["test"]].append(r)
    out = []
    good = {"pass", "correct", "announced", "yes"}
    for test, rs in by.items():
        ok = sum(1 for r in rs if r["result"].strip().lower() in good)
        line = f"{test}: {ok}/{len(rs)} ({100 * ok / len(rs):.0f}%)"
        iv = [float(r["spotter_interventions"]) for r in rs if r.get("spotter_interventions")]
        if iv:
            line += f", spotter interventions per trip {statistics.mean(iv):.2f}"
        out.append(line)
    return out or ["(no trial results yet in tests/eval_trials.csv)"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", default=str(ROOT / "tests" / "eval_log.csv"))
    ap.add_argument("--trials", default=str(ROOT / "tests" / "eval_trials.csv"))
    ap.add_argument("--since", help="ISO time, e.g. 2026-12-10T14:00")
    ap.add_argument("--session", help="only this session id")
    a = ap.parse_args()
    print("== automatic event log ==")
    print("\n".join(summarise_events(load_events(Path(a.log), a.since, a.session))))
    print("\n== trials ==")
    print("\n".join(summarise_trials(Path(a.trials))))


if __name__ == "__main__":
    main()
