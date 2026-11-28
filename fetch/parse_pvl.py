#!/usr/bin/env python3
"""Parse PVL match cards from filter-by-conference snapshots into structured JSON."""
import json, os, re, html, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, "snapshots", "pvl")
DATA = os.path.join(ROOT, "data")

CONF_NAMES = {
    21: "2026 All Filipino Conference",
    20: "2026 Invitational Conference",
    19: "2026 PVL On Tour",
    18: "2026 All Filipino Conference",
    17: "2025 Reinforced Conference",
    16: "2025 Invitational Conference",
    15: "2025 PVL On Tour",
    14: "2024-2025 All Filipino Conference",
    13: "2024 Invitational Conference",
    12: "2024 Reinforced Conference",
    11: "2024 All Filipino Conference",
    10: "2023 All Filipino Conference On Tour",
    9: "2023 Invitational Conference",
    8: "2023 All Filipino Conference",
    7: "2022 Reinforced Conference",
    6: "2022 Invitational Conference",
    5: "2022 Open Conference",
    4: "2021 Open Conference",
}

TEAM_NAMES = {
    "AKA": "Akari Chargers", "CAP": "Capital1 Solar Spikers", "CMF": "Choco Mucho Flying Titans",
    "CCS": "Creamline Cool Smashers", "FFF": "Farm Fresh Foxies", "PVL": "PVL",
    "GTH": "Galeries Tower Highrisers", "NXL": "Nxled Chameleons", "NXC": "Nxled Chameleons",
    "HSH": "PLDT High Speed Hitters", "ZUS": "ZUS Coffee Thunderbelles", "PGA": "Petro Gazz Angels",
    "CHC": "Choco Mucho Flying Titans", "CHO": "Choco Mucho Flying Titans",
    "PLT": "PLDT High Speed Hitters", "SGA": "Strong Group Athletics",
    "CTC": "Chery Tiggo Crossovers", "CTS": "Chery Tiggo Crossovers",
    "BAL": "BaliPure Purest Water Defenders", "ARMY": "Army Black Mamba",
    "MAR": "Marinerang Pilipina", "MOT": "Motolite Power Builders",
    "PER": "Perlas Spikers", "BAN": "BanKo Perlas Spikers",
    "ADM": "Adamson Lady Falcons", "UST": "UST Golden Tigresses",
    "UP": "UP Fighting Maroons", "DLSU": "DLSU Lady Spikers",
    "FEU": "FEU Lady Tamaraws", "AU": "Arellano Lady Chiefs",
    "SSC": "San Sebastian Lady Stags", "LPU": "Lyceum Lady Pirates",
    "SBC": "San Beda Lady Red Spikers", "CSB": "CSB Lady Blazers",
    "GAL": "Galeries Tower Highrisers", "ZUSC": "ZUS Coffee Thunderbelles",
    "ABM": "Army Black Mamba",
    "BLP": "BaliPure Purest Water Defenders",
    "CSS": "Cignal HD Spikers",
    "EST": "Est Cola",
    "FOT": "Foton Tornadoes",
    "FTL": "F2 Logistics Cargo Movers",
    "GFD": "Gerflor Defenders",
    "HVF": "Ho Chi Minh City",
    "KSU": "Kobe Shinwa University",
    "KUR": "Kurashiki Ablaze",
    "PRL": "Perlas Spikers",
    "SLR": "Sta. Lucia Lady Realtors",
    "TPE": "King Whale Taipei",
    "VIE": "Vietnam National Team",
}

MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse_card(block, match_date, venue, conf_id, conf_name):
    # team codes: h3 after each img
    h3 = re.findall(r"<h3[^>]*>([^<]+)</h3>", block)
    imgs = re.findall(r'<img[^>]*src="([^"]+)"[^>]*alt="(HomeTeam|AwayTeam)"', block)
    scores = re.findall(r'match-card-score[^>]*>\s*([0-9]{1,3})\s*<', block)
    sets = re.findall(r"match-card-set-score[^>]*>\s*([0-9]{1,2})\s*<", block)
    winner_flags = re.findall(r"match-card-set-score[^>]*>\s*[0-9]{1,2}\s*<", block)
    pdf = re.findall(r'href="([^"]*match_results[^"]*\.pdf)"', block, re.I)
    note_m = re.search(r'match-card-set-scores text-white">([^<]+)<', block)
    note = clean(note_m.group(1)) if note_m else ""
    if len(h3) < 2:
        return None
    home_code, away_code = h3[0].strip(), h3[1].strip()
    home_score = int(scores[0]) if len(scores) > 0 else None
    away_score = int(scores[1]) if len(scores) > 1 else None
    # set scores: pattern home-set, away-set interleaved via the two d-flex blocks
    set_blocks = re.findall(r'<div class="match-card-set-scores[^"]*">(.*?)</div>\s*(?:<a[^>]*>.*?</a>)?\s*(<div class="match-card-set-scores[^"]*">.*?</div>)?', block, re.S)
    home_sets, away_sets = [], []
    groups = re.findall(r'<div class="match-card-set-scores text-white[^"]*"[^>]*>(.*?)(?=<a class="btn|</div>\s*</div>\s*<div class="col-12 text-center|$)', block, re.S)
    if len(groups) >= 2:
        home_sets = [int(x) for x in re.findall(r">\s*(\d{1,2})\s*<", groups[0])]
        away_sets = [int(x) for x in re.findall(r">\s*(\d{1,2})\s*<", groups[1])]
    # played = a final score exists. NOTE: a 3-0 sweep where the HOME team
    # scores 0 sets is still a played match (home_score == 0, not None).
    # The old check `home_score > 0` misclassified all 179 such sweeps
    # as unplayed (found by independent verification 2026-11-28).
    played = home_score is not None and away_score is not None
    return {
        "conf_id": conf_id,
        "conf_name": conf_name,
        "date": match_date,
        "venue": venue,
        "home_code": home_code,
        "away_code": away_code,
        "home_name": TEAM_NAMES.get(home_code, home_code),
        "away_name": TEAM_NAMES.get(away_code, away_code),
        "home_score": home_score,
        "away_score": away_score,
        "home_sets": home_sets,
        "away_sets": away_sets,
        "note": note,
        "pdf": pdf[0] if pdf else "",
        "played": played,
    }


