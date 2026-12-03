#!/bin/bash
# Copies today's and yesterday's click counters from DynamoDB (written by the kvak-redirect Lambda) into the
# vacancy_clicks table. Absolute values, so running it again changes nothing. Called by publish_stats.sh.
set -euo pipefail
cd /opt/kvak
# shellcheck source=/dev/null
source ./env.sh                                     # REGION
TABLE=$(sed -n 's/^CLICKS_TABLE=//p' .env)           # SSM ${PARAM_PREFIX}/CLICKS_TABLE, created by Terraform
[ -n "$TABLE" ] || { echo "CLICKS_TABLE is not set: nothing to sync"; exit 0; }

for day in "$(date -u +%F)" "$(date -u -d yesterday +%F)"; do
  aws dynamodb query --region "$REGION" --table-name "$TABLE" --output json \
      --key-condition-expression "#d = :d" --expression-attribute-names '{"#d": "day"}' \
      --expression-attribute-values "{\":d\": {\"S\": \"${day}\"}}" |
    python3 -c '
import json, re, sys
day = sys.argv[1]
assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
rows = [(int(i["vacancy_id"]["N"]), int(i["clicks"]["N"])) for i in json.load(sys.stdin)["Items"]]
if rows:
    values = ",".join(f"(DATE \x27{day}\x27, {v}, {c})" for v, c in rows)
    print(f"INSERT INTO vacancy_clicks (day, vacancy_id, clicks) VALUES {values} "
          "ON CONFLICT (day, vacancy_id) DO UPDATE SET clicks = EXCLUDED.clicks;")
' "$day" |
    docker exec -i kvak-postgres-1 psql -U kvak -d kvak -q -v ON_ERROR_STOP=1
done
echo "clicks synced"
