#!/usr/bin/env python3
"""Parse PVL players list page -> player list with team codes and full team names."""
import json, os, re, html

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "snapshots", "pvl", "players.html")
OUT = os.path.join(ROOT, "data", "pvl_players.json")


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def main():
    h = open(SRC, encoding="utf-8", errors="replace").read()
    # each player card: <div class='col player-grid-item CODE'> ... <a href='https://pvl.ph/players/slug'>
    cards = re.split(r"<div class='col player-grid-item ([A-Z]+)'>", h)
    players, teams = [], {}
    for i in range(1, len(cards), 2):
        code, body = cards[i], cards[i + 1]
        m = re.search(r"href='https://pvl\.ph/players/([a-z0-9\-]+)'", body)
        if not m:
            continue
        slug = m.group(1)
        name_m = re.search(r"<h6><strong>(.*?)</strong></h6>", body, re.S)
        name = clean(name_m.group(1)).replace(" ", " ") if name_m else slug.replace("-", " ").title()
        num_m = re.search(r"#(\d+)", body)
        pos_m = re.findall(r"<h6><strong>([A-Z]{1,3})\s*</strong></h6>", body)
        team_m = re.search(r"alt='([^']+)' width='165'", body)
        team_name = clean(team_m.group(1)).title() if team_m else ""
        logo_m = re.search(r"<img src='([^']+)' class='img-fluid w-100' alt='([^']+)'", body)
        if team_name:
            teams[code] = {"name": team_name, "logo": logo_m.group(1) if logo_m else ""}
        players.append({
            "slug": slug,
            "name": name,
            "code": code,
            "team": team_name,
            "number": num_m.group(1) if num_m else "",
            "position": pos_m[0].strip() if pos_m else "",
            "photo": (re.search(r"<img src='([^']*assets/players[^']*)'", body) or [None, ""])[1],
        })
    # dedupe by slug
    seen, uniq = set(), []
    for p in players:
        if p["slug"] in seen:
            continue
        seen.add(p["slug"])
        uniq.append(p)
    json.dump({"players": uniq, "teams": teams}, open(OUT, "w"), ensure_ascii=False, indent=1)
    print("players", len(uniq), "teams", len(teams))
    print(json.dumps(teams, ensure_ascii=False, indent=0)[:1500])
    from collections import Counter
    print(Counter(p["code"] for p in uniq).most_common())


if __name__ == "__main__":
    main()
