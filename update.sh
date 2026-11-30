#!/usr/bin/env bash
# Daily refresh: fetch changed data, rebuild, guard, deploy.
#
# Safe to run every day:
#   - NBA snapshots are cached per day once every game is final;
#     unsettled days are re-fetched each run, so finals land on the
#     next run (a snapshot cached before tip-off used to stay scheduled
#     forever - 2026-11-29 fix).
#   - PVL only refreshes the current conference; parse_pvl.py merges into the
#     existing archive instead of replacing it.
#   - build/guard.py refuses to deploy if any page family shrank (the player
#     pages are the ones that did once already).
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p logs snapshots/nba_summary snapshots/pvl
STAMP=$(date '+%Y-%m-%d %H:%M:%S')

echo "[$STAMP] update start"

count_html() { if [ -d "$1" ]; then find "$1" -name '*.html' | wc -l | tr -d ' '; else echo 0; fi; }
count_index() { if [ -d "$1" ]; then find "$1" -mindepth 2 -maxdepth 2 -name 'index.html' | wc -l | tr -d ' '; else echo 0; fi; }

BEFORE_HTML=$(count_html dist)
BEFORE_NBA=$(count_index dist/nba-players)
BEFORE_PVL=$(count_index dist/pvl-players)

# 1) NBA: last 7 days + tomorrow (cache makes repeat runs free).
#    The 7-day lookback is deliberate: a day whose games finish after it
#    leaves a short window would otherwise stay SCHEDULED forever
#    (ESPN date 20261127 stranded 11 games on 2026-11-28 PHT, backfilled
#    manually 2026-11-29). Re-fetching an all-final day is a cache hit.
if date -d '7 days ago' +%F >/dev/null 2>&1; then
  START=$(date -d '7 days ago' +%F)
  TMRW=$(date -d 'tomorrow' +%F)
else
  START=$(date -v-7d +%F)
  TMRW=$(date -v+1d +%F)
fi
python3 fetch/fetch_nba.py "$START" "$TMRW"
python3 fetch/fetch_nba_summary.py

# 2) PVL: current conference schedule + standings.
#    Written to conf_<id>.html because that is the filename parse_pvl.py reads.
PVL_CONF="${PVL_CONF:-21}"
TMP=$(mktemp)
if curl -sf -X POST 'https://pvl.ph/filter-by-conference' -d "conferenceId=${PVL_CONF}" \
     -A 'Mozilla/5.0' -H 'X-Requested-With: XMLHttpRequest' -o "$TMP" \
   && [ "$(wc -c < "$TMP")" -gt 1000 ]; then
  mv "$TMP" "snapshots/pvl/conf_${PVL_CONF}.html"
  echo "pvl: refreshed conf_${PVL_CONF}.html"
else
  rm -f "$TMP"
  echo "pvl: fetch failed, keeping the existing conf_${PVL_CONF}.html"
fi
python3 fetch/parse_pvl.py

# 3) rebuild
python3 build/build_data.py
python3 build/site.py

# 4) checks - fail fast before deploying
python3 build/verify.py | tail -6
python3 build/verify_data.py
python3 build/guard.py
python3 build/url_check.py

AFTER_HTML=$(count_html dist)
AFTER_NBA=$(count_index dist/nba-players)
AFTER_PVL=$(count_index dist/pvl-players)
echo "pages: html ${BEFORE_HTML} -> ${AFTER_HTML} | nba-players ${BEFORE_NBA} -> ${AFTER_NBA} | pvl-players ${BEFORE_PVL} -> ${AFTER_PVL}"

python3 - "$BEFORE_HTML" "$AFTER_HTML" "$BEFORE_NBA" "$AFTER_NBA" "$BEFORE_PVL" "$AFTER_PVL" <<'PY' >> logs/build-report.jsonl
import datetime as dt, json, sys
b_html, a_html, b_nba, a_nba, b_pvl, a_pvl = (int(x) for x in sys.argv[1:7])
print(json.dumps({
    "run_at_pht": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
    "html": {"before": b_html, "after": a_html, "delta": a_html - b_html},
    "nba_player_pages": {"before": b_nba, "after": a_nba, "delta": a_nba - b_nba},
    "pvl_player_pages": {"before": b_pvl, "after": a_pvl, "delta": a_pvl - b_pvl},
}))
PY

# 5) deploy (skip when no token)
if [ -n "${NETLIFY_AUTH_TOKEN:-}" ]; then
  bash deploy.sh
else
  echo "NETLIFY_AUTH_TOKEN not set - built only, not deployed"
fi

# 6) IndexNow (Bing only): push new / substantively changed URLs, never bulk.
#    Runs after the deploy so every submitted URL is live. Non-blocking: a
#    Bing outage must never fail a deploy (the push is recorded in
#    logs/indexnow.log; a failed push is retried by the next run's diff).
if [ -f build/push_indexnow.py ]; then
  mkdir -p logs
  python3 build/push_indexnow.py >> logs/indexnow.log 2>&1 \
    || echo "indexnow push failed (non-blocking, see logs/indexnow.log)"
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] update done"
