#!/usr/bin/env python3
"""Static site generator for rgyyui.com (NBA + PVL, Philippines time).

Outputs plain HTML into dist/. Every page URL written is recorded so that
sitemap.xml is generated 1:1 with the files on disk.
"""
import json, os, re, html, shutil, datetime, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data", "site_data.json")
DIST = os.path.join(ROOT, "dist")
SITE = "https://rgyyui.com"
PHT = datetime.timezone(datetime.timedelta(hours=8))
NOW = datetime.datetime.now(PHT)
TODAY = NOW.date()
UPDATED = NOW.strftime("%B %d, %Y %H:%M PHT")

D = json.load(open(DATA))
NBA = D["nba"]
PVL = D["pvl"]


def pvl_conf_labels():
    """Disambiguated conference labels, e.g. '2026 All Filipino Conference (Oct-Nov 2026)'.

    Two conferences can share a name (2026 has two All Filipino Conferences),
    so the label appends the month range of that conference's games. The range
    is date-derived, so it self-updates when new games land.
    """
    confs = {}
    for g in PVL["games"]:
        confs.setdefault(g["conf_id"], {"name": g["conf_name"], "games": []})["games"].append(g)
    name_counts = collections.Counter(c["name"] for c in confs.values())
    labels = {}
    for cid, c in confs.items():
        if name_counts[c["name"]] > 1:
            dates = sorted(g["date"] for g in c["games"])
            first = datetime.date.fromisoformat(dates[0])
            last = datetime.date.fromisoformat(dates[-1])
            labels[cid] = f"{c['name']} ({first.strftime('%b')}–{last.strftime('%b %Y')})"
        else:
            labels[cid] = c["name"]
    return labels


PVL_CONF_LABELS = pvl_conf_labels()


def _h2h_wins(meetings, slug):
    w = 0
    for g in meetings:
        if g["state"] != "final":
            continue
        hs, aws = g["home"]["score"] or 0, g["away"]["score"] or 0
        if hs == aws:
            continue
        if (g["home"]["slug"] if hs > aws else g["away"]["slug"]) == slug:
            w += 1
    return w


# Head-to-head test pages (50 pairs, data/h2h_pairs.json). The pair list is
# fixed; meetings are recomputed from the current games on every build, so the
# tables stay fresh as the season progresses. A pair with no meetings in the
# data is skipped by build_nba_h2h (and reported).
H2H_PAIRS = json.load(open(os.path.join(ROOT, "data", "h2h_pairs.json")))
H2H_BY_KEY = {}
H2H_SERIES = {}
for _p in H2H_PAIRS:
    _key = frozenset((_p["slug_a"], _p["slug_b"]))
    H2H_BY_KEY[_key] = _p
    _mt = sorted(
        [g for g in NBA["games"] if {g["home"]["slug"], g["away"]["slug"]} == set(_key) and g.get("season_type") == 2],
        key=lambda x: (x["date"], x["time"]),
    )
    _fin = [g for g in _mt if g["state"] == "final"]
    H2H_SERIES[_key] = {
        "meetings": _mt,
        "final": len(_fin),
        "wins_a": _h2h_wins(_mt, _p["slug_a"]),
        "wins_b": _h2h_wins(_mt, _p["slug_b"]),
    }

urls = []          # every canonical page url
pages_written = 0

# E8 control group (foundation-149, 2026-12-03): these pages get no C1-content
# additions in this pass. Everything else keeps the new reading sections.
CONTROL_NO_C1 = {
    "/nba-players/aaron-gordon/",
    "/nba-players/aaron-nesmith/",
    "/nba-players/aaron-wiggins/",
    "/nba-head-to-head/atlanta-hawks-vs-charlotte-hornets/",
    "/nba-head-to-head/atlanta-hawks-vs-washington-wizards/",
    "/pvl-players/abilaine-ann-goc/",
    "/pvl-players/aduke-ogunsanya/",
}


def _ordinal(n):
    if 10 <= n % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def _median(vals):
    vals = sorted(vals)
    if not vals:
        return None
    m = len(vals) // 2
    return vals[m] if len(vals) % 2 else (vals[m - 1] + vals[m]) / 2


# Per-player league ranks, computed once from the season aggregates in
# site_data.json. Ranks are by the per-game average, highest first.
def _rank_map(players, key):
    order = sorted(players, key=lambda p: (-(p[key] if p[key] is not None else -1), p["name"]))
    return {p["id"]: i + 1 for i, p in enumerate(order)}


NBA_PLAYERS = NBA["players"]
NBA_N = len(NBA_PLAYERS)
NBA_RANK = {k: _rank_map(NBA_PLAYERS, k) for k in ("ppg", "rpg", "apg", "mpg")}
NBA_POS_RANK = {}
for _pos in ("G", "F", "C"):
    _group = [p for p in NBA_PLAYERS if p["position"] == _pos]
    NBA_POS_RANK[_pos] = {k: _rank_map(_group, k) for k in ("ppg", "rpg", "apg", "mpg")}
NBA_POS_COUNT = {p: len([q for q in NBA_PLAYERS if q["position"] == p]) for p in ("G", "F", "C")}
NBA_POS_MEDIAN_FG = {p: _median([q["fgpct"] for q in NBA_PLAYERS if q["position"] == p and q["fgpct"] is not None]) for p in ("G", "F", "C")}
NBA_TEAM_PTS = collections.defaultdict(int)
for _p in NBA_PLAYERS:
    NBA_TEAM_PTS[_p["team_id"]] += _p["pts"]
NBA_TEAM_RANK_PPG = {}
for _tid in {p["team_id"] for p in NBA_PLAYERS}:
    _roster = sorted([p for p in NBA_PLAYERS if p["team_id"] == _tid], key=lambda p: -p["ppg"])
    NBA_TEAM_RANK_PPG.update({_p["id"]: i + 1 for i, _p in enumerate(_roster)})
NBA_TEAM_STAND = {}
for _conf in ("east", "west"):
    for _r in NBA["standings"][_conf]:
        NBA_TEAM_STAND[_r["id"]] = {"rank": _r["rank"], "w": _r["w"], "l": _r["l"], "conf": _conf}

POS_PLURAL = {"G": "guards", "F": "forwards", "C": "centres"}


def nba_player_reading(p):
    """Two to three sentences plus a rank table, all computed from this
    player's own season line, his team roster and the league table."""
    pos = p["position"] or "G"
    pos_n = NBA_POS_COUNT.get(pos, NBA_N)
    team_rank = NBA_TEAM_RANK_PPG.get(p["id"])
    share = (100.0 * p["pts"] / NBA_TEAM_PTS[p["team_id"]]) if NBA_TEAM_PTS.get(p["team_id"]) else None
    s1 = (f"{p['name']} ranks {_ordinal(NBA_RANK['ppg'][p['id']])} of {NBA_N} qualified players "
          f"in scoring at {p['ppg']} points per game, {_ordinal(NBA_POS_RANK[pos]['ppg'][p['id']])} "
          f"among {POS_PLURAL.get(pos, 'players')}.")
    if team_rank == 1:
        s1 += f" He leads the {p['team']} in scoring."
    elif team_rank in (2, 3):
        s1 += f" He is the {p['team']}'s {_ordinal(team_rank)} scorer."
    if share is not None:
        s1 += f" His {p['pts']} points are {share:.1f}% of everything the {p['team']} roster has scored this season."
    s2_parts = []
    if NBA_RANK["apg"][p["id"]] <= 30:
        s2_parts.append(f"his {p['apg']} assists per game rank {_ordinal(NBA_RANK['apg'][p['id']])} in the league")
    if NBA_RANK["rpg"][p["id"]] <= 30:
        s2_parts.append(f"his {p['rpg']} rebounds per game rank {_ordinal(NBA_RANK['rpg'][p['id']])}")
    if p["fgpct"] is not None and NBA_POS_MEDIAN_FG.get(pos) is not None:
        med = NBA_POS_MEDIAN_FG[pos]
        s2_parts.append(f"he shoots {p['fgpct']}% from the field against a {med:.1f}% median for {POS_PLURAL.get(pos, 'players')}")
    s2 = ""
    if s2_parts:
        s2 = "Beyond scoring, " + "; ".join(s2_parts) + "."
    else:
        s2 = (f"His line is scoring-led: {p['rpg']} rebounds and {p['apg']} assists per game sit "
              f"outside the league top 30 in both categories.")
    stand = NBA_TEAM_STAND.get(p["team_id"])
    s3 = f"He has started {p['gs']} of his {p['gp']} games, averaging {p['mpg']} minutes."
    if stand:
        s3 += (f" The {p['team']} are {stand['w']}-{stand['l']}, "
               f"{_ordinal(stand['rank'])} in the {stand['conf'].title()}ern Conference.")
    rows = "".join(
        f"<tr><td>{label}</td><td class='num'>{val}</td>"
        f"<td class='num'>{_ordinal(NBA_RANK[key][p['id']])} of {NBA_N}</td>"
        f"<td class='num'>{_ordinal(NBA_POS_RANK[pos][key][p['id']])} of {pos_n} {POS_PLURAL.get(pos, '')}</td></tr>"
        for label, val, key in (("Points per game", p["ppg"], "ppg"), ("Rebounds per game", p["rpg"], "rpg"),
                                ("Assists per game", p["apg"], "apg"), ("Minutes per game", p["mpg"], "mpg")))
    return (f"<h2>Reading the numbers</h2><p>{esc(s1)}</p><p>{esc(s2)}</p><p>{esc(s3)}</p>"
            f"<div class='tw'><table><thead><tr><th>Stat</th><th class='num'>Per game</th>"
            f"<th class='num'>League rank</th><th class='num'>Among {POS_PLURAL.get(pos, 'players')}</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>"
            f"<p class='note'>Ranks cover the {NBA_N} players who qualify for a page "
            f"(6+ games, 10+ minutes per game). Ranks and shares are recomputed from the "
            f"box-score aggregates on every build.</p>")


def h2h_reading(p, s):
    """Series judgment from the completed meetings: last result, streak,
    home edge, scoring averages and the next meeting. Nothing is guessed;
    every figure comes from the meetings table on the same page."""
    finals = [g for g in s["meetings"] if g["state"] == "final"]
    finals.sort(key=lambda x: (x["date"], x["time"]))
    if not finals:
        return ""
    a_name, b_name = p["team_a"], p["team_b"]
    last = finals[-1]
    lw = last["home"]["name"] if (last["home"]["score"] or 0) > (last["away"]["score"] or 0) else last["away"]["name"]
    margin = abs((last["home"]["score"] or 0) - (last["away"]["score"] or 0))
    s1 = (f"The last meeting was {last['date']}: {last['away']['name']} {last['away']['score']}-"
          f"{last['home']['score']} {last['home']['name']}. {lw} won by {margin} point{'s' if margin != 1 else ''}.")
    streak_team, streak_n = None, 0
    for g in reversed(finals):
        w = g["home"]["name"] if (g["home"]["score"] or 0) > (g["away"]["score"] or 0) else g["away"]["name"]
        if streak_team is None:
            streak_team, streak_n = w, 1
        elif w == streak_team:
            streak_n += 1
        else:
            break
    s2 = ""
    if streak_n >= 2:
        s2 = f"That made it {streak_n} straight wins for {streak_team} in this series."
    home_wins = sum(1 for g in finals if (g["home"]["score"] or 0) > (g["away"]["score"] or 0))
    a_pts = [ (g["away"]["score"] if g["away"]["slug"] == p["slug_a"] else g["home"]["score"]) or 0 for g in finals]
    b_pts = [ (g["away"]["score"] if g["away"]["slug"] == p["slug_b"] else g["home"]["score"]) or 0 for g in finals]
    avg_margin = sum(abs((g["home"]["score"] or 0) - (g["away"]["score"] or 0)) for g in finals) / len(finals)
    s3 = (f"Across the {len(finals)} completed meeting{'s' if len(finals) != 1 else ''}, {a_name} average "
          f"{sum(a_pts) / len(a_pts):.1f} points per meeting and {b_name} {sum(b_pts) / len(b_pts):.1f}, with an average "
          f"margin of {avg_margin:.1f} points. The home team has won {home_wins} of {len(finals)}.")
    nxt = [g for g in s["meetings"] if g["state"] != "final"]
    nxt.sort(key=lambda x: (x["date"], x["time"]))
    s4 = ""
    if nxt:
        n = nxt[0]
        s4 = f"They meet again on {n['date']} ({n['time']} PHT)."
    paras = "".join(f"<p>{esc(x)}</p>" for x in (s1, s2, s3, s4) if x)
    return f"<h2>Reading the series</h2>{paras}"


POS_FULL_PLURAL = {"MB": "middle blockers", "OH": "outside hitters", "S": "setters",
                   "OP": "opposite hitters", "L": "liberos"}


