#!/bin/bash
# Heartbeat for the CloudWatch alarm in infra/monitoring.tf: Kvak/ScanAgeMinutes = minutes since the last finished
# scan. Called by publish_stats.sh (kvak-stats.timer, every 5 minutes). If the database does not answer, nothing
# is sent, and a missing heartbeat fires the alarm too.
set -euo pipefail
cd /opt/kvak
# shellcheck source=/dev/null
source ./env.sh                                   # REGION
age=$(docker exec kvak-postgres-1 psql -U kvak -d kvak -tAq -v ON_ERROR_STOP=1 -c \
  "SELECT coalesce(round(extract(epoch FROM now() - max(finished_at)) / 60), 0)::int
   FROM scan_runs WHERE status IN ('completed', 'partial')")
[[ "$age" =~ ^[0-9]+$ ]] || { echo "unexpected scan age: ${age}" >&2; exit 1; }
aws cloudwatch put-metric-data --region "$REGION" --namespace Kvak --metric-name ScanAgeMinutes --value "$age"
echo "heartbeat: last scan ${age} min ago"
