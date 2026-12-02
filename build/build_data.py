#!/usr/bin/env python3
"""Normalize raw snapshots into one site_data.json used by the static generator.

- NBA: converts UTC -> PHT (UTC+8), computes standings from finished games,
  aggregates season player averages from boxscores.
- PVL: attaches team meta, computes per-conference standings from played games.
No value is invented: anything missing stays None and the templates print a dash.
"""
import json, os, re, datetime, glob
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
PHT = datetime.timezone(datetime.timedelta(hours=8))
SEASON_LABEL = "2026-27"


def iso_utc_to_pht(s):
    # "2026-11-28T22:00Z" or "2026-11-28T00:00Z"
    dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt.astimezone(PHT)


def slugify(s):
    s = s.lower().replace("&", " and ").replace(".", "").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


def parse_stat(v):
    """'3-6' -> (3,6); '18' -> (18,None)"""
    if v is None:
        return None, None
    v = str(v).strip()
    if "-" in v and v.count("-") == 1 and not v.startswith("-"):
        a, b = v.split("-")
        try:
            return int(a), int(b)
        except ValueError:
            return None, None
    try:
        return int(v), None
    except ValueError:
        return None, None


# ---------------------------------------------------------------- NBA games
def load_existing_players():
    """Players already published in data/site_data.json.

    The boxscore snapshots that produce player averages live in
    snapshots/nba_summary/, which is not part of the source package. When that
    directory is missing (fresh checkout, expired cache, CI runner) the
    aggregation has nothing to read, and the previous build silently dropped all
    390 /nba-players/ pages. The published player list is the source of truth for
    what the site already has, so it is loaded here as a floor.
    """
    path = os.path.join(DATA, "site_data.json")
    if not os.path.exists(path):
        return []
    try:
        with open(path) as fh:
            data = json.load(fh)
        players = data.get("nba", {}).get("players") or []
        return [p for p in players if p.get("id")]
    except Exception as exc:  # a present-but-corrupt file must fail the build,
        # not silently carry zero players (guard.py would block the deploy
        # anyway, but failing here names the cause in the build log).
        raise SystemExit(
            "site_data.json exists but could not be parsed ({}): {}\n"
            "Restore the file and re-run; rebuilding the player list from "
            "nothing would drop every /nba-players/ page.".format(path, exc)
        )


def published_preseason_filtered():
    """True if the published site_data.json was built with the preseason filter.

    The carry-over step re-injects published players not refreshed in this
    batch. On the first run after the preseason fix, those published records
    are still contaminated (their GP includes preseason games), so the
    carry-over must be skipped once: players then come only from the fresh
    regular-season-only recompute. Later runs carry over normally, because
    the published data already carries this marker.
    """
    path = os.path.join(DATA, "site_data.json")
    try:
        with open(path) as fh:
            return bool(json.load(fh).get("preseason_filtered"))
    except Exception:
        return False


