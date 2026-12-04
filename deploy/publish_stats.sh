#!/bin/bash
# Landing page stats: builds stats.json inside the running api container and uploads it to the site bucket
# (s3://$SITE_BUCKET/stats/stats.json, served by CloudFront next to the page). Started by kvak-stats.timer,
# which also sends the monitoring heartbeat (heartbeat.sh).
set -euo pipefail
cd /opt/kvak
# shellcheck source=/dev/null
source ./env.sh                                   # REGION
bash /opt/kvak/heartbeat.sh || echo "!! heartbeat failed (the CloudWatch alarm will notice)" >&2
SITE_BUCKET=$(sed -n 's/^SITE_BUCKET=//p' .env)    # from SSM ${PARAM_PREFIX}/SITE_BUCKET, written by deploy.sh
if [ -z "$SITE_BUCKET" ]; then
  echo "SITE_BUCKET is not set (SSM parameter missing): nothing to publish"
  exit 0
fi

/opt/kvak/sync_clicks.sh || echo "!! syncing clicks failed (stats are published anyway)" >&2

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
docker compose -f compose.prod.yml exec -T api python -m api.export_stats > "$tmp"
# never replace a good file with an empty or broken one
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert "totals" in d' "$tmp"

aws s3 cp "$tmp" "s3://${SITE_BUCKET}/stats/stats.json" --region "$REGION" --only-show-errors \
  --content-type "application/json; charset=utf-8" --cache-control "public, max-age=60"
echo "published stats.json ($(wc -c < "$tmp") bytes)"
