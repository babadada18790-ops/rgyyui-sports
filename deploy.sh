#!/usr/bin/env bash
# Deploy dist/ to Netlify site 0887b35c-b730-4de2-b09e-50cdef6d2bd4
set -euo pipefail
cd "$(dirname "$0")"

SITE_ID="${NETLIFY_SITE_ID:-0887b35c-b730-4de2-b09e-50cdef6d2bd4}"
: "${NETLIFY_AUTH_TOKEN:?set NETLIFY_AUTH_TOKEN first}"

[ -d dist ] || { echo "dist/ missing, run build/site.py first"; exit 1; }

ZIP=site-deploy.zip
rm -f "$ZIP"
( cd dist && zip -qr "../$ZIP" . -x "*.DS_Store" )
echo "zip size: $(du -h "$ZIP" | cut -f1)"

RESP=$(curl -s -X POST \
  -H "Authorization: Bearer $NETLIFY_AUTH_TOKEN" \
  -H "Content-Type: application/zip" \
  --data-binary "@$ZIP" \
  "https://api.netlify.com/api/v1/sites/$SITE_ID/deploys")

DEPLOY_ID=$(printf '%s' "$RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))" 2>/dev/null || true)
if [ -z "$DEPLOY_ID" ]; then
  echo "deploy request failed:"; printf '%s\n' "$RESP" | head -c 600; exit 1
fi
echo "deploy id: $DEPLOY_ID"

for i in $(seq 1 40); do
  STATE=$(curl -s -H "Authorization: Bearer $NETLIFY_AUTH_TOKEN" \
    "https://api.netlify.com/api/v1/deploys/$DEPLOY_ID" \
    | python3 -c "import sys,json; print(json.load(sys.stdin).get('state',''))")
  echo "  state: $STATE"
  [ "$STATE" = "ready" ] && break
  [ "$STATE" = "error" ] && { echo "deploy errored"; exit 1; }
  sleep 6
done

rm -f "$ZIP"
echo "DEPLOY_DONE https://rgyyui.com/"