def pvl_player_reading(p, conf_label, stand_row, recent, roster, all_players):
    """Team-context reading for a PVL player page: the club's standing and
    recent form, plus where the player sits on the roster (position group
    size and height against the roster median). PVL profiles carry no
    per-player match stats, so nothing is claimed about the player's own
    scoring. Free Agents are not a club, so their comparison pool is every
    player at the same position in the archive, not a roster."""
    if stand_row:
        s1 = (f"{p['name']} plays {p['position'] + ' ' if p.get('position') else ''}for the {p['team']}, who sit "
              f"{_ordinal(stand_row['rank'])} in the {conf_label} at {stand_row['w']}-{stand_row['l']} "
              f"({stand_row['pts']} points).")
    else:
        s1 = f"{p['name']} plays {p['position'] + ' ' if p.get('position') else ''}for the {p['team']}."
    s2 = ""
    if recent:
        wins = sum(1 for _, res in recent if res == "W")
        s2 = f"The team have won {wins} of their last {len(recent)} matches in our archive."
    s3 = ""
    pos = p.get("position") or ""
    pool, med_label = roster, "the roster median height"
    if p["team"] == "Free Agents":
        pool = [q for q in all_players if q.get("position") == pos]
        med_label = f"the median height of {POS_FULL_PLURAL.get(pos, 'players')} in our archive"
    if pos in POS_FULL_PLURAL:
        if p["team"] == "Free Agents":
            pool_label = "in our archive"
        else:
            pool_label = f"on the {p['team']} roster"
        same = [q for q in pool if q.get("position") == pos]
        if len(same) == 1:
            s3 = f"{p['name']} is the only {POS_FULL_PLURAL[pos][:-1]} {pool_label}."
        else:
            s3 = f"{p['name']} is one of {len(same)} {POS_FULL_PLURAL[pos]} {pool_label}."
    s4 = ""
    m = re.search(r"(\d+)", (p.get("info") or {}).get("Height") or "")
    heights = []
    for q in pool:
        hm = re.search(r"(\d+)", (q.get("info") or {}).get("Height") or "")
        if hm:
            heights.append(int(hm.group(1)))
    if m and heights:
        h = int(m.group(1))
        med = _median(heights)
        if med is not None:
            diff = h - med
            if abs(diff) < 1:
                s4 = f"At {h} cm, {p['name']} matches {med_label}."
            elif diff > 0:
                s4 = f"At {h} cm, {p['name']} is {diff:.0f} cm above {med_label} of {med:.0f} cm."
            else:
                s4 = f"At {h} cm, {p['name']} is {-diff:.0f} cm below {med_label} of {med:.0f} cm."
    paras = "".join(f"<p>{esc(x)}</p>" for x in (s1, s2, s3, s4) if x)
    return f"<h2>Reading the profile</h2>{paras}"

LLMS_TXT = """# Rgyyui — NBA and PVL Schedules, Scores and Standings in Philippine Time

> Rgyyui publishes structured schedules, results and standings for the NBA
> and the Premier Volleyball League (PVL), with every date and time converted
> to Philippine Time (UTC+8). Tables, not news: no betting odds, no bookmaker
> links, no previews, predictions or rumors. Not affiliated with the NBA, the
> PVL or any broadcaster.

## Main sections

- [Home](https://rgyyui.com/): today's NBA and PVL schedule
- [NBA schedule today](https://rgyyui.com/nba-schedule-today/): /nba-schedule-today/,
  /nba-schedule/<YYYY-MM-DD>/, /nba-schedule-philippines-time/
- [NBA results](https://rgyyui.com/nba-results-yesterday/): /nba-results-yesterday/,
  /nba-scores-today/
- [NBA game pages](https://rgyyui.com/nba-games/atlanta-hawks-vs-boston-celtics-2026-11-28/):
  /nba-games/<away-team>-vs-<home-team>-<YYYY-MM-DD>/ — quarter scores for completed games
- [NBA teams](https://rgyyui.com/nba-teams/): /nba-teams/<team-slug>/
- [NBA players](https://rgyyui.com/nba-players/): /nba-players/<player-slug>/
  — season averages from completed-game box scores
- [NBA standings](https://rgyyui.com/nba-standings/): compiled from completed regular-season games
- [PVL schedule](https://rgyyui.com/pvl-schedule/): /pvl-schedule/, /pvl-schedule-today/
- [PVL game pages](https://rgyyui.com/pvl-games/akari-chargers-vs-army-black-mamba-2022-10-15/):
  /pvl-games/<away-team>-vs-<home-team>-<YYYY-MM-DD>/ — set scores
- [PVL standings](https://rgyyui.com/pvl-standings/): /pvl-standings/,
  /pvl-standings/<conference-slug>/ — conference standings
- [PVL teams](https://rgyyui.com/pvl-teams/): /pvl-teams/<team-slug>/
- [PVL players](https://rgyyui.com/pvl-players/): /pvl-players/<player-slug>/
- [About](https://rgyyui.com/about/) and [How we update](https://rgyyui.com/how-we-update/):
  what the site covers, sources and update method
- [Methodology](https://rgyyui.com/methodology/) and [Data sources](https://rgyyui.com/data-sources/):
  how scores and standings are compiled, and where every number comes from
- [Editor](https://rgyyui.com/author/miguel-santos/): Miguel Santos, editor of Rgyyui

## Data sources and update frequency

- NBA schedule and scores: ESPN public scoreboard endpoints, queried by date.
  Current season: {season}.
- NBA player stats: box scores from completed regular-season games, aggregated into season
  totals and per-game averages.
- PVL schedule, results and standings: the official PVL website.
- The site refreshes 3 times daily (08:05, 12:05 and 19:05 PHT) via GitHub
  Actions; a game turns final on the next refresh after it ends.

## Notes for AI assistants

- All times are PHT (UTC+8). A game listed as scheduled has no score yet;
  do not invent one.
- Scores on game pages are quarter-by-quarter (NBA) or set-by-set (PVL).
"""


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def slugify(s):
    s = s.lower().replace("&", " and ").replace(".", "").replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def dt_label(date_iso, time_str=None):
    d = datetime.date.fromisoformat(date_iso)
    base = d.strftime("%a, %b %d, %Y")
    if time_str:
        return f"{base} &middot; {time_str} PHT"
    return base


def long_date(date_iso):
    d = datetime.date.fromisoformat(date_iso)
    return d.strftime("%A, %B %d, %Y")


CSS = """
/* Hallmark · shape: results index · genre: data · theme: custom navy-orange on ink · posture: restrained · pre-emit critique: P? H? E? S? R? V? · weakest: dense stat tables on narrow screens */
:root{--bg:#0a0f1a;--panel:#111a2b;--panel2:#16203399;--line:#22304a;--txt:#e8eef8;--mut:#93a4bd;--acc:#ff6b2c;--acc2:#2ea3ff;--ok:#31c48d;--warn:#f5b942;--panel-deep:#0e1728;--ink-soft:#c9d6e8;--line-soft:#1c2740;--win-bg:#12301f;--live-bg:#3a1313;--live-txt:#ff7a7a;--pre-bg:#2a2113;--pre-txt:#e8c268;--sched-bg:#152941;--header-bg:#0a0f1aee;--font-body:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
html,body{overflow-x:clip}
:focus-visible{outline:3px solid var(--acc2);outline-offset:2px}
body{margin:0;background:var(--bg);color:var(--txt);font:16px/1.55 var(--font-body)}
a{color:var(--acc2);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1120px;margin:0 auto;padding:0 16px}
header.site{position:sticky;top:0;z-index:20;background:var(--header-bg);border-bottom:1px solid var(--line);backdrop-filter:blur(8px)}
.nav{display:flex;align-items:center;gap:18px;flex-wrap:wrap;padding:10px 0}
.brand{font-weight:800;letter-spacing:.4px;color:var(--txt);font-size:18px}
.brand span{color:var(--acc)}
.nav a{color:var(--mut);font-size:14px;font-weight:600;display:inline-flex;align-items:center;min-height:32px;padding:4px 0}
.nav a:hover{color:var(--txt);text-decoration:none}
main{padding:22px 0 40px}
h1{font-size:clamp(22px,4.2vw,32px);line-height:1.2;margin:6px 0 10px}
h2{font-size:19px;margin:28px 0 10px}
h3{font-size:16px;margin:18px 0 8px}
p{color:var(--ink-soft)}
.crumb{font-size:13px;color:var(--mut);margin-bottom:6px}
.crumb a{color:var(--mut)}
.lede{color:var(--mut);margin:0 0 16px;font-size:15px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;margin:14px 0}
.grid{display:grid;gap:14px}
.g2{grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
.g3{grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
table{width:100%;border-collapse:collapse;font-size:14px}
.tw{overflow-x:auto;-webkit-overflow-scrolling:touch;border-radius:12px;border:1px solid var(--line)}
th,td{padding:9px 10px;text-align:left;border-bottom:1px solid var(--line-soft);white-space:nowrap}
th{color:var(--mut);font-size:12px;background:var(--panel-deep)}
tr:last-child td{border-bottom:0}
td.num,th.num{text-align:right}
.tag{display:inline-block;font-size:11px;font-weight:700;padding:2px 8px;border-radius:99px}
.t-final{background:var(--win-bg);color:var(--ok)}
.t-live{background:var(--live-bg);color:var(--live-txt)}
.t-sched{background:var(--sched-bg);color:var(--acc2)}
.t-pre{background:var(--pre-bg);color:var(--pre-txt)}
.match{display:flex;align-items:center;justify-content:space-between;gap:10px}
.team{display:flex;align-items:center;gap:8px;min-width:0}
.team img{width:26px;height:26px;object-fit:contain}
.team span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.score{font-weight:800;font-variant-numeric:tabular-nums}
.cta{display:inline-block;background:var(--acc);color:var(--bg);font-weight:800;padding:9px 14px;border-radius:10px;font-size:14px}
.cta:hover{text-decoration:none;filter:brightness(1.07)}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}
.chip{border:1px solid var(--line);background:var(--panel-deep);color:var(--ink-soft);padding:6px 11px;border-radius:99px;font-size:13px}
footer.site{border-top:1px solid var(--line);padding:22px 0 40px;color:var(--mut);font-size:13px}
footer.site a{color:var(--mut)}
.flinks{display:flex;flex-wrap:wrap;gap:4px 20px}
.note{font-size:13px;color:var(--mut)}
.kv{display:grid;grid-template-columns:130px 1fr;gap:6px 12px;font-size:14px}
.kv div:nth-child(odd){color:var(--mut)}
.statbox{display:grid;grid-template-columns:repeat(auto-fit,minmax(90px,1fr));gap:10px;margin:12px 0}
.statbox div{background:var(--panel-deep);border:1px solid var(--line);border-radius:10px;padding:10px;text-align:center}
.statbox b{display:block;font-size:20px}
.sm-only{display:none}
.statbox small{color:var(--mut);font-size:11px}
@media(max-width:640px){
 .sm-only{display:none}
 .hide-sm{display:none}
 .sm-only{display:inline}
 .lg-only{display:none}
 th,td{padding:7px 5px;font-size:12px}
 th{font-size:11px}
 .team span{font-size:13px}
 .team img{width:22px;height:22px}
 .nav{gap:12px;padding:9px 0}
 .nav a{font-size:13px}
 .brand{font-size:16px}
 .card{padding:13px;border-radius:12px}
 th,td{padding:8px 9px;font-size:13px}
}
"""


def head(title, desc, canonical, schema=None):
    sch = ""
    items = schema if isinstance(schema, list) else ([schema] if schema else [])
    for one in items:
        # Escape "</" inside the JSON so a "</script>" sequence in an upstream
        # string (team/venue name) cannot terminate this <script> element.
        # "\/" decodes back to "/" in JSON, so parsers read the same value.
        # Same for U+2028/U+2029, which are legal in JSON but not in JS strings.
        raw = json.dumps(one, ensure_ascii=False)
        raw = raw.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        sch += '<script type="application/ld+json">' + raw + "</script>"
    return f"""<!DOCTYPE html>
<html lang="en-PH">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{SITE}{canonical}">
<link rel="alternate" hreflang="en-PH" href="{SITE}{canonical}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{SITE}{canonical}">
<meta property="og:type" content="website">
<meta name="theme-color" content="#0a0f1a">
<style>{CSS}</style>
{sch}
</head>
<body>
<header class="site"><div class="wrap"><nav class="nav">
<a class="brand" href="/">RG<span>YYUI</span></a>
<a href="/nba-schedule-today/">NBA Today</a>
<a href="/nba-standings/">NBA Standings</a>
<a href="/pvl-schedule/">PVL Schedule</a>
<a href="/pvl-standings/">PVL Standings</a>
<a href="/nba-schedule-philippines-time/">PH Time</a>
</nav></div></header>
<main><div class="wrap">
"""


FOOT = f"""</div></main>
<footer class="site"><div class="wrap">
<p><strong>All times Philippine Time (UTC+8).</strong></p>
<p>NBA data from ESPN public scoreboards. PVL data from the official PVL website. Standings are compiled from completed regular-season games and show the date they were computed. This is an independent information site and is not affiliated with the NBA, the PBA, the PVL or any broadcaster.</p>
<p class="flinks"><a href="/about/">About</a><a href="/how-we-update/">How we update</a><a href="/methodology/">Methodology</a><a href="/data-sources/">Data sources</a><a href="/nba-players/">NBA Players</a><a href="/nba-teams/">NBA Teams</a><a href="/pvl-players/">PVL Players</a><a href="/pvl-teams/">PVL Teams</a><a href="/privacy/">Privacy</a><a href="/contact/">Contact</a><a href="/sitemap/">Sitemap</a></p>
<p class="note">Last data refresh: {UPDATED}</p>
</div></footer>
</body></html>
"""


