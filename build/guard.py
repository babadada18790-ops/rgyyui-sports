#!/usr/bin/env python3
"""Refuse to publish a build that lost pages.

Two inputs can disappear without their own step failing:

  * snapshots/nba_summary/ - the boxscore files behind the 390 player pages
  * snapshots/pvl/         - the conference pages behind the PVL game archive

build_data.py and parse_pvl.py carry the published data over when those are
empty, and this is the second line of defence: compare the rendered site with
what the site already had, and exit 1 (so update.sh skips the deploy) if any
page family shrank.

Exit 0 = safe to deploy, 1 = stop.
"""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
BASELINE = os.path.join(ROOT, "data", "page_baseline.json")
SITE_DATA = os.path.join(ROOT, "data", "site_data.json")

# Below this the build is broken, not merely thinner.
HARD_FLOOR = 2500


def html_count():
    return sum(1 for dp, _, fn in os.walk(DIST) for x in fn if x.endswith(".html"))


def family_count(path):
    """Count /nba-players/<slug>/index.html style pages."""
    return len(glob.glob(os.path.join(DIST, path, "*", "index.html")))


def read_json(path, default=None):
    try:
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return default


def main():
    if not os.path.isdir(DIST):
        print("GUARD_FAIL dist/ does not exist - nothing was built")
        return 1

    total = html_count()
    sitemap = os.path.join(DIST, "sitemap.xml")
    urls = 0
    if os.path.isfile(sitemap):
        with open(sitemap, encoding="utf-8") as fh:
            urls = fh.read().count("<loc>")

    nba_players = family_count("nba-players")
    pvl_players = family_count("pvl-players")

    data = read_json(SITE_DATA, {}) or {}
    nba = data.get("nba", {}) or {}
    pvl = data.get("pvl", {}) or {}
    expect_nba = len(nba.get("players") or [])
    expect_pvl = len(pvl.get("players") or [])
    # The schedule is the other thing that can quietly collapse: a 3-day fetch
    # written over the season archive turned 1,266 games into 26 and took the
    # site from 3,104 pages to 1,699.
    nba_games = len(nba.get("games") or [])
    pvl_games = len(pvl.get("games") or [])

    problems = []

    if total < HARD_FLOOR:
        problems.append("only {} HTML pages (floor {})".format(total, HARD_FLOOR))

    # Every player in the data must have a page. This is the exact failure that
    # took out 390 player pages: data emptied, site.py looped over nothing, the
    # build still "succeeded".
    if expect_nba and nba_players < expect_nba:
        problems.append(
            "{} NBA player pages for {} players in site_data.json".format(nba_players, expect_nba)
        )
    if expect_pvl and pvl_players < expect_pvl:
        problems.append(
            "{} PVL player pages for {} players in site_data.json".format(pvl_players, expect_pvl)
        )

    baseline = read_json(BASELINE, None)
    if baseline:
        for key, now, was in (
            ("html pages", total, baseline.get("total_html")),
            ("sitemap urls", urls, baseline.get("sitemap_urls")),
            ("NBA player pages", nba_players, baseline.get("nba_players")),
            ("PVL player pages", pvl_players, baseline.get("pvl_players")),
            ("NBA games", nba_games, baseline.get("nba_games")),
            ("PVL games", pvl_games, baseline.get("pvl_games")),
        ):
            if isinstance(was, int) and now < was:
                problems.append("{} dropped {} -> {}".format(key, was, now))

    print(
        "html={} sitemap={} nba_players={}/{} pvl_players={}/{} nba_games={} pvl_games={}".format(
            total, urls, nba_players, expect_nba, pvl_players, expect_pvl, nba_games, pvl_games
        )
    )

    if problems:
        print("GUARD_FAIL")
        for p in problems:
            print("  - " + p)
        print("Build not deployed. Player pages are never allowed to shrink.")
        return 1

    # First successful run with no baseline yet: record it for the next build.
    if not baseline:
        with open(BASELINE, "w") as fh:
            json.dump(
                {
                    "total_html": total,
                    "sitemap_urls": urls,
                    "nba_players": nba_players,
                    "pvl_players": pvl_players,
                    "nba_games": nba_games,
                    "pvl_games": pvl_games,
                },
                fh,
                indent=1,
            )
        print("baseline written to data/page_baseline.json")

    print("GUARD_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
