#!/usr/bin/env python3
"""Mobile 390px audit: overflow, tap targets, screenshots."""
import json, os, sys, glob, random
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
SHOTS = os.path.join(ROOT, "data", "screens")
os.makedirs(SHOTS, exist_ok=True)
BASE = "http://127.0.0.1:8899"

DATA = json.load(open(os.path.join(ROOT, "data", "site_data.json")))
nba = DATA["nba"]["games"]
pvl = DATA["pvl"]["games"]
finals = [g for g in nba if g["state"] == "final"]
pvl_done = [g for g in pvl if g["played"]]

random.seed(3)
paths = [
    "/",
    "/nba-schedule-today/",
    "/nba-scores-today/",
    "/nba-standings/",
    "/nba-schedule-philippines-time/",
    f"/nba-games/{finals[0]['away']['slug']}-vs-{finals[0]['home']['slug']}-{finals[0]['date']}/",
    f"/nba-games/{finals[5]['away']['slug']}-vs-{finals[5]['home']['slug']}-{finals[5]['date']}/",
    f"/nba-teams/{DATA['nba']['teams'][0]['slug']}/",
    f"/nba-players/{DATA['nba']['players'][0]['slug']}/",
    "/pvl-schedule/",
    "/pvl-standings/",
    f"/pvl-games/{pvl_done[0]['slug']}/",
    f"/pvl-games/{pvl_done[3]['slug']}/",
    f"/pvl-teams/{DATA['pvl']['teams'][0]['slug']}/",
    f"/pvl-players/{DATA['pvl']['players'][0]['slug']}/",
    "/what-time-is-the-nba-game-today-philippines/",
]

results = []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox"])
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    for path in paths:
        pg = ctx.new_page()
        resp = pg.goto(BASE + path, wait_until="load", timeout=20000)
        pg.wait_for_timeout(150)
        m = pg.evaluate("""() => {
            const de = document.documentElement;
            const over = [];
            document.querySelectorAll('body *').forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.right > window.innerWidth + 1.5) {
                    if (!el.closest('.tw')) over.push(el.tagName + '.' + (el.className||'').toString().slice(0,30));
                }
            });
            const nav = document.querySelector('nav');
            const navLinks = nav ? [...nav.querySelectorAll('a')] : [];
            const small = navLinks.filter(a => a.getBoundingClientRect().height < 24).length;
            return {
                scrollW: de.scrollWidth, clientW: de.clientWidth,
                bodyScrollW: document.body.scrollWidth,
                overflowOutsideTables: over.slice(0,5),
                overflowCount: over.length,
                h1: (document.querySelector('h1')||{}).innerText || '',
                navH: nav ? nav.getBoundingClientRect().height : 0,
                smallNav: small,
                tables: document.querySelectorAll('.tw').length,
                textLen: document.body.innerText.length
            };
        }""")
        name = path.strip("/").replace("/", "_") or "home"
        shot = os.path.join(SHOTS, name[:60] + ".png")
        pg.screenshot(path=shot, full_page=False)
        results.append({"path": path, "status": resp.status if resp else 0, **m, "shot": shot})
        pg.close()
    b.close()

ok = 0
for r in results:
    bad = []
    if r["status"] != 200:
        bad.append("status")
    if r["scrollW"] > r["clientW"] + 1:
        bad.append(f"page-overflow({r['scrollW']}>{r['clientW']})")
    if r["overflowCount"]:
        bad.append(f"elem-overflow:{r['overflowOutsideTables']}")
    if not r["h1"]:
        bad.append("no-h1")
    if r["smallNav"]:
        bad.append("small-nav")
    r["pass"] = not bad
    ok += not bad
    print(("PASS " if not bad else "FAIL ") + r["path"] + "  " + ("" if not bad else str(bad)))

print(f"\n{ok}/{len(results)} pages pass at 390px")
json.dump(results, open(os.path.join(ROOT, "data", "mobile_audit.json"), "w"), indent=1)