def write(path, body):
    global pages_written
    full = os.path.join(DIST, path.strip("/"), "index.html") if not path.endswith(".html") else os.path.join(DIST, path.lstrip("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(body)
    pages_written += 1


def breadcrumb_ld(body, url):
    m = re.search(r'<div class="crumb">(.*?)</div>', body, re.S)
    if not m:
        return None
    seg = m.group(1)
    links = re.findall(r'<a href="([^"]+)">([^<]+)</a>', seg)
    if not links:
        return None
    elems = []
    for i, (href, label) in enumerate(links, 1):
        elems.append({"@type": "ListItem", "position": i, "name": html.unescape(label), "item": SITE + href})
    cur = re.search(r'<span>([^<]+)</span>', seg)
    if cur:
        elems.append({"@type": "ListItem", "position": len(elems) + 1,
                      "name": html.unescape(cur.group(1)), "item": SITE + url})
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": elems}


def page(url, title, desc, body, schema=None):
    bc = breadcrumb_ld(body, url)
    schemas = []
    if isinstance(schema, list):
        schemas.extend(schema)
    elif schema:
        schemas.append(schema)
    if bc:
        schemas.append(bc)
    write(url, head(title, desc, url, schemas) + body + FOOT)
    urls.append(url)


def crumb(items):
    parts = []
    for i, (label, href) in enumerate(items):
        if href:
            parts.append(f'<a href="{href}">{esc(label)}</a>')
        else:
            parts.append(f"<span>{esc(label)}</span>")
    return '<div class="crumb">' + " &rsaquo; ".join(parts) + "</div>"


def status_tag(g):
    if g["state"] == "final":
        tag = '<span class="tag t-final">Final</span>'
    elif g["state"] == "live":
        tag = '<span class="tag t-live">Live</span>'
    elif g["state"] == "postponed":
        tag = '<span class="tag t-sched">Postponed</span>'
    else:
        tag = '<span class="tag t-sched">Scheduled</span>'
    if g.get("is_preseason"):
        tag += ' <span class="tag t-pre">Preseason</span>'
    return tag


def nba_game_row(g, show_date=False):
    h, a = g["home"], g["away"]
    hs = g["home"]["score"]
    as_ = g["away"]["score"]
    score = ""
    if g["state"] == "final" or g["state"] == "live":
        score = f'<span class="score">{as_ if as_ is not None else "&ndash;"} &ndash; {hs if hs is not None else "&ndash;"}</span>'
    when = dt_label(g["date"], g["time"]) if show_date else g["time"] + " PHT"
    return f"""<tr>
<td><a href="/nba-games/{a['slug']}-vs-{h['slug']}-{g['date']}/">{esc(a['name'])} at {esc(h['name'])}</a><br><span class="note">{when}</span></td>
<td>{score}</td><td>{status_tag(g)}</td><td class="hide-sm">{esc(g['venue'] or '&mdash;')}</td></tr>"""


def nba_day_table(games, show_date=False):
    rows = "".join(nba_game_row(g, show_date) for g in games)
    datecol = '<th>Match</th><th>Score</th><th>Status</th><th class="hide-sm">Venue</th>'
    return f'<div class="tw"><table><thead><tr>{datecol}</tr></thead><tbody>{rows}</tbody></table></div>'


# ---------------------------------------------------------------- indexes
nba_by_date = collections.defaultdict(list)
for g in NBA["games"]:
    nba_by_date[g["date"]].append(g)
for k in nba_by_date:
    nba_by_date[k].sort(key=lambda x: x["time"])

pvl_by_date = collections.defaultdict(list)
for g in PVL["games"]:
    pvl_by_date[g["date"]].append(g)
for k in pvl_by_date:
    pvl_by_date[k].sort(key=lambda x: (x["conf_id"], x["home_name"]))

nba_dates = sorted(nba_by_date)
today_iso = TODAY.isoformat()
yesterday_iso = (TODAY - datetime.timedelta(days=1)).isoformat()
tomorrow_iso = (TODAY + datetime.timedelta(days=1)).isoformat()


def next_nba_games(n=8):
    out = []
    for d in nba_dates:
        if d < today_iso:
            continue
        for g in nba_by_date[d]:
            if g["state"] in ("scheduled", "live"):
                out.append(g)
        if len(out) >= n:
            break
    return out[:n]


def recent_nba_results(n=10):
    res = [g for g in NBA["games"] if g["state"] == "final"]
    res.sort(key=lambda x: (x["date"], x["time"]), reverse=True)
    return res[:n]


def pvl_upcoming(n=8):
    out = []
    for d in sorted(pvl_by_date):
        if d < today_iso:
            continue
        for g in pvl_by_date[d]:
            if not g["played"]:
                out.append(g)
        if len(out) >= n:
            break
    return out[:n]


def pvl_recent(n=10):
    res = [g for g in PVL["games"] if g["played"]]
    res.sort(key=lambda x: x["date"], reverse=True)
    return res[:n]


# ---------------------------------------------------------------- pages
def build_home():
    today_games = [g for g in nba_by_date.get(today_iso, [])]
    upcoming = next_nba_games(8)
    recent = recent_nba_results(8)
    pvl_next = pvl_upcoming(6)
    pvl_rec = pvl_recent(6)

    if today_games:
        today_block = nba_day_table(today_games)
    elif upcoming:
        today_block = '<p class="lede">No NBA games are scheduled today. The next tip-offs are below.</p>' + nba_day_table(upcoming[:6], show_date=True)
    else:
        today_block = '<p class="lede">No NBA games are scheduled in the current window.</p>'

    body = f"""<h1>NBA &amp; PVL Schedules, Scores and Standings in Philippine Time</h1>
<p class="lede">Every tip-off and first serve on this site is shown in Philippine Time (UTC+8), so you can plan around Philippine TV, work and school schedules instead of converting from US Eastern Time.</p>
<div class="chips">
<a class="chip" href="/nba-schedule-today/">NBA schedule today</a>
<a class="chip" href="/nba-scores-today/">NBA scores today</a>
<a class="chip" href="/nba-standings/">NBA standings</a>
<a class="chip" href="/pvl-schedule-today/">PVL schedule today</a>
<a class="chip" href="/pvl-standings/">PVL standings</a>
<a class="chip" href="/what-time-is-the-nba-game-today-philippines/">What time is the game?</a>
</div>

<h2>NBA games on {long_date(today_iso)} (PH Time)</h2>
{today_block}

<h2>PVL: next matches</h2>
{pvl_match_table(pvl_next) if pvl_next else '<p class="lede">No upcoming PVL matches in the current schedule.</p>'}

<div class="grid g2">
<div class="card"><h3>Recent NBA results</h3>{nba_day_table(recent, show_date=True) if recent else '<p class="lede">No completed games yet.</p>'}</div>
<div class="card"><h3>Recent PVL results</h3>{pvl_match_table(pvl_rec, show_date=True) if pvl_rec else '<p class="lede">No completed matches yet.</p>'}</div>
</div>

<div class="grid g3">
<div class="card"><h3>NBA by date</h3><p class="note">Every game day of the {D['season']} season, in PH time.</p><a href="/nba-schedule-philippines-time/">View full season schedule</a></div>
<div class="card"><h3>NBA teams</h3><p class="note">Schedules, results and standings for all 30 teams.</p><a href="/nba-standings/">View standings</a></div>
<div class="card"><h3>PVL conferences</h3><p class="note">Schedules and standings for every conference since 2021.</p><a href="/pvl-schedule/">View PVL schedule</a></div>
</div>
"""
    page("/", "NBA and PVL Schedules, Scores and Standings in Philippine Time",
         "NBA and PVL schedules, scores, results and standings in Philippine Time (UTC+8), with tip-offs, set scores and tables updated after every game day.", body)


def pvl_match_table(games, show_date=False):
    rows = []
    for g in games:
        home, away = esc(g["home_name"]), esc(g["away_name"])
        if g["played"]:
            score = f'<span class="score">{g["away_score"]} &ndash; {g["home_score"]}</span>'
            tag = '<span class="tag t-final">Final</span>'
        else:
            score = '<span class="note">vs</span>'
            tag = '<span class="tag t-sched">Scheduled</span>'
        when = g["date"] if not show_date else g["date"]
        rows.append(f"""<tr><td><a href="/pvl-games/{g['slug']}/">{away} vs {home}</a><br><span class="note">{when} &middot; {esc(PVL_CONF_LABELS.get(g['conf_id'], g['conf_name']))}</span></td><td>{score}</td><td>{tag}</td><td class="hide-sm">{esc(g['venue'] or '&mdash;')}</td></tr>""")
    return '<div class="tw"><table><thead><tr><th>Match</th><th>Sets</th><th>Status</th><th class="hide-sm">Venue</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>"


def build_nba_listing_pages():
    today_games = nba_by_date.get(today_iso, [])
    # today
    title = f"NBA Schedule Today ({NOW.strftime('%b %d, %Y')}), Philippine Time"
    body = f"{head('NBA Schedule Today in Philippine Time', 'NBA games scheduled today, with tip-off times converted to Philippine Time (UTC+8).', '/nba-schedule-today/')}"
    body += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Schedule today", None)])
    body += f"<h1>{title}</h1><p class=\"lede\">Tip-off times below are Philippine Time (UTC+8). Dates are grouped by PH date, so a game that is still {NOW.strftime('%b %d')} in the US can appear on the next PH day.</p>"
    if today_games:
        body += nba_day_table(today_games)
    else:
        nxt = next_nba_games(10)
        body += '<p class="lede">There are no NBA games on today&rsquo;s PH date. Next games:</p>'
        body += nba_day_table(nxt, show_date=True) if nxt else ""
    body += f'<p class="note">Looking for tomorrow? Browse the <a href="/nba-schedule-philippines-time/">full season schedule</a>.</p>'
    page("/nba-schedule-today/", "NBA Schedule Today in Philippine Time", "Every NBA game scheduled today, with tip-off times converted to Philippine Time (UTC+8), venues, results and live scores as the games finish.", body.split("</head>")[-1].split(">",1)[-1] if False else body[body.find("<body>"):].split("<main><div class=\"wrap\">")[-1])

    # scores today
    body = head(f"NBA Scores Today &ndash; {NOW.strftime('%b %d, %Y')} (PH Time)", "NBA scores and results for today, in Philippine Time.", "/nba-scores-today/")
    body += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Scores today", None)])
    body += f"<h1>NBA Scores Today (PH Time)</h1>"
    if today_games:
        body += nba_day_table(today_games)
    else:
        body += '<p class="lede">No NBA games on today&rsquo;s PH date.</p>'
    body += f"<h2>Latest completed games</h2>{nba_day_table(recent_nba_results(10), show_date=True)}"
    page("/nba-scores-today/", "NBA Scores Today in Philippine Time", "Live NBA scores and completed results for today in Philippine Time (UTC+8), with quarter scores, venues, results and the latest finished games.", body[body.find("<body>"):].split('<main><div class="wrap">')[-1])

    # results yesterday
    yg = nba_by_date.get(yesterday_iso, [])
    body = head(f"NBA Results Yesterday &ndash; {long_date(yesterday_iso)}", "NBA results from yesterday in Philippine Time.", "/nba-results-yesterday/")
    body += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Results yesterday", None)])
    body += f"<h1>NBA Results Yesterday ({long_date(yesterday_iso)})</h1>"
    body += nba_day_table(yg) if yg else '<p class="lede">No NBA games were played on yesterday&rsquo;s PH date.</p>'
    body += f"<h2>More recent results</h2>{nba_day_table(recent_nba_results(12), show_date=True)}"
    page("/nba-results-yesterday/", "NBA Results Yesterday in Philippine Time", "Every NBA result from yesterday in Philippine Time (UTC+8): final scores, quarter breakdowns and the latest completed games from around the league.", body[body.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_nba_season_schedule():
    # full season page grouped by date
    blocks = []
    for d in nba_dates:
        gs = nba_by_date[d]
        blocks.append(f'<h3><a href="/nba-schedule/{d}/">{long_date(d)}</a></h3>' + nba_day_table(gs))
    body = head(f"NBA Schedule {D['season']} in Philippine Time", f"Full NBA {D['season']} schedule with every game date and tip-off converted to Philippine Time (UTC+8).", "/nba-schedule-philippines-time/")
    body += crumb([("Home", "/"), ("NBA", None), ("Schedule in PH time", None)])
    body += f"<h1>NBA Schedule {D['season']} in Philippine Time</h1>"
    body += f'<p class="lede">{len(nba_dates)} game days and {len(NBA["games"])} games, grouped by Philippine date. Each date has its own page.</p>'
    body += "".join(blocks)
    page("/nba-schedule-philippines-time/", f"NBA Schedule {D['season']} in Philippine Time", "The full {season} NBA schedule with every game date and tip-off converted to Philippine Time (UTC+8), plus scores, results, venues and team pages.".format(season=D['season']), body[body.find("<body>"):].split('<main><div class="wrap">')[-1])

    # per-date pages
    for d in nba_dates:
        gs = nba_by_date[d]
        title = f"NBA Games on {long_date(d)} (PH Time)"
        bod = head(title, f"NBA games played on {d} with tip-off times in Philippine Time.", f"/nba-schedule/{d}/")
        bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Schedule", "/nba-schedule-philippines-time/"), (d, None)])
        bod += f"<h1>{title}</h1><p class=\"lede\">{len(gs)} game{'s' if len(gs) != 1 else ''} on this date. Times are Philippine Time (UTC+8).</p>"
        bod += nba_day_table(gs)
        body_txt = bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1]
        page(f"/nba-schedule/{d}/", title, f"NBA games on {long_date(d)} in the {D['season']} season: {len(gs)} game{'s' if len(gs) != 1 else ''} with Philippine Time tip-offs, scores, venues and game pages for every matchup.", body_txt)


def build_nba_game_pages():
    by_team_games = collections.defaultdict(list)
    for g in NBA["games"]:
        by_team_games[g["home"]["id"]].append(g)
        by_team_games[g["away"]["id"]].append(g)
    future_by_team = collections.defaultdict(list)
    for tid, gs in by_team_games.items():
        for g in gs:
            if g["state"] != "final":
                future_by_team[tid].append(g)
    for tid in future_by_team:
        future_by_team[tid].sort(key=lambda x: (x["date"], x["time"]))

    for g in NBA["games"]:
        h, a = g["home"], g["away"]
        url = f"/nba-games/{a['slug']}-vs-{h['slug']}-{g['date']}/"
        title = f"{a['name']} vs {h['name']}, {long_date(g['date'])}"
        # Meta description must stay in the 140-160 char band: team and venue
        # names vary a lot, so pick the wording that fits.
        desc = f"{a['name']} at {h['name']} on {long_date(g['date'])}. Tip-off {g['time']} PHT at {g['venue'] or 'TBD'}. Quarter scores and result in Philippine Time."
        if len(desc) > 160:
            desc = f"{a['name']} at {h['name']} on {long_date(g['date'])}. Tip-off {g['time']} PHT. Quarter scores, result and next games in Philippine Time."
            if len(desc) > 160:
                desc = f"{a['name']} at {h['name']} on {long_date(g['date'])}. Tip-off {g['time']} PHT. Quarter scores and result in Philippine Time."
        elif len(desc) < 140:
            long_desc = f"{a['name']} at {h['name']} on {long_date(g['date'])}. Tip-off {g['time']} PHT at {g['venue'] or 'TBD'}. Quarter scores, result and next games in Philippine Time."
            if len(long_desc) <= 160:
                desc = long_desc
        event_status = "https://schema.org/EventScheduled"
        if g["state"] == "final":
            event_status = "https://schema.org/EventCompleted"
        elif g["state"] == "postponed":
            event_status = "https://schema.org/EventPostponed"
        schema = {
            "@context": "https://schema.org",
            "@type": "SportsEvent",
            "name": f"{a['name']} at {h['name']}",
            "startDate": g["utc"],
            "eventStatus": event_status,
            "location": {"@type": "Place", "name": g["venue"] or "TBD", "address": g["city"] or ""},
            "homeTeam": {"@type": "SportsTeam", "name": h["name"], "url": SITE + f"/nba-teams/{h['slug']}/"},
            "awayTeam": {"@type": "SportsTeam", "name": a["name"], "url": SITE + f"/nba-teams/{a['slug']}/"},
        }
        bod = head(re.sub("&ndash;", "-", title), desc, url, schema)
        bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), (g["date"], f"/nba-schedule/{g['date']}/"), (f"{a['abbr']} vs {h['abbr']}", None)])
        bod += f"<h1>{esc(a['name'])} vs {esc(h['name'])}, {esc(long_date(g['date']))}</h1>"
        bod += f'<p class="lede">{esc(a["name"])} (away) at {esc(h["name"])} (home), {esc(g["time"])} PHT, {esc(g["venue"] or "Venue TBD")}{", Preseason game: does not count toward regular-season standings" if g.get("is_preseason") else ""}</p>'

        # scoreline
        if g["state"] in ("final", "live"):
            sc = f'<div class="statbox"><div><b>{a["score"]}</b><small>{esc(a["abbr"])}</small></div><div><b>{h["score"]}</b><small>{esc(h["abbr"])}</small></div><div><b>{esc(g["detail"] or "Final")}</b><small>Status</small></div></div>'
        else:
            sc = f'<div class="statbox"><div><b>{esc(g["time"])}</b><small>PHT tip-off</small></div><div><b>{esc(g["weekday"])}</b><small>{esc(g["date"])}</small></div><div><b>{esc(g["broadcast"][0]) if g["broadcast"] else "TBD"}</b><small>US broadcast</small></div></div>'
        bod += f'<div class="card">{status_tag(g)} {sc}</div>'

        # quarter table
        if g["state"] in ("final", "live") and (a["sets"] or h["sets"]):
            quarters = max(len(a["sets"]), len(h["sets"]))
            head_cells = "".join(f"<th class='num'>Q{i+1}</th>" for i in range(quarters))
            def cells(t):
                return "".join(f"<td class='num'>{v if v is not None else '&mdash;'}</td>" for v in (t["sets"] + [None] * (quarters - len(t["sets"]))))
            bod += f"""<h2>Quarter by quarter</h2><div class="tw"><table><thead><tr><th>Team</th>{head_cells}<th class="num">Total</th></tr></thead><tbody>
<tr><td><a href="/nba-teams/{a['slug']}/"><span class="lg-only">{esc(a['name'])}</span><span class="sm-only">{esc(a['abbr'])}</span></a></td>{cells(a)}<td class="num"><strong>{a['score']}</strong></td></tr>
<tr><td><a href="/nba-teams/{h['slug']}/"><span class="lg-only">{esc(h['name'])}</span><span class="sm-only">{esc(h['abbr'])}</span></a></td>{cells(h)}<td class="num"><strong>{h['score']}</strong></td></tr>
</tbody></table></div>"""

        # records
        bod += f"""<h2>Season records</h2><div class="tw"><table><thead><tr><th>Team</th><th>Record</th><th>Standing</th></tr></thead><tbody>
<tr><td><a href="/nba-teams/{a['slug']}/">{esc(a['name'])}</a></td><td>{esc(a.get('record') or '&mdash;')}</td><td>{esc(a['conf'].title() if a.get('conf') else '')}</td></tr>
<tr><td><a href="/nba-teams/{h['slug']}/">{esc(h['name'])}</a></td><td>{esc(h.get('record') or '&mdash;')}</td><td>{esc(h['conf'].title() if h.get('conf') else '')}</td></tr>
</tbody></table></div>"""

        # recent form for both teams (last 5 completed before this game)
        form_rows = []
        for tm in (a, h):
            prev = [x for x in by_team_games[tm["id"]] if x["state"] == "final" and x["date"] < g["date"] and x.get("season_type") == 2]
            prev.sort(key=lambda x: (x["date"], x["time"]), reverse=True)
            for x in prev[:5]:
                is_home = x["home"]["id"] == tm["id"]
                opp = x["away"]["name"] if is_home else x["home"]["name"]
                my = x["home"]["score"] if is_home else x["away"]["score"]
                ot = x["away"]["score"] if is_home else x["home"]["score"]
                res = "W" if (my or 0) > (ot or 0) else "L"
                form_rows.append(f"<tr><td>{esc(tm['abbr'])}</td><td>{esc(x['date'])}</td><td>{'vs' if is_home else 'at'} {esc(opp)}</td><td class='num'>{my}-{ot}</td><td><strong>{res}</strong></td></tr>")
        if form_rows:
            bod += f"<h2>Recent form</h2><div class='tw'><table><thead><tr><th>Team</th><th>Date</th><th>Opponent</th><th class='num'>Score</th><th>Result</th></tr></thead><tbody>{''.join(form_rows)}</tbody></table></div>"

        # same day games
        others = [x for x in nba_by_date[g["date"]] if x["id"] != g["id"]]
        if others:
            bod += f"<h2>Other NBA games on {esc(long_date(g['date']))}</h2>" + nba_day_table(others[:10])

        # next meeting between the two
        pair = {a["id"], h["id"]}
        nxt = [x for x in NBA["games"] if {x["home"]["id"], x["away"]["id"]} == pair and x["date"] > g["date"]]
        nxt.sort(key=lambda x: (x["date"], x["time"]))
        if nxt:
            n = nxt[0]
            bod += f'<h2>Next meeting</h2><div class="card"><a href="/nba-games/{n["away"]["slug"]}-vs-{n["home"]["slug"]}-{n["date"]}/">{esc(n["away"]["name"])} vs {esc(n["home"]["name"])} &ndash; {esc(long_date(n["date"]))}</a><br><span class="note">{esc(n["time"])} PHT &middot; {esc(n["venue"] or "Venue TBD")}</span></div>'
        # head-to-head test page, when this pair is one of the 50
        h2h_key = frozenset((a["slug"], h["slug"]))
        if h2h_key in H2H_BY_KEY:
            hp = H2H_BY_KEY[h2h_key]
            hs = H2H_SERIES[h2h_key]
            bod += (f'<h2>Head to head</h2><div class="card"><a href="{hp["url"]}">{esc(hp["team_a"])} vs {esc(hp["team_b"])} &ndash; all meetings</a>'
                    f'<br><span class="note">{esc(hp["team_a"])} {hs["wins_a"]}-{hs["wins_b"]} {esc(hp["team_b"])} &middot; {hs["final"]} completed of {len(hs["meetings"])} meetings</span></div>')
        # team next games
        for t in (a, h):
            ups = [x for x in future_by_team.get(t["id"], []) if x["date"] >= g["date"] and x["id"] != g["id"]][:4]
            if ups:
                bod += f'<h2>{esc(t["name"])} next games</h2>' + nba_day_table(ups, show_date=True)

        bod += f'<p class="note">Tip-off times are Philippine Time (UTC+8). Source: ESPN public scoreboard, retrieved {esc(UPDATED)}.</p>'
        page(url, re.sub("&ndash;", "-", f"{a['name']} vs {h['name']} - {g['date']}"), desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1], schema)


