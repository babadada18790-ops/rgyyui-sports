#!/usr/bin/env python3
"""Incremental IndexNow push (Bing only - IndexNow does not cover Google).

Runs after a successful deploy (update.sh step 6). Submits only:
  * URLs new since the last push (sitemap diff vs data/indexnow_state.json)
  * NBA game pages whose state flipped to final in the last 2 days
    (content substantively changed: a scheduled page became a result)

Never submits the whole sitemap. First run seeds the state file from the
current sitemap and submits only the /nba-head-to-head/ family (the genuinely
new pages); everything else is treated as already known.

The key is derived from the filename in static/ (<key>.txt) - it is never
stored anywhere else and never printed. Before submitting, the script checks
the key file is live at https://rgyyui.com/<key>.txt and refuses to submit
if it is not (Bing would reject the push anyway).

Exit 0 = submitted (or nothing new), 1 = key check failed / push rejected.
update.sh calls this non-blocking: a Bing outage must never fail a deploy.
"""
import json
import os
import re
import sys
import urllib.request
import urllib.error
import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
STATIC = os.path.join(ROOT, "static")
STATE = os.path.join(ROOT, "data", "indexnow_state.json")
SITE_DATA = os.path.join(ROOT, "data", "site_data.json")
SITE = "https://rgyyui.com"
HOST = "rgyyui.com"
INDEXNOW_URL = "https://www.bing.com/indexnow"
PHT = datetime.timezone(datetime.timedelta(hours=8))
TODAY = datetime.datetime.now(PHT).date()

# Daily safety cap: a normal day adds a handful of URLs. A diff above this
# means something structural changed and a human should look first.
MAX_PER_RUN = 500


def load_key():
    names = [n for n in os.listdir(STATIC) if n.endswith(".txt")] if os.path.isdir(STATIC) else []
    if len(names) != 1:
        print(f"indexnow: expected exactly 1 key file in static/, found {len(names)}")
        return None, None
    key = names[0][:-4]
    if len(key) != 32 or not all(c in "0123456789abcdef" for c in key):
        print("indexnow: key filename does not look like a 32-char hex key")
        return None, None
    return key, names[0]


def check_key_live(key, fname):
    url = f"{SITE}/{fname}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "rgyyui-indexnow-check/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", "replace").strip()
            if resp.status == 200 and body == key:
                return True
            print(f"indexnow: key file {url} returned HTTP {resp.status} / body mismatch")
            return False
    except Exception as exc:
        print(f"indexnow: key file {url} not reachable: {exc}")
        return False


def sitemap_urls():
    with open(os.path.join(DIST, "sitemap.xml"), encoding="utf-8") as fh:
        return set(re.findall(r"<loc>(.*?)</loc>", fh.read()))


def load_state():
    try:
        with open(STATE) as fh:
            d = json.load(fh)
        return set(d.get("pushed") or [])
    except Exception:
        return None


def save_state(pushed):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump({"pushed": sorted(pushed),
                   "last_run": datetime.datetime.now(PHT).isoformat(timespec="seconds")}, fh, indent=1)
    os.replace(tmp, STATE)


def newly_final_game_urls():
    """NBA game pages that turned final in the last 2 days (PHT dates)."""
    try:
        data = json.load(open(SITE_DATA))
    except Exception:
        return set()
    cutoff = TODAY - datetime.timedelta(days=2)
    out = set()
    for g in data.get("nba", {}).get("games", []):
        if g.get("state") != "final":
            continue
        try:
            d = datetime.date.fromisoformat(g["date"])
        except (ValueError, KeyError):
            continue
        if d >= cutoff:
            out.add(f"{SITE}/nba-games/{g['away']['slug']}-vs-{g['home']['slug']}-{g['date']}/")
    return out


def submit(key, fname, urls):
    payload = json.dumps({
        "host": HOST,
        "key": key,
        "keyLocation": f"{SITE}/{fname}",
        "urlList": sorted(urls),
    }).encode("utf-8")
    req = urllib.request.Request(
        INDEXNOW_URL, data=payload,
        headers={"Content-Type": "application/json; charset=utf-8",
                 "User-Agent": "rgyyui-indexnow/1.0"},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status


def main():
    key, fname = load_key()
    if not key:
        return 1
    if not check_key_live(key, fname):
        return 1
    current = sitemap_urls()
    pushed = load_state()
    seeded = False
    if pushed is None:
        # First run: seed the state, submit only the genuinely new family.
        pushed = set(current)
        seeded = True
        to_submit = {u for u in current if "/nba-head-to-head/" in u}
        new_count, changed_count = 0, len(to_submit)
    else:
        new = current - pushed
        changed = newly_final_game_urls() & current
        to_submit = new | changed
        new_count, changed_count = len(new), len(changed)
    to_submit = sorted(to_submit)
    if len(to_submit) > MAX_PER_RUN:
        print(f"indexnow: {len(to_submit)} URLs to push exceeds cap {MAX_PER_RUN} - "
              "submitting the first batch only, human should review")
        to_submit = to_submit[:MAX_PER_RUN]
    if not to_submit:
        save_state(set(current))
        print(json.dumps({"submitted": 0, "new": new_count, "changed": changed_count,
                          "seeded": seeded, "sitemap": len(current), "status": "nothing-new"}))
        return 0
    try:
        status = submit(key, fname, to_submit)
    except urllib.error.HTTPError as exc:
        print(f"indexnow: push rejected, HTTP {exc.code}")
        return 1
    except Exception as exc:
        print(f"indexnow: push failed: {exc}")
        return 1
    if status != 200:
        print(f"indexnow: push returned HTTP {status}")
        return 1
    save_state(set(current))
    print(json.dumps({"submitted": len(to_submit), "new": new_count, "changed": changed_count,
                      "seeded": seeded, "sitemap": len(current), "status": status}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
