#!/usr/bin/env python3
"""Fetch NBA scoreboard data from ESPN site API for a date range.

Writes one JSON per date into snapshots/nba_scoreboard/YYYYMMDD.json
and a merged data/nba_events.json.
"""
import json, os, sys, time, datetime, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "snapshots", "nba_scoreboard")
DATA = os.path.join(ROOT, "data")
os.makedirs(SNAP, exist_ok=True)
os.makedirs(DATA, exist_ok=True)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def daterange(start, end):
    d = start
    while d <= end:
        yield d
        d += datetime.timedelta(days=1)


def _is_final(ev):
    return ev.get("status", {}).get("type", {}).get("name") in ("STATUS_FINAL", "STATUS_FINAL_OT")


def fetch_day(ds):
    path = os.path.join(SNAP, f"{ds}.json")
    if os.path.exists(path) and os.path.getsize(path) > 100:
        try:
            cached = json.load(open(path))
            evs = cached.get("events", [])
            # A snapshot taken before the day's games finished still lists
            # them as scheduled. Re-fetch while any event is unsettled,
            # otherwise that day's finals never land.
            if evs and all(_is_final(e) for e in evs):
                return ds, cached
        except Exception:
            pass
    url = f"{BASE}?dates={ds}"
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read()
            if r.status == 200:
                js = json.loads(raw)
                with open(path, "wb") as f:
                    f.write(raw)
                return ds, js
        except Exception as e:
            time.sleep(0.6 + attempt * 0.8)
    return ds, None


def main():
    start = datetime.date(2026, 10, 1)
    end = datetime.date(2027, 6, 30)
    days = [d.strftime("%Y%m%d") for d in daterange(start, end)]
    if len(sys.argv) > 2:
        days = [d.strftime("%Y%m%d") for d in daterange(
            datetime.date.fromisoformat(sys.argv[1]), datetime.date.fromisoformat(sys.argv[2]))]
    print(f"days={len(days)}", flush=True)
    events = {}
    ok = bad = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        for i, (ds, js) in enumerate(ex.map(fetch_day, days), 1):
            if js is None:
                bad += 1
            else:
                ok += 1
                for e in js.get("events", []):
                    e["_fetch_date"] = ds
                    events[e["id"]] = e
            if i % 30 == 0:
                print(f"  {i}/{len(days)} ok={ok} bad={bad} events={len(events)}", flush=True)
    out = os.path.join(DATA, "nba_events.json")
    previous = {}
    if os.path.exists(out):
        try:
            for e in json.load(open(out)):
                if e.get("id"):
                    previous[str(e["id"])] = e
        except Exception as exc:
            print(f"WARNING could not read the existing nba_events.json: {exc}", flush=True)
    fetched = len(events)
    if not events:
        # ESPN down, rate-limited, or every response blocked. Writing an empty
        # file here would erase the whole season schedule: build_data.py would
        # rebuild 26 games instead of 1,266 and the site would collapse.
        print(
            f"EMPTY ok={ok} bad={bad} - keeping {len(previous)} events already in {out}",
            flush=True,
        )
        return
    # This script is normally run for a 3-day window, so it must merge into the
    # season archive rather than replace it. A game already in the file is
    # updated in place (scheduled -> live -> final); everything else is kept.
    merged = dict(previous)
    merged.update({str(k): v for k, v in events.items()})
    json.dump(list(merged.values()), open(out, "w"), ensure_ascii=False)
    print(
        f"DONE ok={ok} bad={bad} fetched={fetched} kept={len(previous)} merged={len(merged)} -> {out}",
        flush=True,
    )


if __name__ == "__main__":
    main()
