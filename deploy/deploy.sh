#!/bin/bash
# Runs ON THE SERVER, as root, started by GitHub Actions through SSM Run Command:
#     /opt/kvak/deploy.sh <image tag (git sha)>
# Writes .env from SSM Parameter Store, pulls the image, (re)starts the stack, adds companies from the seed list,
# checks that every service is up, installs the daily backup timer and the landing page stats timer.
set -euo pipefail

TAG="${1:?usage: deploy.sh <image tag>}"
cd /opt/kvak
# shellcheck source=/dev/null
source ./env.sh            # REGION REGISTRY REPOSITORY BUCKET PARAM_PREFIX (written at first boot)
COMPOSE=(docker compose -f compose.prod.yml)

echo "== secrets from SSM ${PARAM_PREFIX}/"
umask 077
aws ssm get-parameters-by-path --region "$REGION" --path "${PARAM_PREFIX}/" --with-decryption \
    --query 'Parameters[].[Name,Value]' --output text |
  while IFS=$'\t' read -r name value; do printf '%s=%s\n' "${name##*/}" "$value"; done > .env.new
for required in POSTGRES_PASSWORD RABBITMQ_PASSWORD TELEGRAM_BOT_TOKEN; do
  grep -q "^${required}=" .env.new || { echo "missing SSM parameter ${PARAM_PREFIX}/${required}" >&2; exit 1; }
done
echo "KVAK_IMAGE=${REGISTRY}/${REPOSITORY}:${TAG}" >> .env.new
mv .env.new .env

echo "== pull ${REPOSITORY}:${TAG}"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
"${COMPOSE[@]}" pull --quiet

echo "== up"
"${COMPOSE[@]}" up -d --remove-orphans

echo "== seed companies (idempotent: only adds companies that are missing)"
"${COMPOSE[@]}" run --rm --no-deps api python scripts/seed_companies.py

echo "== health check"
# every long-running service must stay "running" for two checks in a row; migrate must have exited with 0
ok_streak=0
for _ in $(seq 1 30); do
  bad=$("${COMPOSE[@]}" ps -a --format '{{.Service}} {{.State}} {{.ExitCode}}' |
        awk '$1=="migrate" { if ($2!="exited" || $3!="0") print; next } $2!="running" { print }')
  if [ -z "$bad" ]; then
    ok_streak=$((ok_streak + 1))
    [ "$ok_streak" -ge 2 ] && break
  else
    ok_streak=0
  fi
  sleep 5
done
"${COMPOSE[@]}" ps -a --format 'table {{.Name}}\t{{.State}}\t{{.Status}}'
if [ "$ok_streak" -lt 2 ]; then
  echo "!! some services are not healthy:" >&2
  echo "$bad" >&2
  "${COMPOSE[@]}" logs --tail 30 >&2
  exit 1
fi

echo "== backup timer"
install -m 644 kvak-backup.service kvak-backup.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now kvak-backup.timer >/dev/null

echo "== landing page stats timer"
install -m 644 kvak-stats.service kvak-stats.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now kvak-stats.timer >/dev/null
systemctl start kvak-stats.service || echo "!! publishing stats failed (the deploy itself is fine): journalctl -u kvak-stats" >&2

echo "== cleanup old images"
docker image prune -af --filter "until=168h" >/dev/null

echo "deployed ${TAG}"
