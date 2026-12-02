#!/usr/bin/env python3
"""Fetch PVL player profile pages (info + bio)."""
import json, os, re, html, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "snapshots", "pvl", "players")
DATA = os.path.join(ROOT, "data")
os.makedirs(SNAP, exist_ok=True)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


SLUG_RE = re.compile(r"^[a-z0-9-]+$")


def get(slug):
    # Slugs come from committed data/pvl_players.json and are interpolated
    # into a filesystem path and a request URL below. Only lowercase
    # alphanumeric slugs with hyphens are valid: anything else (a "../"
    # traversal, a "/" absolute path, a "?" query injection) is rejected
    # before it reaches either sink.
    slug = str(slug)
    if not SLUG_RE.match(slug):
        print(f"  skip invalid player slug: {slug!r}")
        return slug, None
    p = os.path.join(SNAP, slug + ".html")
    if os.path.exists(p) and os.path.getsize(p) > 500:
        return slug, open(p, encoding="utf-8", errors="replace").read()
    url = f"https://pvl.ph/players/{slug}"
    for a in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read().decode("utf-8", "replace")
            open(p, "w", encoding="utf-8").write(raw)
            return slug, raw
        except Exception:
            time.sleep(0.5 + a)
    return slug, None


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def extract(h):
    info = {}
    for key in ["Height", "Position", "School", "Birthday", "Birth Place", "Hometown"]:
        m = re.search(rf"{key}:\s*</?[^>]*>?\s*([^<]{{1,80}})<", h)
        if not m:
            m = re.search(rf"{key}:\s*([^<]{{1,80}})<", h)
        if m:
            info[key] = clean(m.group(1))
    bio = ""
    m = re.search(r"BIO</[^>]+>(.{0,800}?)</", h, re.S)
    if m:
        bio = clean(m.group(1))
    if len(bio) < 20:
        m = re.search(r">\s*BIO\s*<[^>]*>\s*<[^>]*>([^<]{20,600})", h)
        if m:
            bio = clean(m.group(1))
    conf = []
    m = re.search(r"Conference Stats(.{0,4000}?)Career Stats", h, re.S)
    return info, bio, conf


def main():
    data = json.load(open(os.path.join(DATA, "pvl_players.json")))
    players = data["players"]
    print("fetching", len(players))
    ok = 0
    out = []
    with ThreadPoolExecutor(max_workers=5) as ex:
        for i, (slug, h) in enumerate(ex.map(get, [p["slug"] for p in players]), 1):
            if h:
                ok += 1
                info, bio, _ = extract(h)
            else:
                info, bio = {}, ""
            p = dict(next(x for x in players if x["slug"] == slug))
            p.update({"info": info, "bio": bio})
            out.append(p)
            if i % 60 == 0:
                print(f"  {i}/{len(players)} ok={ok}", flush=True)
    json.dump({"players": out, "teams": data["teams"]}, open(os.path.join(DATA, "pvl_players_full.json"), "w"), ensure_ascii=False, indent=1)
    print("DONE ok=", ok, "of", len(players))
    print(json.dumps(out[0], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
