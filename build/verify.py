#!/usr/bin/env python3
"""Full verification for the generated static site."""
import os, re, json, sys, collections
from urllib.parse import unquote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(ROOT, "dist")

CJK = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")

def html_files():
    for dp, dn, fn in os.walk(DIST):
        for x in fn:
            if x.endswith(".html"):
                yield os.path.join(dp, x)

def file_for_url(u):
    u = u.split("#")[0].split("?")[0]
    p = os.path.join(DIST, unquote(u).lstrip("/"))
    if u.endswith("/"):
        p = os.path.join(p, "index.html")
    return p

def main():
    files = list(html_files())
    print(f"HTML files: {len(files)}")

    # 1) sitemap vs files
    sm = open(os.path.join(DIST, "sitemap.xml"), encoding="utf-8").read()
    locs = re.findall(r"<loc>(.*?)</loc>", sm)
    print(f"sitemap URLs: {len(locs)}")
    missing = [u for u in locs if not os.path.exists(file_for_url(u.replace("https://rgyyui.com", "")))]
    print(f"sitemap URLs with no file: {len(missing)}")
    if missing[:5]:
        print("  e.g.", missing[:5])

    # Files not in the sitemap are intentional since the 2026-12-13 scope
    # cut: older game/date pages stay live at their URLs but only hubs,
    # recent matches (+/-14 days) and player pages are submitted. Reported
    # for visibility, not a failure. The reverse (sitemap URL with no
    # file) above is still a failure.
    in_sm = {u.replace("https://rgyyui.com", "") for u in locs}
    not_in_sm = []
    for f in files:
        rel = "/" + os.path.relpath(f, DIST).replace(os.sep, "/")
        if rel.endswith("/index.html"):
            rel = rel[:-len("index.html")]
        if rel == "/404.html":
            continue
        if rel not in in_sm:
            not_in_sm.append(rel)
    print(f"files not in sitemap: {len(not_in_sm)}")
    if not_in_sm[:5]:
        print("  e.g.", not_in_sm[:5])

    # 2) CJK
    cjk_hits = []
    for f in files:
        txt = open(f, encoding="utf-8", errors="ignore").read()
        m = CJK.search(txt)
        if m:
            cjk_hits.append((f, m.group()))
    print(f"files containing CJK: {len(cjk_hits)}")
    if cjk_hits[:5]:
        print("  e.g.", cjk_hits[:5])

    # 3) internal links
    broken = collections.Counter()
    total_links = 0
    for f in files:
        txt = open(f, encoding="utf-8", errors="ignore").read()
        for href in re.findall(r'href="(/[^"#]*)"', txt):
            total_links += 1
            if href.startswith("//"):
                continue
            if not os.path.exists(file_for_url(href)):
                broken[href] += 1
        for src in re.findall(r'src="(/[^"]*)"', txt):
            if not os.path.exists(file_for_url(src)):
                broken["src:" + src] += 1
    print(f"internal links checked: {total_links}, broken: {len(broken)}")
    for k, v in broken.most_common(10):
        print("   ", k, v)

    # 4) titles / canonical duplicates
    titles = collections.Counter()
    canon = collections.Counter()
    noh1 = 0
    for f in files:
        txt = open(f, encoding="utf-8", errors="ignore").read()
        m = re.search(r"<title>(.*?)</title>", txt, re.S)
        if m:
            titles[m.group(1)] += 1
        m = re.search(r'<link rel="canonical" href="([^"]+)"', txt)
        if m:
            canon[m.group(1)] += 1
        if "<h1" not in txt and not f.endswith("404.html"):
            noh1 += 1
    dup_t = [(t, c) for t, c in titles.items() if c > 1]
    dup_c = [(t, c) for t, c in canon.items() if c > 1]
    print(f"pages without h1: {noh1}")
    print(f"duplicate titles: {len(dup_t)}  duplicate canonicals: {len(dup_c)}")
    if dup_t[:5]:
        print("  dup title e.g.", dup_t[:5])
    if dup_c[:5]:
        print("  dup canonical e.g.", dup_c[:5])

    report = {
        "html_files": len(files),
        "sitemap_urls": len(locs),
        "sitemap_missing_files": len(missing),
        "files_not_in_sitemap": len(not_in_sm),
        "cjk_files": len(cjk_hits),
        "internal_links": total_links,
        "broken_links": len(broken),
        "broken_examples": list(broken.items())[:10],
        "no_h1": noh1,
        "dup_titles": len(dup_t),
        "dup_canonicals": len(dup_c),
    }
    json.dump(report, open(os.path.join(ROOT, "data", "verify.json"), "w"), indent=1)
    print("\nREPORT", json.dumps(report, indent=1)[:800])

    # Fail closed: any defect stops the deploy (update.sh runs under
    # set -euo pipefail, so a nonzero exit aborts before deploy.sh).
    # Scope-cut regressions: llms.txt and the author persona page were
    # removed on purpose (2026-12-13) and must not come back.
    scope_cut = []
    if os.path.exists(os.path.join(DIST, "llms.txt")):
        scope_cut.append("llms.txt present")
    if os.path.exists(os.path.join(DIST, "author", "miguel-santos", "index.html")):
        scope_cut.append("author page present")
    if scope_cut:
        print("scope-cut violations:", scope_cut)
    problems = (len(missing) + len(cjk_hits) + len(broken) + noh1
                + len(dup_t) + len(dup_c) + len(scope_cut))
    if problems:
        print(f"\nVERIFY_FAIL {problems} problem(s) - build not deployed")
        return 1
    print("\nVERIFY_OK")
    return 0

if __name__ == "__main__":
    sys.exit(main())