def build_nba():
    events_path = os.path.join(DATA, "nba_events.json")
    try:
        events = json.load(open(events_path))
    except Exception as exc:
        raise SystemExit(
            "nba_events.json could not be read ({}): {}\n"
            "Restore the file and re-run; rebuilding the schedule from nothing "
            "would drop every dated game page.".format(events_path, exc)
        )
    if not events:
        raise SystemExit(
            "nba_events.json is empty ({}). Refusing to rebuild the schedule from "
            "nothing - restore the file and re-run.".format(events_path)
        )
    games, teams = [], {}
    for e in events:
        c = e["competitions"][0]
        # keep only real NBA-vs-NBA games (drop preseason exhibitions vs non-NBA clubs and undecided TBD slots)
        ids = []
        for t in c["competitors"]:
            tid = str(t["team"]["id"])
            ids.append(tid)
        if not all(x.isdigit() and 1 <= int(x) <= 30 for x in ids):
            continue
        dt = iso_utc_to_pht(e["date"])
        comp = {}
        for t in c["competitors"]:
            team = t["team"]
            side = t["homeAway"]
            recs = {r.get("type"): r.get("summary") for r in t.get("records", [])}
            comp[side] = {
                "id": str(team["id"]),
                "name": team.get("displayName") or team.get("name"),
                "short": team.get("shortDisplayName") or team.get("name"),
                "abbr": team.get("abbreviation", ""),
                "logo": team.get("logo", ""),
                "color": team.get("color", ""),
                "score": int(t["score"]) if str(t.get("score", "")).isdigit() else None,
                "sets": [int(l.get("displayValue")) for l in t.get("linescores", []) if str(l.get("displayValue", "")).isdigit()],
                "winner": bool(t.get("winner")),
                "record": recs.get("total", ""),
            }
            teams[comp[side]["id"]] = comp[side]
        status = e["status"]["type"]
        st = status["name"]
        if st == "STATUS_FINAL":
            state = "final"
        elif st in ("STATUS_IN_PROGRESS", "STATUS_HALFTIME"):
            state = "live"
        elif st in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_SUSPENDED"):
            state = "postponed"
        else:
            state = "scheduled"
        notes = c.get("notes") or e.get("notes") or []
        note = "; ".join(n.get("headline", "") for n in notes if isinstance(n, dict))
        bcast = []
        for b in c.get("broadcasts", []) or []:
            bcast.extend(b.get("names", []) or [])
        season = e.get("season", {})
        games.append({
            "id": str(e["id"]),
            "utc": e["date"],
            "date": dt.date().isoformat(),
            "time": dt.strftime("%H:%M"),
            "weekday": dt.strftime("%a"),
            "home": comp["home"],
            "away": comp["away"],
            "state": state,
            "detail": status.get("detail") or status.get("description", ""),
            "venue": (c.get("venue") or {}).get("fullName", ""),
            "city": (c.get("venue") or {}).get("address", {}).get("city", "") if c.get("venue") else "",
            "broadcast": sorted(set(bcast)),
            "note": note,
            "season_type": season.get("type"),
            "is_preseason": season.get("type") != 2,
            "season_year": season.get("year"),
        })
    # standings from finished games
    rec = defaultdict(lambda: {"w": 0, "l": 0, "pf": 0, "pa": 0, "gp": 0, "home_w": 0, "home_l": 0, "away_w": 0, "away_l": 0})
    for g in games:
        if g["state"] != "final":
            continue
        if g.get("season_type") != 2:
            continue  # regular season only; preseason (type 1) and playoffs (type 3) never count
        h, a = g["home"], g["away"]
        if h["score"] is None or a["score"] is None:
            continue
        for side, other, is_home in ((h, a, True), (a, h, False)):
            r = rec[side["id"]]
            r["gp"] += 1
            r["pf"] += side["score"]
            r["pa"] += other["score"]
            win = side["score"] > other["score"]
            if win:
                r["w"] += 1
                r["home_w" if is_home else "away_w"] += 1
            else:
                r["l"] += 1
                r["home_l" if is_home else "away_l"] += 1
    # conference by known team names
    east = {"Atlanta Hawks", "Boston Celtics", "Brooklyn Nets", "Charlotte Hornets", "Chicago Bulls",
            "Cleveland Cavaliers", "Detroit Pistons", "Indiana Pacers", "Miami Heat", "Milwaukee Bucks",
            "New York Knicks", "Orlando Magic", "Philadelphia 76ers", "Toronto Raptors", "Washington Wizards"}
    standings = {"east": [], "west": []}
    for tid, t in teams.items():
        r = rec.get(tid, {"w": 0, "l": 0, "pf": 0, "pa": 0, "gp": 0})
        gp = r["w"] + r["l"]
        row = {
            "id": tid, "name": t["name"], "abbr": t["abbr"], "logo": t["logo"],
            "w": r["w"], "l": r["l"], "gp": gp,
            "pct": round(r["w"] / gp, 3) if gp else None,
            "pf": r["pf"], "pa": r["pa"],
            "diff": round((r["pf"] - r["pa"]) / gp, 1) if gp else None,
        }
        (standings["east"] if t["name"] in east else standings["west"]).append(row)
    for k in standings:
        standings[k].sort(key=lambda x: (-(x["pct"] or 0), -(x["pf"] - x["pa"])))
        for i, row in enumerate(standings[k], 1):
            row["rank"] = i

    # players from summaries
    # Guard: a missing or thin snapshots/nba_summary/ directory must never wipe
    # the player set. Read what is there, then merge against what is already
    # published (see the carry-over step after the aggregation).
    summary_files = sorted(glob.glob(os.path.join(ROOT, "snapshots", "nba_summary", "*.json")))
    previous_players = load_existing_players()
    # Preseason boxscores must never feed player stats. The GitHub Actions
    # snapshot cache can resurrect deleted preseason files, so the filter is
    # applied here on every build (defense in depth), not just by deleting files.
    pre_ids = {str(e["id"]) for e in events if (e.get("season") or {}).get("type") != 2}
    summary_files = [f for f in summary_files
                     if os.path.basename(f)[:-5] not in pre_ids]
    if not summary_files:
        print(
            "[players] WARNING: no boxscore snapshots in snapshots/nba_summary/ - "
            "keeping {} players from the published site_data.json".format(len(previous_players))
        )
    players = {}
    for f in summary_files:
        try:
            js = json.load(open(f))
        except Exception:
            continue
        for tblock in js.get("boxscore", {}).get("players", []):
            team = tblock.get("team", {})
            stats = (tblock.get("statistics") or [{}])[0]
            labels = stats.get("labels") or []
            idx = {k: i for i, k in enumerate(labels)}
            for a in stats.get("athletes", []):
                if a.get("didNotPlay"):
                    continue
                ath = a.get("athlete", {})
                aid = str(ath.get("id"))
                if not aid:
                    continue
                p = players.setdefault(aid, {
                    "id": aid, "name": ath.get("displayName", ""), "short": ath.get("shortName", ""),
                    "headshot": (ath.get("headshot") or {}).get("href", ""),
                    "position": (ath.get("position") or {}).get("abbreviation", ""),
                    "team_id": str(team.get("id", "")), "team": team.get("displayName", ""),
                    "gp": 0, "gs": 0, "min": 0.0, "pts": 0, "reb": 0, "ast": 0, "stl": 0, "blk": 0,
                    "tov": 0, "pf": 0, "fgm": 0, "fga": 0, "tpm": 0, "tpa": 0, "ftm": 0, "fta": 0,
                    "last_date": "",
                })
                s = a.get("stats") or []
                def g(k):
                    i = idx.get(k)
                    return s[i] if i is not None and i < len(s) else None
                p["gp"] += 1
                p["gs"] += 1 if a.get("starter") else 0
                try:
                    p["min"] += float(g("MIN") or 0)
                except ValueError:
                    pass
                for key, col in (("pts", "PTS"), ("reb", "REB"), ("ast", "AST"), ("stl", "STL"),
                                 ("blk", "BLK"), ("tov", "TO"), ("pf", "PF")):
                    try:
                        p[key] += int(g(col) or 0)
                    except ValueError:
                        pass
                for key, col in (("fgm", "FG"), ("tpm", "3PT"), ("ftm", "FT")):
                    m_, a_ = parse_stat(g(col))
                    if m_ is not None:
                        p[key] += m_
                        p[key.replace("m", "a")] += (a_ or 0)
    plist = []
    for p in players.values():
        if p["gp"] < 6 or p["min"] / p["gp"] < 10:
            continue
        gp = p["gp"]
        p["mpg"] = round(p["min"] / gp, 1)
        p["ppg"] = round(p["pts"] / gp, 1)
        p["rpg"] = round(p["reb"] / gp, 1)
        p["apg"] = round(p["ast"] / gp, 1)
        p["spg"] = round(p["stl"] / gp, 1)
        p["bpg"] = round(p["blk"] / gp, 1)
        p["fgpct"] = round(p["fgm"] / p["fga"] * 100, 1) if p["fga"] else None
        p["tppct"] = round(p["tpm"] / p["tpa"] * 100, 1) if p["tpa"] else None
        p["ftpct"] = round(p["ftm"] / p["fta"] * 100, 1) if p["fta"] else None
        p["slug"] = slugify(p["name"])
        p["team_slug"] = slugify(p["team"])
        plist.append(p)

    # Carry over every player this run did not see. A normal daily update only
    # fetches the last day or two of boxscores, so a full-aggregation reading of
    # that would look like a 380-player collapse. Published players stay unless
    # this batch produced a fresher record for the same id.
    # Gate: on the first run after the preseason fix the published records are
    # still contaminated, so no carry-over at all (see published_preseason_filtered).
    previous_filtered = published_preseason_filtered()
    if previous_players and not previous_filtered:
        print(
            "[players] published site_data.json predates the preseason filter - "
            "skipping carry-over this run; players come only from the fresh "
            "regular-season-only recompute"
        )
    if previous_players and previous_filtered:
        refreshed = {p["id"] for p in plist}
        carried = [p for p in previous_players if p["id"] not in refreshed]
        if carried:
            plist.extend(carried)
            print(
                "[players] kept {} players from the published site_data.json "
                "(not in this fetch batch)".format(len(carried))
            )
    if not plist:
        print("[players] WARNING: player list is empty - player pages will not be built")

    plist.sort(key=lambda x: -x["ppg"])
    # attach standings record text to teams
    for k in ("east", "west"):
        for row in standings[k]:
            teams[row["id"]]["record"] = f"{row['w']}-{row['l']}"
            teams[row["id"]]["conf"] = k
            teams[row["id"]]["slug"] = slugify(row["name"])
    # backfill team metadata into every game (game dicts hold stale copies)
    for g in games:
        for side in ("home", "away"):
            t = teams.get(g[side]["id"])
            if not t:
                continue
            g[side]["slug"] = t.get("slug") or slugify(t["name"])
            g[side]["conf"] = t.get("conf", "")
            g[side]["record"] = t.get("record", "")
    return games, sorted(teams.values(), key=lambda t: t["name"]), standings, plist


