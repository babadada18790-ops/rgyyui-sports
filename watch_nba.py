#!/usr/bin/env python3
"""NBA finals watcher for rgyyui.com.

Polls the ESPN NBA scoreboard during the game window and dispatches the
existing "Update and deploy" workflow as soon as a new final appears,
instead of waiting for the next 08:05/12:05/19:05 PHT scheduled run.

How it works:
  * Fetches the scoreboard for PHT yesterday/today/tomorrow (ESPN's `dates`
    parameter is US-Eastern based, so three days cover every PHT game).
  * A game is final iff status.type.name is STATUS_FINAL / STATUS_FINAL_OT
    (same rule as fetch/fetch_nba.py).
  * The set of finals is hashed (event id + teams + score). The hash and
    the finals list live in data/nba-finals-state.json, committed by the
    workflow so the next tick can compare.
  * First run only primes the state file and never dispatches (avoids a
    spurious full deploy on rollout).
  * A changed hash dispatches "Update and deploy" via `gh workflow run`
    (the workflow step does the dispatch; this script only reports
    dispatch=true through GITHUB_OUTPUT / stdout).

    python3 watch_nba.py               # poll, compare, report
    python3 watch_nba.py --dry-run     # poll + report, write nothing
    python3 watch_nba.py --dates 20261210,20261211   # test with fixed dates

Exit code is 0 unless the ESPN fetch or the local state file is unusable.
PBA is deliberately out of scope: its source (rebanse.ph) lags 24+ hours,
so no polling frequency can make PBA real-time.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "data" / "nba-finals-state.json"
PHT = dt.timezone(dt.timedelta(hours=8))
ET = dt.timezone(dt.timedelta(hours=-5))

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

FINAL_NAMES = ("STATUS_FINAL", "STATUS_FINAL_OT")


def log(msg: str) -> None:
    print("[watch-nba] " + msg, flush=True)


def fetch_day(ds: str, attempts: int = 3, timeout: int = 25):
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(BASE + "?dates=" + ds, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError) as exc:
            log("fetch {} attempt {}/{} failed: {}".format(ds, attempt, attempts, exc))
            if attempt < attempts:
                time.sleep(2 * attempt)
    return None


def finals_from(payload):
    """Return {event_id: {id, date, home, away, home_score, away_score}}."""
    out = {}
    for ev in (payload or {}).get("events", []):
        st = ev.get("status", {}).get("type", {})
        if st.get("name") not in FINAL_NAMES:
            continue
        comps = ev.get("competitions", [])
        if not comps:
            continue
        teams = {}
        for c in comps[0].get("competitors", []):
            teams[c.get("homeAway")] = {
                "team": (c.get("team") or {}).get("shortDisplayName", "?"),
                "score": c.get("score"),
            }
        if "home" not in teams or "away" not in teams:
            continue
        if teams["home"]["score"] is None or teams["away"]["score"] is None:
            continue
        out[str(ev.get("id"))] = {
            "id": str(ev.get("id")),
            "date": ev.get("date"),
            "home": teams["home"]["team"],
            "away": teams["away"]["team"],
            "home_score": teams["home"]["score"],
            "away_score": teams["away"]["score"],
        }
    return out


def hash_finals(finals: dict) -> str:
    canon = json.dumps([finals[k] for k in sorted(finals)], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def set_output(name: str, value) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("{}={}\n".format(name, value))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="poll + report, write nothing")
    ap.add_argument("--dates", default="", help="comma-separated YYYYMMDD list (default: PHT yesterday/today/tomorrow)")
    ap.add_argument("--state", default=str(STATE), help="state file path")
    args = ap.parse_args()

    now_pht = dt.datetime.now(PHT)
    if args.dates:
        days = [d.strip() for d in args.dates.split(",") if d.strip()]
    else:
        # ESPN dates are US-Eastern; PHT is ET+13, so a PHT game day spans
        # two ET dates. Three days is cheap and covers every edge.
        base = now_pht.date()
        days = [(base + dt.timedelta(days=o)).strftime("%Y%m%d") for o in (-1, 0, 1)]

    finals = {}
    failed = []
    for ds in days:
        payload = fetch_day(ds)
        if payload is None:
            failed.append(ds)
            continue
        finals.update(finals_from(payload))
    if failed and not finals:
        log("all ESPN fetches failed ({}); not touching state".format(",".join(failed)))
        return 1
    if failed:
        log("warning: ESPN fetch failed for {}; proceeding with {} finals".format(",".join(failed), len(finals)))

    digest = hash_finals(finals)
    log("dates={} finals={} hash={}".format(",".join(days), len(finals), digest))
    for f in sorted(finals.values(), key=lambda x: x["date"] or ""):
        log("  final {} {} {}-{} {}".format(f["id"], f["away"], f["away_score"], f["home_score"], f["home"]))

    state_path = Path(args.state)
    previous = None
    if state_path.is_file():
        try:
            previous = json.loads(state_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            log("state file unreadable ({}); treating as first run".format(exc))
            previous = None

    if previous is not None and previous.get("hash") == digest:
        log("unchanged vs state file; no dispatch")
        set_output("dispatch", "false")
        set_output("changed", "false")
        return 0

    primed = previous is None
    payload = {
        "hash": digest,
        "finals": [finals[k] for k in sorted(finals)],
        "finals_count": len(finals),
        "updated_at_pht": now_pht.isoformat(timespec="seconds"),
        "primed": primed,
    }
    if args.dry_run:
        log("dry-run: would write state (primed={}); dispatch={}".format(primed, not primed))
        set_output("dispatch", "false")
        set_output("changed", "true")
        return 0

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if primed:
        log("first run: state primed, no dispatch (avoids a spurious deploy)")
        set_output("dispatch", "false")
        set_output("changed", "true")
        return 0

    log("finals set changed ({} -> {}); dispatch requested".format(
        previous.get("finals_count"), len(finals)))
    set_output("dispatch", "true")
    set_output("changed", "true")
    return 0


if __name__ == "__main__":
    sys.exit(main())
