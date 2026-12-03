#!/bin/bash
# Daily database backup to S3 (started by kvak-backup.timer). Backups expire after 30 days (bucket lifecycle).
# Restore: aws s3 cp s3://<bucket>/backups/<file> - | gunzip | docker exec -i kvak-postgres-1 psql -U kvak -d kvak
set -euo pipefail
# shellcheck source=/dev/null
source /opt/kvak/env.sh
file="kvak-$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
docker exec kvak-postgres-1 pg_dump -U kvak -d kvak --no-owner --no-privileges | gzip |
  aws s3 cp - "s3://${BUCKET}/backups/${file}" --region "$REGION"
echo "backup s3://${BUCKET}/backups/${file}"