# ---------------------------------------------------------------- PVL
def build_pvl():
    games = json.load(open(os.path.join(DATA, "pvl_games.json")))
    teams_meta = json.load(open(os.path.join(DATA, "teams_pvl.json")))
    players = json.load(open(os.path.join(DATA, "pvl_players_full.json")))["players"]
    for g in games:
        g["slug_home"] = slugify(g["home_name"])
        g["slug_away"] = slugify(g["away_name"])
        g["slug"] = f"{g['slug_home']}-vs-{g['slug_away']}-{g['date']}"
    # per-conference standings computed from played games
    confs = {}
    for g in games:
        confs.setdefault(g["conf_id"], {"name": g["conf_name"], "games": []})["games"].append(g)
    standings = {}
    for cid, c in confs.items():
        rows = defaultdict(lambda: {"w": 0, "l": 0, "sw": 0, "sl": 0, "pts": 0})
        for g in c["games"]:
            if not g["played"] or g["home_sets"] is None:
                continue
            hs, as_ = g["home_score"] or 0, g["away_score"] or 0
            if hs == as_:
                continue
            for side, other, is_home in ((g["home_code"], g["away_code"], True), (g["away_code"], g["home_code"], False)):
                f, a = (hs, as_) if is_home else (as_, hs)
                r = rows[side]
                r["sw"] += f
                r["sl"] += a
                if f > a:
                    r["w"] += 1
                    r["pts"] += 3 if f == 3 and a <= 1 else 2
                else:
                    r["l"] += 1
                    r["pts"] += 1 if f == 2 and a == 3 else 0
        out = []
        for code, r in rows.items():
            meta = teams_meta.get(code, {"name": code, "logo": ""})
            out.append({"code": code, "name": meta["name"], "logo": meta["logo"],
                        "w": r["w"], "l": r["l"], "pts": r["pts"], "sw": r["sw"], "sl": r["sl"],
                        "gp": r["w"] + r["l"],
                        "pct": round(r["w"] / (r["w"] + r["l"]), 3) if (r["w"] + r["l"]) else None})
        out.sort(key=lambda x: (-x["pts"], -x["w"], -(x["sw"] - x["sl"])))
        for i, row in enumerate(out, 1):
            row["rank"] = i
        standings[cid] = out
    teams = []
    for code, meta in teams_meta.items():
        tg = [g for g in games if code in (g["home_code"], g["away_code"])]
        if not tg:
            continue
        teams.append({"code": code, "name": meta["name"], "logo": meta["logo"],
                      "slug": slugify(meta["name"]), "games": len(tg),
                      "first": min(g["date"] for g in tg), "last": max(g["date"] for g in tg)})
    teams.sort(key=lambda t: t["name"])
    codes_with_pages = {t["code"] for t in teams}
    for p in players:
        meta = teams_meta.get(p["code"])
        if meta:
            p["team"] = meta["name"]
        p["slug_team"] = slugify(p["team"])
        p["has_team_page"] = p["code"] in codes_with_pages
    return games, teams, standings, players


