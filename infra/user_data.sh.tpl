#!/bin/bash
# First boot of the Kvak server (Amazon Linux 2023). The application itself arrives later with the first deploy.
set -euxo pipefail

dnf -y install docker

# rotate container logs, so they never fill the disk
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{"log-driver": "json-file", "log-opts": {"max-size": "10m", "max-file": "3"}}
EOF
systemctl enable --now docker

# docker compose v2 plugin (not packaged for AL2023)
mkdir -p /usr/local/lib/docker/cli-plugins
curl -fsSL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
  -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

# 2 GB swap: headroom for a 2 GB instance
if [ ! -f /swapfile ]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

mkdir -p /opt/kvak
cat > /opt/kvak/env.sh <<'EOF'
REGION=${region}
REGISTRY=${registry}
REPOSITORY=${repository}
BUCKET=${bucket}
PARAM_PREFIX=${param_prefix}
EOF
chmod 600 /opt/kvak/env.sh
