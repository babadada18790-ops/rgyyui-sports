#!/usr/bin/env python3
"""Refuse to publish a build that renamed or dropped a live URL.

guard.py compares page *counts*. That catches the 390-player-page wipe, but not
a subtler regression: a build can keep the same total while moving pages (a slug
rule changes, a date format changes, a section is re-keyed). The live site has
3,103 indexed URLs and the rule is "only add, never rename".

data/url_baseline.txt is that live URL list, taken from
https://rgyyui.com/sitemap.xml on 2026-11-28 (deployment 6b09e599).

Exit 0 = every live URL still exists (new URLs are fine), 1 = some went missing.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")
BASELINE = os.path.join(ROOT, "data", "url_baseline.txt")


def load_baseline():
    if not os.path.isfile(BASELINE):
        return None
    with open(BASELINE, encoding="utf-8") as fh:
        return {ln.strip() for ln in fh if ln.strip()}


def built_urls():
    urls = set()
    for dirpath, _dirs, files in os.walk(DIST):
        if "index.html" not in files:
            continue
        rel = os.path.relpath(dirpath, DIST)
        url = "/" if rel == "." else "/" + rel.replace(os.sep, "/") + "/"
        urls.add(url)
    return urls


def main():
    baseline = load_baseline()
    if baseline is None:
        print("URL_FAIL data/url_baseline.txt not found - refusing to deploy")
        return 1
    if not baseline:
        print("URL_FAIL data/url_baseline.txt is empty - refusing to deploy")
        return 1
    if not os.path.isdir(DIST):
        print("URL_FAIL dist/ does not exist - nothing was built")
        return 1

    built = built_urls()
    missing = sorted(baseline - built)
    added = sorted(built - baseline)

    print(
        "urls: baseline={} built={} kept={} added={} missing={}".format(
            len(baseline), len(built), len(baseline & built), len(added), len(missing)
        )
    )
    if added:
        print("new URLs (allowed):")
        for u in added[:10]:
            print("  + " + u)
        if len(added) > 10:
            print("  ... and {} more".format(len(added) - 10))

    if missing:
        print("URL_FAIL")
        for u in missing[:20]:
            print("  - " + u)
        if len(missing) > 20:
            print("  ... and {} more".format(len(missing) - 20))
        print("Live URLs disappeared. Build not deployed.")
        return 1

    print("URL_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