def main():
    nba_games, nba_teams, nba_stand, nba_players = build_nba()
    pvl_games, pvl_teams, pvl_stand, pvl_players = build_pvl()
    out = {
        "generated": datetime.datetime.now(PHT).strftime("%Y-%m-%d %H:%M PHT"),
        "season": SEASON_LABEL,
        # NBA standings, H2H and player stats count regular-season games only
        # (season_type == 2); preseason and playoff games never count.
        "preseason_filtered": True,
        "nba": {"games": nba_games, "teams": nba_teams, "standings": nba_stand, "players": nba_players},
        "pvl": {"games": pvl_games, "teams": pvl_teams, "standings": pvl_stand, "players": pvl_players},
    }
    json.dump(out, open(os.path.join(DATA, "site_data.json"), "w"), ensure_ascii=False)
    print("NBA games", len(nba_games), "final", sum(1 for g in nba_games if g["state"] == "final"),
          "teams", len(nba_teams), "players", len(nba_players))
    print("NBA standings east", len(nba_stand["east"]), "west", len(nba_stand["west"]))
    print("PVL games", len(pvl_games), "teams", len(pvl_teams), "players", len(pvl_players),
          "confs", len(pvl_stand))
    print("NBA date range", min(g["date"] for g in nba_games), max(g["date"] for g in nba_games))
    print("size MB", round(os.path.getsize(os.path.join(DATA, "site_data.json")) / 1e6, 1))


if __name__ == "__main__":
    main()