def parse_file(conf_id):
    p = os.path.join(SNAP, f"conf_{conf_id}.html")
    if not os.path.exists(p) or os.path.getsize(p) < 1000:
        return []
    h = open(p, encoding="utf-8", errors="replace").read()
    # split by date headers
    parts = re.split(r'<div class="match-date fw-bold text-gray-900">([^<]+)</div>', h)
    out = []
    for i in range(1, len(parts), 2):
        header = clean(parts[i])
        body = parts[i + 1] if i + 1 < len(parts) else ""
        if "|" in header:
            ds, venue = header.split("|", 1)
        else:
            ds, venue = header, ""
        ds, venue = ds.strip(), venue.strip()
        m = re.match(r"(\w{3})\s+(\w{3})\s+(\d{1,2})", ds)
        if not m:
            continue
        mon, day = MONTHS.get(m.group(2), 0), int(m.group(3))
        # infer year: conferences 2026 (19-21), 2025 (15-17), 2024-25 (14), 2024 (11-13), 2023 (8-10), 2022 (5-7), 2021 (4)
        yr = 2026
        if conf_id in (15, 16, 17):
            yr = 2025
        elif conf_id == 14:
            yr = 2025 if mon <= 6 else 2024
        elif conf_id in (11, 12, 13):
            yr = 2024
        elif conf_id in (8, 9, 10):
            yr = 2023
        elif conf_id in (5, 6, 7):
            yr = 2022
        elif conf_id == 4:
            yr = 2021
        try:
            iso = datetime.date(yr, mon, day).isoformat()
        except ValueError:
            continue
        for blk in re.split(r'(?=<div class="col-md-6 col-sm-12">\s*<div class="match-card)', body):
            if "match-card-teams" not in blk:
                continue
            card = parse_card(blk, iso, venue, conf_id, CONF_NAMES.get(conf_id, f"Conference {conf_id}"))
            if card:
                out.append(card)
    return out


def main():
    allg = []
    parsed = 0
    for cid in sorted(CONF_NAMES):
        g = parse_file(cid)
        if g:
            parsed += 1
            print(f"conf {cid:>2} {CONF_NAMES[cid][:40]:<40} games={len(g):>4} played={sum(1 for x in g if x['played'])}")
        allg.extend(g)
    # dedupe by conf+date+teams
    seen, uniq = set(), []
    for g in allg:
        k = (g["conf_id"], g["date"], g["home_code"], g["away_code"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(g)

    # Guard: the conference snapshots in snapshots/pvl/ are not part of the
    # source package, and a daily run only refreshes the current conference.
    # Writing the parse result straight out would shrink the 819-game archive to
    # whatever one conference held that day, so merge into what is already on
    # disk: parsed rows win (fresh scores), older rows are kept.
    path = os.path.join(DATA, "pvl_games.json")
    existing = []
    if os.path.exists(path):
        try:
            with open(path) as fh:
                existing = json.load(fh)
        except Exception as exc:
            print("could not read existing pvl_games.json:", exc)
            existing = []
    if existing:
        have = {(g.get("conf_id"), g.get("date"), g.get("home_code"), g.get("away_code")) for g in uniq}
        kept = [
            g for g in existing
            if (g.get("conf_id"), g.get("date"), g.get("home_code"), g.get("away_code")) not in have
        ]
        if kept:
            print(f"kept {len(kept)} games from the existing pvl_games.json")
        uniq = uniq + kept
    if not uniq:
        print("no games parsed and none on disk - leaving pvl_games.json untouched")
        return

    uniq.sort(key=lambda x: (x["date"], x["home_code"]))
    json.dump(uniq, open(path, "w"), ensure_ascii=False, indent=1)
    print(f"TOTAL games={len(uniq)} played={sum(1 for x in uniq if x['played'])} (conferences parsed: {parsed})")
    codes = sorted({g['home_code'] for g in uniq} | {g['away_code'] for g in uniq})
    print("teams", len(codes), codes)
    print("date range", uniq[0]['date'], uniq[-1]['date'])


if __name__ == "__main__":
    main()
