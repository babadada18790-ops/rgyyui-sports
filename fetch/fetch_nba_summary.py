#!/usr/bin/env python3
"""Fetch ESPN game summaries (boxscore) for finished NBA games."""
import json, os, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "snapshots", "nba_summary")
DATA = os.path.join(ROOT, "data")
os.makedirs(SNAP, exist_ok=True)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event="


def _valid_summary(p):
    """A cached boxscore is only trusted if it parses and looks like a
    real ESPN summary. A >500-byte error page would otherwise be kept
    forever (the old check was size-only)."""
    try:
        js = json.load(open(p))
        return isinstance(js, dict) and "boxscore" in js and "header" in js
    except Exception:
        return False


def get(eid):
    # Event ids come from the ESPN feed and are interpolated into a filesystem
    # path and a request URL below. Only plain digits are valid: anything else
    # (a "../" traversal, a "/" absolute path, a "?" query injection) is
    # rejected before it reaches either sink.
    eid = str(eid)
    if not eid.isdigit():
        print(f"  skip non-numeric event id: {eid!r}")
        return eid, False
    p = os.path.join(SNAP, eid + ".json")
    if os.path.exists(p) and os.path.getsize(p) > 500 and _valid_summary(p):
        return eid, True
    for a in range(3):
        try:
            req = urllib.request.Request(BASE + eid, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
            if r.status == 200 and len(raw) > 500:
                open(p, "wb").write(raw)
                return eid, True
        except Exception:
            time.sleep(0.6 + a)
    return eid, False


def main():
    ev = json.load(open(os.path.join(DATA, "nba_events.json")))
    fin = [e for e in ev if e["status"]["type"]["name"] in ("STATUS_FINAL", "STATUS_FINAL_OT")
           and (e.get("season") or {}).get("type") == 2]  # regular season only; preseason boxscores are never fetched
    ids = [str(e["id"]) for e in fin if str(e["id"]).isdigit()]
    print("finished", len(ids), f"({len(fin) - len(ids)} non-numeric ids skipped)")
    ok = 0
    with ThreadPoolExecutor(max_workers=5) as ex:
        for i, (eid, good) in enumerate(ex.map(get, ids), 1):
            ok += good
            if i % 60 == 0:
                print(f"  {i}/{len(ids)} ok={ok}", flush=True)
    print("DONE ok=", ok, "of", len(ids))


if __name__ == "__main__":
    main()