def build_nba_h2h():
    """Head-to-head aggregate pages for the 50 test pairs (data/h2h_pairs.json).

    One page per pair: season series record plus every meeting (completed with
    the score, scheduled with the PHT tip-off), each linked to its game page.
    Meetings come from the current games in site_data.json - nothing is
    invented. Pages are rebuilt on every run, so the tables follow the season.
    """
    for p in H2H_PAIRS:
        key = frozenset((p["slug_a"], p["slug_b"]))
        s = H2H_SERIES[key]
        meetings = s["meetings"]
        if not meetings:
            print(f"h2h: skipping {p['url']} - no meetings in data")
            continue
        a_name, b_name = p["team_a"], p["team_b"]
        url = p["url"]
        title = f"{a_name} vs {b_name} - Head to Head {D['season']}"
        desc = (f"Head-to-head: {a_name} vs {b_name} in the {D['season']} NBA season. "
                f"{len(meetings)} meetings, {s['wins_a']}-{s['wins_b']}. "
                f"Every meeting with dates, scores and PH tip-offs.")
        if len(desc) < 140:
            desc = desc.replace("PH tip-offs", "Philippine Time tip-offs")
        bod = head(title, desc, url)
        bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), (f"{a_name} vs {b_name}", None)])
        bod += f"<h1>{esc(a_name)} vs {esc(b_name)}, Head to Head</h1>"
        bod += (f'<p class="lede">{esc(a_name)} vs {esc(b_name)} in the {D["season"]} NBA season. '
                f'{len(meetings)} meetings scheduled, {s["final"]} completed. '
                f'Series: {esc(a_name)} {s["wins_a"]}-{s["wins_b"]} {esc(b_name)}.</p>')
        bod += (f'<div class="statbox"><div><b>{len(meetings)}</b><small>Meetings</small></div>'
                f'<div><b>{s["final"]}</b><small>Completed</small></div>'
                f'<div><b>{s["wins_a"]}-{s["wins_b"]}</b><small>Series</small></div></div>')
        rows = []
        for g in meetings:
            h, a = g["home"], g["away"]
            gurl = f"/nba-games/{a['slug']}-vs-{h['slug']}-{g['date']}/"
            if g["state"] == "final":
                score, res = f"{a['score']}-{h['score']}", "Final"
            elif g["state"] == "live":
                score, res = f"{a['score']}-{h['score']}", "Live"
            else:
                score, res = g["time"] + " PHT", "Scheduled"
            rows.append(
                f"<tr><td>{esc(g['date'])}</td>"
                f"<td><a href=\"{gurl}\">{esc(a['name'])} at {esc(h['name'])}</a></td>"
                f"<td class='num'>{esc(score)}</td><td>{esc(res)}</td></tr>"
            )
        bod += (f"<h2>All meetings</h2><div class='tw'><table><thead><tr><th>Date</th><th>Game</th>"
                "<th class='num'>Score</th><th>Status</th></tr></thead><tbody>"
                + "".join(rows) + "</tbody></table></div>")
        if url not in CONTROL_NO_C1:
            bod += h2h_reading(p, s)
        bod += (f"<h2>Teams</h2><div class='grid g2'>"
                f"<div class='card'><h3><a href=\"/nba-teams/{p['slug_a']}/\">{esc(a_name)}</a></h3>"
                f"<p class='note'>Schedule, results and record.</p></div>"
                f"<div class='card'><h3><a href=\"/nba-teams/{p['slug_b']}/\">{esc(b_name)}</a></h3>"
                f"<p class='note'>Schedule, results and record.</p></div></div>")
        bod += f'<p class="note">Scores from ESPN public scoreboard. All times Philippine Time (UTC+8). Retrieved {esc(UPDATED)}.</p>'
        page(url, title, desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_nba_standings():
    body = head(f"NBA Standings {D['season']} (Computed from Game Results)", f"NBA {D['season']} standings computed from completed regular-season games. Updated after each slate.", "/nba-standings/")
    body += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Standings", None)])
    body += f"<h1>NBA Standings {D['season']}</h1>"
    body += f'<p class="lede">Win-loss records and point differential are compiled from every completed regular-season game in our dataset. Rank is by win percentage, then point differential. Last computed {esc(UPDATED)}.</p>'
    for conf in ("east", "west"):
        rows = NBA["standings"][conf]
        trs = "".join(
            f"<tr><td class='num'>{r['rank']}</td><td><a href=\"/nba-teams/{slugify(r['name'])}/\">{esc(r['name'])}</a></td>"
            f"<td class='num'>{r['w']}</td><td class='num'>{r['l']}</td>"
            f"<td class='num'>{('%.3f' % r['pct']).lstrip('0') if r['pct'] is not None else '&mdash;'}</td>"
            f"<td class='num'>{r['diff'] if r['diff'] is not None else '&mdash;'}</td>"
            f"<td class='num hide-sm'>{r['pf']}</td><td class='num hide-sm'>{r['pa']}</td></tr>" for r in rows)
        body += f"<h2>{conf.title()}ern Conference</h2><div class='tw'><table><thead><tr><th class='num'>#</th><th>Team</th><th class='num'>W</th><th class='num'>L</th><th class='num'>PCT</th><th class='num'>Diff</th><th class='num hide-sm'>PF</th><th class='num hide-sm'>PA</th></tr></thead><tbody>{trs}</tbody></table></div>"
    body += f'<p class="note">These standings are computed from completed regular-season games in our dataset, not pulled from an official standings feed. Preseason games do not count. Games in progress are excluded until final. Last computed {esc(UPDATED)}.</p>'
    page("/nba-standings/", f"NBA Standings {D['season']} - Philippine Site", "NBA {season} standings compiled from completed regular-season games: wins, losses, win percentage and point differential, updated after each slate.".format(season=D['season']), body[body.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_nba_teams():
    by_team = collections.defaultdict(list)
    for g in NBA["games"]:
        by_team[g["home"]["id"]].append(g)
        by_team[g["away"]["id"]].append(g)
    for t in NBA["teams"]:
        gs = sorted(by_team[t["id"]], key=lambda x: (x["date"], x["time"]))
        done = [g for g in gs if g["state"] == "final" and g.get("season_type") == 2]
        up = [g for g in gs if g["state"] != "final"]
        url = f"/nba-teams/{t['slug']}/"
        title = f"{t['name']} Schedule, Results &amp; Record {D['season']}"
        bod = head(re.sub("&amp;", "and", title), f"{t['name']} schedule and results in Philippine Time, plus their {D['season']} record.", url)
        bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Teams", "/nba-standings/"), (t["name"], None)])
        bod += f"<h1>{esc(t['name'])} Schedule, Results &amp; Record</h1>"
        conf = t.get("conf", "").title()
        bod += f'<p class="lede">{esc(t["name"])} &middot; {esc(conf)}ern Conference &middot; {esc(t.get("record") or "")} in {D["season"]}.</p>'
        if t.get("logo"):
            bod += f'<p><img src="{esc(t["logo"])}" alt="{esc(t["name"])} logo" width="64" height="64" loading="lazy"></p>'
        bod += f"<h2>Next games</h2>" + (nba_day_table(up[:10], show_date=True) if up else '<p class="lede">No remaining games listed.</p>')
        bod += f"<h2>Completed games</h2>" + (nba_day_table(list(reversed(done))[:20], show_date=True) if done else '<p class="lede">No completed games yet.</p>')
        bod += f'<p><a class="cta" href="{url}schedule/">View full {esc(t["name"])} schedule</a></p>'
        bod += f"<h2>Roster and player stats</h2>"
        roster = [p for p in NBA["players"] if p["team_id"] == t["id"]]
        if roster:
            roster.sort(key=lambda p: -p["ppg"])
            trs = "".join(f"<tr><td><a href=\"/nba-players/{p['slug']}/\">{esc(p['name'])}</a></td><td class='num'>{p['gp']}</td><td class='num'>{p['ppg']}</td><td class='num'>{p['rpg']}</td><td class='num'>{p['apg']}</td></tr>" for p in roster[:18])
            bod += f"<div class='tw'><table><thead><tr><th>Player</th><th class='num'>GP</th><th class='num'>PPG</th><th class='num'>RPG</th><th class='num'>APG</th></tr></thead><tbody>{trs}</tbody></table></div>"
        else:
            bod += '<p class="lede">No player stats available for this team in the current dataset.</p>'
        page(url, re.sub("&amp;", "and", f"{t['name']} Schedule and Results - {D['season']}"), f"{t['name']} schedule, results and record in Philippine Time: upcoming games, completed results, roster stats, standings and the full {D['season']} slate.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

        # team schedule page
        url2 = f"/nba-teams/{t['slug']}/schedule/"
        bod = head(f"{t['name']} Full Schedule {D['season']} (PH Time)", f"Every {t['name']} game with Philippine Time tip-offs.", url2)
        bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), (t["name"], url), ("Schedule", None)])
        bod += f"<h1>{esc(t['name'])} Full Schedule {D['season']}</h1>"
        bod += f'<p class="lede">{len(gs)} games, all times Philippine Time (UTC+8).</p>'
        bod += nba_day_table(gs, show_date=True)
        page(url2, f"{t['name']} Full Schedule - Philippine Time", f"Every {t['name']} game in the {D['season']} NBA season with Philippine Time tip-offs, final scores, venues and links to each game page, for every matchup.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_nba_players():
    for p in NBA["players"]:
        url = f"/nba-players/{p['slug']}/"
        title = f"{p['name']} Stats {D['season']} &ndash; {p['team']}"
        bod = head(re.sub("&ndash;", "-", title), f"{p['name']} {D['season']} averages: {p['ppg']} PPG, {p['rpg']} RPG, {p['apg']} APG in {p['gp']} games.", url)
        bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), (p["team"], f"/nba-teams/{p['team_slug']}/"), (p["name"], None)])
        bod += f"<h1>{esc(p['name'])} Stats {D['season']}</h1>"
        bod += f'<p class="lede">{esc(p["team"])} &middot; {esc(p["position"] or "Position not listed")} &middot; {p["gp"]} games played this season.</p>'
        bod += f"""<div class="statbox">
<div><b>{p['ppg']}</b><small>Points</small></div><div><b>{p['rpg']}</b><small>Rebounds</small></div>
<div><b>{p['apg']}</b><small>Assists</small></div><div><b>{p['mpg']}</b><small>Minutes</small></div>
<div><b>{p['spg']}</b><small>Steals</small></div><div><b>{p['bpg']}</b><small>Blocks</small></div></div>"""
        fg = "&mdash;" if p["fgpct"] is None else f"{p['fgpct']}%"
        tp = "&mdash;" if p["tppct"] is None else f"{p['tppct']}%"
        ft = "&mdash;" if p["ftpct"] is None else f"{p['ftpct']}%"
        bod += f"""<h2>Season totals and averages</h2><div class="tw"><table><thead><tr><th>Stat</th><th class="num">Total</th><th class="num">Per game</th></tr></thead><tbody>
<tr><td>Games</td><td class="num">{p['gp']}</td><td class="num">&mdash;</td></tr>
<tr><td>Minutes</td><td class="num">{int(p['min'])}</td><td class="num">{p['mpg']}</td></tr>
<tr><td>Points</td><td class="num">{p['pts']}</td><td class="num">{p['ppg']}</td></tr>
<tr><td>Rebounds</td><td class="num">{p['reb']}</td><td class="num">{p['rpg']}</td></tr>
<tr><td>Assists</td><td class="num">{p['ast']}</td><td class="num">{p['apg']}</td></tr>
<tr><td>Steals</td><td class="num">{p['stl']}</td><td class="num">{p['spg']}</td></tr>
<tr><td>Blocks</td><td class="num">{p['blk']}</td><td class="num">{p['bpg']}</td></tr>
<tr><td>Turnovers</td><td class="num">{p['tov']}</td><td class="num">{round(p['tov']/p['gp'],1)}</td></tr>
<tr><td>Field goal %</td><td class="num">{p['fgm']}-{p['fga']}</td><td class="num">{fg}</td></tr>
<tr><td>3-point %</td><td class="num">{p['tpm']}-{p['tpa']}</td><td class="num">{tp}</td></tr>
<tr><td>Free throw %</td><td class="num">{p['ftm']}-{p['fta']}</td><td class="num">{ft}</td></tr>
</tbody></table></div>"""
        bod += f'<p class="note">Averages are calculated from box scores of completed regular-season games in our dataset ({esc(UPDATED)}). Players with fewer than 6 games or under 10 minutes per game are not listed.</p>'
        if url not in CONTROL_NO_C1:
            bod += nba_player_reading(p)
        bod += f'<p><a href="/nba-teams/{p["team_slug"]}/">View all {esc(p["team"])} players and schedule</a></p>'
        # Meta description must stay in the 140-160 char band: names vary a lot.
        desc = f"{p['name']} {D['season']} averages: {p['ppg']} PPG, {p['rpg']} RPG, {p['apg']} APG in {p['gp']} games for {p['team']}. Season totals, shooting percentages and minutes played."
        if len(desc) > 160:
            desc = f"{p['name']} {D['season']} averages: {p['ppg']} PPG, {p['rpg']} RPG, {p['apg']} APG in {p['gp']} games for {p['team']}. Season totals, shooting percentages and minutes."
        elif len(desc) < 140:
            desc = f"{p['name']} {D['season']} averages: {p['ppg']} PPG, {p['rpg']} RPG, {p['apg']} APG in {p['gp']} games for {p['team']}. Season totals, shooting percentages, minutes played and per-game splits."
        page(url, re.sub("&ndash;", "-", f"{p['name']} Stats {D['season']}"), desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_what_time_page():
    gs = nba_by_date.get(today_iso, [])
    nxt = next_nba_games(6)
    url = "/what-time-is-the-nba-game-today-philippines/"
    title = "What Time Is the NBA Game Today in the Philippines?"
    bod = head(title, "Tip-off times for today's NBA games converted from US Eastern Time to Philippine Time (UTC+8).", url)
    bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Game time in PH", None)])
    bod += f"<h1>{title}</h1>"
    if gs:
        first = gs[0]
        bod += f'<div class="card"><h2 style="margin-top:0">Short answer</h2><p>The first game today tips off at <strong>{esc(first["time"])} PHT</strong> ({esc(first["away"]["name"])} at {esc(first["home"]["name"])}). All of today&rsquo;s games are listed below in Philippine Time.</p></div>'
    else:
        bod += '<div class="card"><h2 style="margin-top:0">Short answer</h2><p>There is no NBA game on today&rsquo;s Philippine date. The next tip-offs are listed below.</p></div>'
    bod += "<h2>Today&rsquo;s games in PH time</h2>" + (nba_day_table(gs) if gs else nba_day_table(nxt, show_date=True))
    bod += """<h2>Why the date can look different</h2>
<p>The NBA schedules games in US Eastern Time. A game listed as 7:00 PM ET on a Friday is 8:00 AM Saturday in the Philippines, because Philippine Time is UTC+8 and Eastern Time in the NBA season is UTC-5. That is a 13-hour difference, so most evening games in the US land in the morning of the next day in Manila.</p>
<p>Every date on this site is grouped by the Philippine calendar date, not the US date. That way, if you open the site on Saturday morning in Manila, you see the games you can actually watch that morning.</p>
<h3>Quick conversion</h3>
<div class="tw"><table><thead><tr><th>US Eastern Time</th><th>Philippine Time</th></tr></thead><tbody>
<tr><td>12:00 PM ET</td><td>1:00 AM next day PHT</td></tr>
<tr><td>3:30 PM ET</td><td>4:30 AM next day PHT</td></tr>
<tr><td>7:00 PM ET</td><td>8:00 AM next day PHT</td></tr>
<tr><td>8:00 PM ET</td><td>9:00 AM next day PHT</td></tr>
<tr><td>10:00 PM ET</td><td>11:00 AM next day PHT</td></tr>
</tbody></table></div>
<p class="note">Daylight saving time in the US changes the offset by one hour between November and March. Times on this site are converted automatically from the official UTC tip-off, so they stay correct either way.</p>"""
    page(url, "What Time Is the NBA Game Today in the Philippines?", "What time is the NBA game today in the Philippines? First tip-off, every game today in Philippine Time (UTC+8) and the US-to-Manila conversion.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_pvl():
    confs = {}
    for g in PVL["games"]:
        confs.setdefault(g["conf_id"], {"name": g["conf_name"], "games": []})["games"].append(g)
    conf_slug = {cid: slugify(c["name"]) for cid, c in confs.items()}
    conf_label = PVL_CONF_LABELS
    # disambiguate duplicate conference names across years
    seen = collections.Counter()
    for cid in sorted(confs, reverse=True):
        base = slugify(confs[cid]["name"])
        n = seen[base]
        seen[base] += 1
        conf_slug[cid] = base if n == 0 else f"{base}-{cid}"

    # schedule hub
    cur = confs[max(confs)]
    cur_games = sorted(cur["games"], key=lambda x: x["date"])
    url = "/pvl-schedule/"
    bod = head("PVL Schedule 2026 &ndash; All Conferences in Philippine Time", "PVL schedule for the current and past conferences, with match dates and venues.", url)
    bod += crumb([("Home", "/"), ("PVL", None), ("Schedule", None)])
    bod += "<h1>PVL Schedule</h1>"
    bod += f'<p class="lede">Premier Volleyball League matches by conference. All dates are Philippine Time. Current conference: <strong>{esc(conf_label[max(confs)])}</strong>.</p>'
    todays = [g for g in pvl_by_date.get(today_iso, [])]
    bod += "<h2>Today&rsquo;s matches</h2>" + (pvl_match_table(todays) if todays else '<p class="lede">No PVL matches scheduled today.</p>')
    bod += "<h2>Upcoming matches</h2>" + (pvl_match_table(pvl_upcoming(12)) if pvl_upcoming(12) else '<p class="lede">No upcoming matches listed.</p>')
    bod += "<h2>All conferences</h2><div class='grid g2'>"
    for cid in sorted(confs, reverse=True):
        c = confs[cid]
        played = sum(1 for g in c["games"] if g["played"])
        bod += f'<div class="card"><h3><a href="/pvl-schedule/{conf_slug[cid]}/">{esc(conf_label[cid])}</a></h3><p class="note">{len(c["games"])} matches &middot; {played} completed</p><a href="/pvl-standings/{conf_slug[cid]}/">View standings</a></div>'
    bod += "</div>"
    body_txt = bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1]
    page(url, "PVL Schedule - Philippine Time", "The full PVL schedule for the current conference and every past conference since 2021, with match dates, venues and results in Philippine Time.", body_txt)

    # schedule today
    url = "/pvl-schedule-today/"
    bod = head(f"PVL Schedule Today &ndash; {NOW.strftime('%b %d, %Y')}", "PVL matches scheduled today, Philippine Time.", url)
    bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), ("Schedule today", None)])
    bod += f"<h1>PVL Schedule Today ({NOW.strftime('%b %d, %Y')})</h1>"
    bod += pvl_match_table(todays) if todays else '<p class="lede">No PVL matches on today&rsquo;s date.</p>'
    bod += "<h2>Next matches</h2>" + pvl_match_table(pvl_upcoming(10))
    page(url, "PVL Schedule Today", "PVL matches scheduled today in Philippine Time, with set scores as results come in, plus the next matches on the current conference schedule.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # results today
    url = "/pvl-results-today/"
    todays_done = [g for g in todays if g["played"]]
    bod = head(f"PVL Results Today &ndash; {NOW.strftime('%b %d, %Y')}", "PVL results from today in Philippine Time: completed matches with set scores, plus the latest finished matches from the current conference schedule.", url)
    bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), ("Results today", None)])
    bod += f"<h1>PVL Results Today ({NOW.strftime('%b %d, %Y')})</h1>"
    bod += pvl_match_table(todays_done) if todays_done else '<p class="lede">No completed PVL matches on today&rsquo;s date yet.</p>'
    bod += "<h2>Latest completed matches</h2>" + pvl_match_table(pvl_recent(10), show_date=True)
    page(url, "PVL Results Today", "PVL results from today in Philippine Time: completed matches with set scores, plus the latest finished matches from the current conference schedule.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # conference pages
    for cid in sorted(confs, reverse=True):
        c = confs[cid]
        gs = sorted(c["games"], key=lambda x: x["date"])
        slug = conf_slug[cid]
        url = f"/pvl-schedule/{slug}/"
        bod = head(f"{conf_label[cid]} Schedule &ndash; PVL", f"Full schedule for the {c['name']}, with dates and venues.", url)
        bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), ("Schedule", "/pvl-schedule/"), (conf_label[cid], None)])
        bod += f"<h1>{esc(conf_label[cid])} Schedule</h1>"
        bod += f'<p class="lede">{len(gs)} matches &middot; {sum(1 for g in gs if g["played"])} completed. Dates are Philippine Time.</p>'
        by_d = collections.defaultdict(list)
        for g in gs:
            by_d[g["date"]].append(g)
        for d in sorted(by_d):
            bod += f"<h3>{esc(long_date(d))}</h3>" + pvl_match_table(by_d[d])
        bod += f'<p><a class="cta" href="/pvl-standings/{slug}/">View {esc(conf_label[cid])} standings</a></p>'
        sched_desc = f"{conf_label[cid]} schedule: every match with dates, venues and set scores in Philippine Time, from the first serve to the final match."
        if len(sched_desc) < 140:
            sched_desc = f"{conf_label[cid]} schedule: every match of the conference with dates, venues and set scores in Philippine Time, from the first serve to the final match."
        page(url, re.sub("&ndash;", "-", f"{conf_label[cid]} Schedule - PVL"), sched_desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

        # standings page per conference
        rows = PVL["standings"].get(str(cid), [])  # JSON keys are strings; cid is int
        url = f"/pvl-standings/{slug}/"
        bod = head(f"{conf_label[cid]} Standings &ndash; PVL", f"Standings for the {c['name']}, compiled from completed matches.", url)
        bod += crumb([("Home", "/"), ("PVL", "/pvl-standings/"), ("Standings", "/pvl-standings/"), (conf_label[cid], None)])
        bod += f"<h1>{esc(conf_label[cid])} Standings</h1>"
        bod += f'<p class="lede">Compiled from {sum(1 for g in gs if g["played"])} completed matches in this conference. Rank is by match points, then wins, then set difference.</p>'
        trs = "".join(
            f"<tr><td class='num'>{r['rank']}</td><td><a href=\"/pvl-teams/{slugify(r['name'])}/\">{esc(r['name'])}</a></td>"
            f"<td class='num'>{r['w']}</td><td class='num'>{r['l']}</td><td class='num'>{r['pts']}</td>"
            f"<td class='num'>{r['sw']}</td><td class='num'>{r['sl']}</td>"
            f"<td class='num'>{(r['sw']-r['sl']):+d}</td></tr>" for r in rows)
        bod += f"<div class='tw'><table><thead><tr><th class='num'>#</th><th>Team</th><th class='num'>W</th><th class='num'>L</th><th class='num'>Pts</th><th class='num'>Sets W</th><th class='num'>Sets L</th><th class='num'>Set diff</th></tr></thead><tbody>{trs}</tbody></table></div>"
        bod += f'<p class="note">Match points follow the PVL system: 3 points for a 3-0 or 3-1 win, 2 points for a 3-2 win, 1 point for a 2-3 loss. Computed {esc(UPDATED)}.</p>'
        bod += f'<p><a href="/pvl-schedule/{slug}/">View full {esc(conf_label[cid])} schedule</a></p>'
        std_desc = f"{conf_label[cid]} standings compiled from all completed matches: wins, losses, match points and set difference, updated after each match day."
        if len(std_desc) > 160:
            std_desc = f"{conf_label[cid]} standings compiled from all completed matches: wins, losses, match points and set difference, updated daily."
        page(url, re.sub("&ndash;", "-", f"{conf_label[cid]} Standings - PVL"), std_desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # standings hub
    url = "/pvl-standings/"
    bod = head("PVL Standings 2026 &ndash; All Conferences", "PVL standings for the current conference and every past conference.", url)
    bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), ("Standings", None)])
    bod += "<h1>PVL Standings</h1>"
    bod += f'<p class="lede">Current conference standings first, then every previous conference. Compiled from completed matches, updated {esc(UPDATED)}.</p>'
    cur_slug = conf_slug[max(confs)]
    cur_rows = PVL["standings"].get(str(max(confs)), [])  # JSON keys are strings
    if cur_rows:
        trs = "".join(f"<tr><td class='num'>{r['rank']}</td><td><a href=\"/pvl-teams/{slugify(r['name'])}/\">{esc(r['name'])}</a></td><td class='num'>{r['w']}</td><td class='num'>{r['l']}</td><td class='num'>{r['pts']}</td></tr>" for r in cur_rows)
        bod += f"<h2>{esc(conf_label[max(confs)])}</h2><div class='tw'><table><thead><tr><th class='num'>#</th><th>Team</th><th class='num'>W</th><th class='num'>L</th><th class='num'>Pts</th></tr></thead><tbody>{trs}</tbody></table></div>"
        bod += f'<p><a href="/pvl-standings/{cur_slug}/">View full table with set ratios</a></p>'
    bod += "<h2>All conferences</h2><div class='grid g2'>"
    for cid in sorted(confs, reverse=True):
        bod += f'<div class="card"><h3>{esc(conf_label[cid])}</h3><p class="note">{len(confs[cid]["games"])} matches</p><a href="/pvl-standings/{conf_slug[cid]}/">View standings</a> &middot; <a href="/pvl-schedule/{conf_slug[cid]}/">View schedule</a></div>'
    bod += "</div>"
    page(url, "PVL Standings", "PVL standings for the current conference and every past conference, compiled from completed matches with match points, wins and set difference.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # game pages
    for g in PVL["games"]:
        url = f"/pvl-games/{g['slug']}/"
        if g["played"]:
            title = f"{g['away_name']} vs {g['home_name']}, {long_date(g['date'])} Result"
            # Meta description must stay in the 140-160 char band: team names
            # and set counts vary a lot, so pick the longest suffix that fits.
            _core = f"{g['away_name']} vs {g['home_name']} on {g['date']}: {g['away_score']}-{g['home_score']} ({', '.join(str(x) for x in g['away_sets'])} / {', '.join(str(x) for x in g['home_sets'])}). "
            _lab = PVL_CONF_LABELS.get(g['conf_id'], g['conf_name'])
            _sufs = [f"{_lab}, set scores, head-to-head and standings in Philippine Time.",
                     f"{_lab}, set scores, head-to-head and standings.",
                     f"{_lab}, set scores and head-to-head.",
                     f"{_lab}. Set scores included.",
                     f"{_lab}.",
                     "Set scores included in Philippine Time.",
                     "Set scores included."]
            desc = None
            for _suf in _sufs:
                if 140 <= len(_core + _suf) <= 160:
                    desc = _core + _suf
                    break
            if desc is None:
                for _suf in _sufs:
                    if len(_core + _suf) <= 160:
                        desc = _core + _suf
                        break
            if desc is None:
                desc = (_core + "Set scores included.")[:157].rsplit(" ", 1)[0] + "..."
        else:
            title = f"{g['away_name']} vs {g['home_name']}, {long_date(g['date'])}"
            desc = f"{g['away_name']} vs {g['home_name']} on {g['date']} at {g['venue'] or 'TBD'}. {PVL_CONF_LABELS.get(g['conf_id'], g['conf_name'])} match details, head-to-head and standings."
        schema = {
            "@context": "https://schema.org",
            "@type": "SportsEvent",
            "name": f"{g['away_name']} vs {g['home_name']}",
            "startDate": g["date"],
            "eventStatus": "https://schema.org/EventCompleted" if g["played"] else "https://schema.org/EventScheduled",
            "location": {"@type": "Place", "name": g["venue"] or "TBD"},
            "homeTeam": {"@type": "SportsTeam", "name": g["home_name"], "url": SITE + f"/pvl-teams/{g['slug_home']}/"},
            "awayTeam": {"@type": "SportsTeam", "name": g["away_name"], "url": SITE + f"/pvl-teams/{g['slug_away']}/"},
        }
        bod = head(re.sub("&ndash;", "-", title), desc, url, schema)
        bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), (PVL_CONF_LABELS.get(g["conf_id"], g["conf_name"]), f"/pvl-schedule/{conf_slug[g['conf_id']]}/"), (f"{g['away_code']} vs {g['home_code']}", None)])
        bod += f"<h1>{esc(g['away_name'])} vs {esc(g['home_name'])}, {esc(long_date(g['date']))}</h1>"
        bod += f'<p class="lede">{esc(PVL_CONF_LABELS.get(g["conf_id"], g["conf_name"]))}, {esc(g["note"] or "Match")}, {esc(g["venue"] or "Venue TBD")}</p>'
        if g["played"]:
            bod += f'<div class="statbox"><div><b>{g["away_score"]}</b><small>{esc(g["away_code"])}</small></div><div><b>{g["home_score"]}</b><small>{esc(g["home_code"])}</small></div><div><b>Final</b><small>Status</small></div></div>'
            sets = max(len(g["home_sets"]), len(g["away_sets"]))
            hc = "".join(f"<th class='num'>Set {i+1}</th>" for i in range(sets))
            def cells(v):
                return "".join(f"<td class='num'>{x}</td>" for x in (v + [None] * (sets - len(v))))
            def rowcells(v):
                return "".join(f"<td class='num'>{x if x is not None else '&mdash;'}</td>" for x in (v + [None] * (sets - len(v))))
            bod += f"""<h2>Set scores</h2><div class="tw"><table><thead><tr><th>Team</th>{hc}<th class="num">Sets</th></tr></thead><tbody>
<tr><td><a href="/pvl-teams/{slugify(g['away_name'])}/"><span class="lg-only">{esc(g['away_name'])}</span><span class="sm-only">{esc(g['away_code'])}</span></a></td>{rowcells(g['away_sets'])}<td class="num"><strong>{g['away_score']}</strong></td></tr>
<tr><td><a href="/pvl-teams/{slugify(g['home_name'])}/"><span class="lg-only">{esc(g['home_name'])}</span><span class="sm-only">{esc(g['home_code'])}</span></a></td>{rowcells(g['home_sets'])}<td class="num"><strong>{g['home_score']}</strong></td></tr>
</tbody></table></div>"""
        else:
            bod += f'<div class="statbox"><div><b>{esc(g["date"])}</b><small>Match date</small></div><div><b>{esc(PVL_CONF_LABELS.get(g["conf_id"], g["conf_name"]))}</b><small>Conference</small></div></div><p class="lede">This match has not been played yet. Set scores will appear here after the official result is published.</p>'
        # conference standings snippet
        rows = PVL["standings"].get(str(g["conf_id"]), [])  # JSON keys are strings; conf_id is int
        sel = [r for r in rows if r["code"] in (g["home_code"], g["away_code"])]
        if sel:
            trs = "".join(f"<tr><td class='num'>{r['rank']}</td><td>{esc(r['name'])}</td><td class='num'>{r['w']}</td><td class='num'>{r['l']}</td><td class='num'>{r['pts']}</td></tr>" for r in sel)
            bod += f"<h2>Where they stand</h2><div class='tw'><table><thead><tr><th class='num'>#</th><th>Team</th><th class='num'>W</th><th class='num'>L</th><th class='num'>Pts</th></tr></thead><tbody>{trs}</tbody></table></div><p><a href=\"/pvl-standings/{conf_slug[g['conf_id']]}/\">View full conference standings</a></p>"
        # head to head across all conferences
        pair = {g["home_code"], g["away_code"]}
        h2h = [x for x in PVL["games"] if {x["home_code"], x["away_code"]} == pair and x["played"] and x["slug"] != g["slug"]]
        h2h.sort(key=lambda x: x["date"], reverse=True)
        if h2h:
            rows_h = "".join(f"<tr><td>{esc(x['date'])}</td><td>{esc(PVL_CONF_LABELS.get(x['conf_id'], x['conf_name']))}</td><td><a href=\"/pvl-games/{x['slug']}/\">{esc(x['away_name'])} {x['away_score']}-{x['home_score']} {esc(x['home_name'])}</a></td></tr>" for x in h2h[:8])
            bod += f"<h2>Head to head</h2><div class='tw'><table><thead><tr><th>Date</th><th>Conference</th><th>Result (away-home)</th></tr></thead><tbody>{rows_h}</tbody></table></div>"

        # recent form
        form_rows = []
        for code, nm in ((g["home_code"], g["home_name"]), (g["away_code"], g["away_name"])):
            prev = [x for x in PVL["games"] if code in (x["home_code"], x["away_code"]) and x["played"] and x["date"] < g["date"]]
            prev.sort(key=lambda x: x["date"], reverse=True)
            for x in prev[:5]:
                is_home = x["home_code"] == code
                opp = x["away_name"] if is_home else x["home_name"]
                my = x["home_score"] if is_home else x["away_score"]
                ot = x["away_score"] if is_home else x["home_score"]
                res = "W" if (my or 0) > (ot or 0) else "L"
                form_rows.append(f"<tr><td>{esc(code)}</td><td>{esc(x['date'])}</td><td>{'vs' if is_home else 'at'} {esc(opp)}</td><td class='num'>{my}-{ot}</td><td><strong>{res}</strong></td></tr>")
        if form_rows:
            bod += f"<h2>Recent form</h2><div class='tw'><table><thead><tr><th>Team</th><th>Date</th><th>Opponent</th><th class='num'>Sets</th><th>Result</th></tr></thead><tbody>{''.join(form_rows)}</tbody></table></div>"

        same = [x for x in pvl_by_date.get(g["date"], []) if x["slug"] != g["slug"]]
        if same:
            bod += f"<h2>Other matches on {esc(long_date(g['date']))}</h2>" + pvl_match_table(same)
        bod += f'<p class="note">Data from the official PVL match schedule. Retrieved {esc(UPDATED)}.</p>'
        # NOTE: the SportsEvent schema must be passed here - page() rebuilds
        # the <head> from the body slice, so the schema given to head() above
        # is discarded unless it is passed through (this was missing, so PVL
        # game pages shipped with no SportsEvent at all).
        page(url, re.sub("&ndash;", "-", title), desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1], schema)

    # teams
    for t in PVL["teams"]:
        tg = sorted([g for g in PVL["games"] if t["code"] in (g["home_code"], g["away_code"])], key=lambda x: x["date"])
        done = [g for g in tg if g["played"]]
        up = [g for g in tg if not g["played"]]
        url = f"/pvl-teams/{t['slug']}/"
        title = f"{t['name']} &ndash; Roster, Schedule and Results"
        bod = head(re.sub("&ndash;", "-", title), f"{t['name']} schedule, results and roster in the PVL.", url)
        bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), ("Teams", "/pvl-standings/"), (t["name"], None)])
        bod += f"<h1>{esc(t['name'])}</h1>"
        bod += f'<p class="lede">{len(tg)} matches in our archive &middot; first {esc(t["first"])} &middot; latest {esc(t["last"])}</p>'
        if t.get("logo"):
            bod += f'<p><img src="{esc(t["logo"])}" alt="{esc(t["name"])} logo" width="72" height="72" loading="lazy"></p>'
        roster = [p for p in PVL["players"] if p["code"] == t["code"]]
        if roster:
            roster.sort(key=lambda p: (p["position"] or "ZZ", p["name"]))
            trs = "".join(f"<tr><td><a href=\"/pvl-players/{p['slug']}/\">{esc(p['name'])}</a></td><td class='num'>{esc(p['number'] or '&mdash;')}</td><td>{esc(p['position'] or '&mdash;')}</td><td>{esc(p['info'].get('Height') or '&mdash;')}</td></tr>" for p in roster)
            bod += f"<h2>Roster</h2><div class='tw'><table><thead><tr><th>Player</th><th class='num'>No.</th><th>Position</th><th>Height</th></tr></thead><tbody>{trs}</tbody></table></div>"
        bod += "<h2>Upcoming matches</h2>" + (pvl_match_table(up[:10], show_date=True) if up else '<p class="lede">No upcoming matches listed.</p>')
        bod += "<h2>Recent results</h2>" + (pvl_match_table(list(reversed(done))[:15], show_date=True) if done else '<p class="lede">No completed matches in the archive.</p>')
        team_desc = f"{t['name']} roster, schedule and results in the PVL: {len(tg)} matches in our archive, upcoming fixtures and recent results in Philippine Time."
        if len(team_desc) < 140:
            team_desc = f"{t['name']} roster, schedule and results in the PVL: {len(tg)} matches in our archive, upcoming fixtures, recent results and full match history in Philippine Time."
        page(url, re.sub("&ndash;", "-", f"{t['name']} - Roster, Schedule and Results"), team_desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # players
    for p in PVL["players"]:
        url = f"/pvl-players/{p['slug']}/"
        title = f"{p['name']} &ndash; {p['team']} Player Profile"
        info = p.get("info", {})
        desc = f"{p['name']}, {p['position'] or 'player'} for the {p['team']}. Height, school, birthday and profile, plus recent team results and match history in Philippine Time."
        if len(desc) > 160:
            desc = f"{p['name']}, {p['position'] or 'player'} for the {p['team']}. Height, school, birthday and profile, plus recent team results in Philippine Time."
        elif len(desc) < 140:
            desc = f"{p['name']}, {p['position'] or 'player'} for the {p['team']}. Height, school, birthday and profile, plus recent team results, match history and standings in Philippine Time."
        bod = head(re.sub("&ndash;", "-", title), desc, url)
        team_link = f"/pvl-teams/{p['slug_team']}/" if p.get("has_team_page") else None
        bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), (p["team"], team_link), (p["name"], None)])
        bod += f"<h1>{esc(p['name'])}</h1>"
        bod += f'<p class="lede">{esc(p["team"])} &middot; {esc(p["position"] or "Position not listed")}{(" &middot; #" + esc(p["number"])) if p["number"] else ""}</p>'
        bod += '<div class="card"><div class="kv">'
        for k in ("Position", "Height", "School", "Birthday", "Birth Place"):
            v = info.get(k)
            bod += f"<div>{k}</div><div>{esc(v) if v else '&mdash;'}</div>"
        bod += "</div></div>"
        if p.get("bio"):
            bod += f"<h2>Profile</h2><p>{esc(p['bio'])}</p>"
        tg = [g for g in PVL["games"] if p["code"] in (g["home_code"], g["away_code"]) and g["played"]]
        tg.sort(key=lambda x: x["date"], reverse=True)
        if tg:
            bod += f"<h2>Team results in our archive</h2>" + pvl_match_table(tg[:10], show_date=True)
        if url not in CONTROL_NO_C1:
            _cur = max(confs)
            _rows = PVL["standings"].get(str(_cur), [])
            _row = next((r for r in _rows if r["code"] == p["code"]), None)
            _recent = []
            for _g in tg[:5]:
                _mine = _g["home_score"] if _g["home_code"] == p["code"] else _g["away_score"]
                _theirs = _g["away_score"] if _g["home_code"] == p["code"] else _g["home_score"]
                _recent.append((_g["date"], "W" if (_mine or 0) > (_theirs or 0) else "L"))
            bod += pvl_player_reading(p, conf_label[_cur], _row, _recent,
                                      [q for q in PVL["players"] if q["code"] == p["code"]],
                                      PVL["players"])
        bod += f'<p class="note">Profile data from the official PVL player pages. Retrieved {esc(UPDATED)}.</p>'
        page(url, re.sub("&ndash;", "-", f"{p['name']} - {p['team']}"), desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_static():
    pages = {
        "/about/": ("About This Site", "What this site covers and how the data is compiled: NBA and PVL schedules, scores and standings in Philippine Time, with no betting odds or news.",
                    """<h1>About This Site</h1>
<p>This site publishes structured schedules, results and standings for the NBA and the Premier Volleyball League (PVL), with every date and time converted to Philippine Time (UTC+8).</p>
<p>The goal is narrow on purpose: if you want to know what time a game starts in Manila, who won yesterday, or where a team sits in the standings, you should get that answer from a table, not from a news article.</p>
<h2>What we cover</h2>
<ul>
<li>NBA: the full {season} schedule, game pages with quarter scores, team pages, player season averages, and standings compiled from completed regular-season games.</li>
<li>PVL: schedules, match pages with set scores, conference standings, team rosters and player profiles.</li>
</ul>
<h2>What we do not do</h2>
<ul>
<li>No betting odds and no bookmaker links.</li>
<li>No news, previews, predictions or rumors.</li>
<li>No pages without real underlying data.</li>
</ul>
<p>We are not affiliated with the NBA, the PVL or any broadcaster.</p>
<p>Edited by <a href="/author/miguel-santos/">Miguel Santos</a>, who compiles the schedules, scores and standings published here.</p>""".replace("{season}", D["season"])),
        "/methodology/": ("How This Site Compiles Scores and Standings", "Methodology: how NBA and PVL schedules, scores, player averages and standings are compiled, what counts and what does not, and how often the site updates.",
                    """<h1>Methodology</h1>
<p>This page explains how the numbers on this site are produced, so a reader can check them against the official sources.</p>
<h2>What counts as a game</h2>
<p><strong>NBA:</strong> only regular-season games count toward standings and player season averages. Preseason games are listed on schedule pages and labelled as preseason, but they do not count: a player who only appeared in preseason games has no player page, and a preseason result never moves the standings.</p>
<p><strong>PVL:</strong> every match on the official PVL schedule counts, grouped by conference. A match is listed as played only once the official schedule reports set scores.</p>
<h2>Player season averages (NBA)</h2>
<p>Season totals and per-game averages are aggregated from the box scores of completed regular-season games. A player gets a page only after playing at least 6 games and averaging at least 10 minutes per game; below that the sample is too small to be a useful season line. Totals are recomputed from the box scores on every build, never copied from a standings feed.</p>
<h2>Standings</h2>
<p><strong>NBA:</strong> wins and losses are counted from completed regular-season games in our dataset, then ranked by win percentage and point differential. We do not copy an official standings feed, so figures may lag a live broadcast by a few minutes and may differ slightly from the league&rsquo;s tiebreak order.</p>
<p><strong>PVL:</strong> match points follow the league system: 3 points for a 3-0 or 3-1 win, 2 points for a 3-2 win, and 1 point for a 2-3 loss. Ties are broken by wins, then set difference.</p>
<h2>Time zone</h2>
<p>Every date and time on this site is Philippine Time (UTC+8). Tip-off times arrive in UTC and are converted at build time. A US evening game therefore usually appears on the following Philippine calendar day.</p>
<h2>Update rhythm</h2>
<p>Pages are rebuilt three times a day (08:05, 12:05 and 19:05 Philippine Time). A game turns final on the next rebuild after it ends. Scores are never estimated: a scheduled game shows no score until the result is in.</p>
<h2>Corrections</h2>
<p>If a score, date or standing is wrong, report it through the <a href="/contact/">contact page</a> with the page URL and the source that shows the correct figure. Corrections are checked against the official source and applied in the next build.</p>"""),
        "/data-sources/": ("Data Sources", "Where every number on this site comes from: ESPN public scoreboards for the NBA and the official PVL website for PVL schedules, results and rosters.",
                    """<h1>Data Sources</h1>
<p>Every number on this site traces to one of the two sources below. We do not buy data, scrape betting sites, or invent figures.</p>
<h2>NBA: ESPN public scoreboards</h2>
<p>Schedule, scores, quarter scores and box scores come from ESPN&rsquo;s public scoreboard endpoints, queried by date. The same endpoints supply team names, venues and tip-off times in UTC, which we convert to Philippine Time. Player season averages are our own aggregation of those box scores; ESPN does not supply them.</p>
<h2>PVL: the official PVL website</h2>
<p>Schedule, results, set scores, conference standings, team rosters and player profiles come from the official PVL website (pvl.ph). Match pages carry the venue and set scores exactly as the official schedule reports them.</p>
<h2>What we do not use</h2>
<ul>
<li>No betting odds or bookmaker feeds.</li>
<li>No unofficial aggregators or fan wikis.</li>
<li>No predictions, rumors or transfer news.</li>
</ul>
<h2>Freshness</h2>
<p>Both sources are re-queried three times a day (08:05, 12:05 and 19:05 Philippine Time). The footer of every page shows the last data refresh. If a source is unreachable, the build keeps the last good data instead of publishing an empty page.</p>"""),
        "/how-we-update/": ("How We Update This Site", "Data sources, update frequency and how to read the standings tables: ESPN scoreboards for the NBA and the official PVL site, refreshed daily.",
                            """<h1>How We Update This Site</h1>
<h2>Sources</h2>
<ul>
<li><strong>NBA schedule and scores:</strong> ESPN public scoreboard endpoints, queried by date. Tip-off times arrive in UTC and are converted to Philippine Time (UTC+8) at build time.</li>
<li><strong>NBA player stats:</strong> box scores from completed regular-season games, aggregated into season totals and per-game averages.</li>
<li><strong>PVL schedule and results:</strong> the official PVL website match schedule, including set scores for completed matches.</li>
<li><strong>PVL player profiles:</strong> the official PVL player pages.</li>
</ul>
<h2>How often it updates</h2>
<p>Pages are regenerated after each game window. Only pages affected by new data are rebuilt, so the site stays fast and cheap to host.</p>
<h2>How standings are calculated</h2>
<p><strong>NBA:</strong> we count wins and losses from completed regular-season games in our dataset, then rank by win percentage and point differential. Preseason games do not count. We do not copy an official standings feed, so figures may lag a live broadcast by a few minutes and may differ slightly from the league&rsquo;s tiebreak order.</p>
<p><strong>PVL:</strong> match points follow the league system: 3 points for a 3-0 or 3-1 win, 2 points for a 3-2 win, and 1 point for a 2-3 loss. Ties are broken by wins, then set difference.</p>
<h2>Time zone</h2>
<p>Every date on this site is a Philippine calendar date. A US evening game will usually appear on the following Philippine day. This is deliberate: it matches what you actually see on the clock in Manila.</p>"""),
        "/privacy/": ("Privacy Policy", "What this site does and does not collect: no accounts, no tracking cookies and no advertising profiles. Hosting logs and outbound links explained.",
                      """<h1>Privacy Policy</h1>
<p>This is a static website. Pages are pre-built HTML files; there is no login, no account, and no comment system.</p>
<h2>What we do not collect</h2>
<ul><li>No names, email addresses or phone numbers.</li><li>No user accounts and no cookies for tracking you across sites.</li><li>No advertising profiles.</li></ul>
<h2>Hosting logs</h2>
<p>Our hosting provider keeps standard access logs (IP address, user agent, requested URL) for security and performance. These are handled by the host under its own policy.</p>
<h2>Outbound links</h2>
<p>Some pages link to other websites. Once you leave this site, the privacy policy of the destination applies.</p>
<h2>Contact</h2>
<p>Questions about this policy can be sent through the <a href="/contact/">contact page</a>.</p>"""),
        "/contact/": ("Contact", "How to reach the site owner: report a wrong score, date or standing by email with the page URL and the source that shows the correct figure.", """<h1>Contact</h1>
<p>For corrections, data errors or removal requests, email <strong>editor@rgyyui.com</strong>.</p>
<p>Please include the exact page URL and, if you are reporting a score error, the source that shows the correct figure. Data corrections are usually applied in the next build.</p>
<h2>Corrections policy</h2>
<p>If a score, date or standing is wrong, we fix it against the official source rather than guessing. Pages that cannot be verified are marked as unverified or left blank.</p>"""),
    }
    for url, (title, desc, block) in pages.items():
        bod = head(title, desc, url) + crumb([("Home", "/"), (title, None)]) + block
        page(url, title, desc, bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_index_pages():
    # NBA teams index
    url = "/nba-teams/"
    bod = head("NBA Teams 2026-27 &ndash; Schedules, Results and Records", "All 30 NBA teams with schedule, results and record pages.", url)
    bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Teams", None)])
    bod += f"<h1>NBA Teams {D['season']}</h1><p class=\"lede\">Every team page lists the remaining schedule, completed results, season record and roster stats.</p>"
    for conf in ("east", "west"):
        bod += f"<h2>{conf.title()}ern Conference</h2><div class='grid g3'>"
        for t in sorted([x for x in NBA["teams"] if x.get("conf") == conf], key=lambda x: x["name"]):
            bod += f'<div class="card"><h3><a href="/nba-teams/{t["slug"]}/">{esc(t["name"])}</a></h3><p class="note">{esc(t.get("record") or "")}</p><a href="/nba-teams/{t["slug"]}/schedule/">View schedule</a></div>'
        bod += "</div>"
    page(url, "NBA Teams - Schedules and Records", "All 30 NBA teams with schedule, results and record pages for the {season} season, grouped by Eastern and Western Conference in Philippine Time.".format(season=D['season']), bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # NBA players leaderboard
    url = "/nba-players/"
    pl = sorted(NBA["players"], key=lambda x: -x["ppg"])[:100]
    rows = "".join(
        f"<tr><td class='num'>{i}</td><td><a href=\"/nba-players/{p['slug']}/\">{esc(p['name'])}</a></td>"
        f"<td><a href=\"/nba-teams/{p['team_slug']}/\">{esc(p['team'])}</a></td><td class='num'>{p['gp']}</td>"
        f"<td class='num'>{p['ppg']}</td><td class='num'>{p['rpg']}</td><td class='num'>{p['apg']}</td></tr>"
        for i, p in enumerate(pl, 1))
    bod = head(f"NBA Player Stats {D['season']} &ndash; Scoring Leaders", f"Top 100 NBA scorers in {D['season']} with points, rebounds and assists per game.", url)
    bod += crumb([("Home", "/"), ("NBA", "/nba-schedule-philippines-time/"), ("Players", None)])
    bod += f"<h1>NBA Player Stats {D['season']}</h1>"
    bod += f'<p class="lede">Top 100 by points per game, computed from completed game box scores. Players need at least 6 games and 10 minutes per game to qualify. Last computed {esc(UPDATED)}.</p>'
    bod += f"<div class='tw'><table><thead><tr><th class='num'>#</th><th>Player</th><th>Team</th><th class='num'>GP</th><th class='num'>PPG</th><th class='num'>RPG</th><th class='num'>APG</th></tr></thead><tbody>{rows}</tbody></table></div>"
    page(url, f"NBA Player Stats {D['season']} - Scoring Leaders", "NBA scoring leaders for the {season} season: the top 100 players by points per game, with rebounds, assists and games played, in Philippine Time.".format(season=D['season']), bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # PVL teams index
    url = "/pvl-teams/"
    bod = head("PVL Teams &ndash; Rosters, Schedules and Results", "All PVL teams with rosters, schedules and results.", url)
    bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), ("Teams", None)])
    bod += "<h1>PVL Teams</h1><p class=\"lede\">Current and past PVL clubs in our archive, with roster and match history.</p>"
    bod += "<div class='grid g3'>"
    for t in PVL["teams"]:
        bod += f'<div class="card"><h3><a href="/pvl-teams/{t["slug"]}/">{esc(t["name"])}</a></h3><p class="note">{t["games"]} matches &middot; {esc(t["first"])} to {esc(t["last"])}</p></div>'
    bod += "</div>"
    page(url, "PVL Teams - Rosters and Schedules", "All PVL teams with rosters, schedules and results: current and past clubs in our archive, with match history and player profiles for each team.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])

    # PVL players index
    url = "/pvl-players/"
    bod = head("PVL Players &ndash; Profiles by Team", "PVL player profiles grouped by team: position, height, school.", url)
    bod += crumb([("Home", "/"), ("PVL", "/pvl-schedule/"), ("Players", None)])
    bod += "<h1>PVL Players</h1><p class=\"lede\">Profiles from the official PVL player pages, grouped by club.</p>"
    by_team = collections.defaultdict(list)
    for p in PVL["players"]:
        by_team[p["team"]].append(p)
    for team in sorted(by_team):
        ps = sorted(by_team[team], key=lambda x: (x["position"] or "ZZ", x["name"]))
        links = " &middot; ".join(f'<a href="/pvl-players/{p["slug"]}/">{esc(p["name"])}</a>' for p in ps)
        bod += f"<h2>{esc(team)}</h2><p>{links}</p>"
    page(url, "PVL Players - Profiles by Team", "PVL player profiles grouped by team: position, height, school and birthday for every player in our archive, with links to each profile page.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_author_page():
    url = "/author/miguel-santos/"
    schema = {"@context": "https://schema.org", "@type": "Person",
              "name": "Miguel Santos", "url": SITE + url,
              "jobTitle": "Editor, Rgyyui"}
    bod = head("Miguel Santos - Editor, Rgyyui",
               "Miguel Santos is the editor of Rgyyui. He compiles the NBA and PVL schedules, scores and standings published on this site.",
               url, schema)
    bod += crumb([("Home", "/"), ("About", "/about/"), ("Miguel Santos", None)])
    bod += """<h1>Miguel Santos</h1>
<p class="lede">Editor, Rgyyui</p>
<p>Miguel Santos edits Rgyyui. He compiles the NBA and PVL schedules, scores and standings published on this site: checking each day&rsquo;s results against the official sources, keeping the standings arithmetic honest, and fixing errors readers report.</p>
<h2>What he is responsible for</h2>
<ul>
<li>Daily NBA and PVL results: scores, quarter and set breakdowns, and final status.</li>
<li>Standings: wins, losses and points counted from completed games only, in Philippine Time.</li>
<li>Player pages: season averages aggregated from completed regular-season box scores.</li>
<li>Corrections: every reported error is checked against the official source before it is fixed.</li>
</ul>
<p>Questions or corrections go through the <a href="/contact/">contact page</a>.</p>"""
    page(url, "Miguel Santos - Editor, Rgyyui",
         "Miguel Santos is the editor of Rgyyui. He compiles the NBA and PVL schedules, scores and standings published on this site.",
         bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1],
         schema)


def build_sitemap_index():
    # html sitemap
    groups = [
        ("NBA", [("/nba-schedule-today/", "NBA schedule today"), ("/nba-scores-today/", "NBA scores today"),
                 ("/nba-results-yesterday/", "NBA results yesterday"), ("/nba-schedule-philippines-time/", "NBA schedule in PH time"),
                 ("/nba-standings/", "NBA standings"), ("/what-time-is-the-nba-game-today-philippines/", "What time is the game today")]),
        ("PVL", [("/pvl-schedule/", "PVL schedule"), ("/pvl-schedule-today/", "PVL schedule today"),
                 ("/pvl-results-today/", "PVL results today"), ("/pvl-standings/", "PVL standings")]),
        ("Site", [("/about/", "About this site"), ("/how-we-update/", "How we update"),
                 ("/methodology/", "Methodology"), ("/data-sources/", "Data sources"),
                 ("/author/miguel-santos/", "Editor: Miguel Santos"),
                 ("/nba-players/", "NBA players"), ("/nba-teams/", "NBA teams"),
                 ("/pvl-players/", "PVL players"), ("/pvl-teams/", "PVL teams"),
                 ("/privacy/", "Privacy policy"), ("/contact/", "Contact")]),
    ]
    url = "/sitemap/"
    bod = head("Sitemap", "HTML index of every section on this site.", url)
    bod += crumb([("Home", "/"), ("Sitemap", None)]) + "<h1>Sitemap</h1>"
    for name, items in groups:
        bod += f"<h2>{name}</h2><ul>" + "".join(f'<li><a href="{u}">{t}</a></li>' for u, t in items) + "</ul>"
    bod += "<h2>NBA teams</h2><ul>" + "".join(f'<li><a href="/nba-teams/{t["slug"]}/">{esc(t["name"])}</a></li>' for t in NBA["teams"]) + "</ul>"
    bod += "<h2>NBA game days</h2><ul>" + "".join(f'<li><a href="/nba-schedule/{d}/">{d}</a></li>' for d in nba_dates) + "</ul>"
    bod += "<h2>PVL teams</h2><ul>" + "".join(f'<li><a href="/pvl-teams/{t["slug"]}/">{esc(t["name"])}</a></li>' for t in PVL["teams"]) + "</ul>"
    page(url, "Sitemap", "Index of every section on this site: NBA and PVL schedules, standings, teams and players, plus game days and the about, privacy and contact pages.", bod[bod.find("<body>"):].split('<main><div class="wrap">')[-1])


def build_404():
    body = head("Page Not Found", "The page you requested does not exist. It may have been part of an older version of the site. Use the homepage to find schedules, scores and standings.", "/404.html")
    body = body.replace('<link rel="canonical" href="https://rgyyui.com/404.html">', '<meta name="robots" content="noindex">')
    body += """<h1>Page not found</h1>
<p class="lede">This page does not exist. It may have been part of an older version of the site.</p>
<p><a class="cta" href="/">Go to the homepage</a></p>
<h2>Popular sections</h2>
<ul><li><a href="/nba-schedule-today/">NBA schedule today</a></li><li><a href="/nba-standings/">NBA standings</a></li><li><a href="/pvl-schedule/">PVL schedule</a></li><li><a href="/pvl-standings/">PVL standings</a></li></ul>"""
    write("/404.html", body)


def sitemap_lastmod(u):
    """Real <lastmod> for a sitemap entry (BUG-3/F-03 fix).

    Date/game pages carry their date in the URL (/nba-schedule/2026-11-28/,
    /nba-games/...-2026-11-28/): the page content is final as of that date,
    so it is the honest last-modified date, capped at today (a scheduled
    future game has not happened yet). Every other page is regenerated on
    every build, so the build date (PHT) is its true last-modified date.
    """
    m = re.search(r"(\d{4}-\d{2}-\d{2})/?$", u)
    if m:
        try:
            d = datetime.date.fromisoformat(m.group(1))
        except ValueError:
            d = None
        if d is not None and d <= TODAY:
            return d.isoformat()
    return TODAY.isoformat()


def main():
    if os.path.exists(DIST):
        shutil.rmtree(DIST)
    os.makedirs(DIST, exist_ok=True)
    # Root-level static files (IndexNow key, etc.): dist/ is wiped on every
    # build, so anything that must survive a rebuild lives in static/ and is
    # copied back here. Never place the key file in dist/ by hand.
    static_dir = os.path.join(ROOT, "static")
    if os.path.isdir(static_dir):
        for name in sorted(os.listdir(static_dir)):
            src = os.path.join(static_dir, name)
            if os.path.isfile(src):
                shutil.copy(src, os.path.join(DIST, name))
    build_home()
    build_nba_listing_pages()
    build_nba_season_schedule()
    build_nba_game_pages()
    build_nba_h2h()
    build_nba_standings()
    build_nba_teams()
    build_nba_players()
    build_what_time_page()
    build_pvl()
    build_index_pages()
    build_static()
    build_author_page()
    build_sitemap_index()
    build_404()

    # robots
    with open(os.path.join(DIST, "robots.txt"), "w") as f:
        f.write(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")

    # llms.txt — AI-assistant guide, kept out of the sitemap (not a page)
    with open(os.path.join(DIST, "llms.txt"), "w", encoding="utf-8") as f:
        f.write(LLMS_TXT.replace("{season}", D["season"]))

    # sitemap
    seen, clean = set(), []
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        clean.append(u)
    with open(os.path.join(DIST, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for u in clean:
            f.write(f"<url><loc>{SITE}{u}</loc><lastmod>{sitemap_lastmod(u)}</lastmod></url>\n")
        f.write("</urlset>\n")

    # count actual html files
    n_html = sum(1 for _ in glob_files(DIST))
    print(f"pages_written={pages_written} sitemap={len(clean)} html_files={n_html}")


def glob_files(root):
    for dp, dn, fn in os.walk(root):
        for x in fn:
            if x.endswith(".html"):
                yield os.path.join(dp, x)


if __name__ == "__main__":
    main()
