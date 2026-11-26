#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ "${EUID}" -ne 0 ]]; then
    echo 'Run this script as root or with sudo.' >&2
    exit 1
fi

source /etc/os-release
if [[ "${ID}" != ubuntu ]] || [[ "${VERSION_ID}" != 22.04 && "${VERSION_ID}" != 24.04 ]]; then
    echo 'Supported OS: clean Ubuntu 22.04 or 24.04 LTS.' >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y ca-certificates curl git python3 openssl

if command -v docker >/dev/null 2>&1; then
    if ! docker compose version >/dev/null 2>&1; then
        echo 'Docker exists without Compose. Install its matching Compose plugin first.' >&2
        exit 1
    fi
else
    install -m 0755 -d /etc/apt/keyrings
    curl --fail --silent --show-error --location \
        https://download.docker.com/linux/ubuntu/gpg \
        --output /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

systemctl enable --now docker
docker version --format '{{.Server.Version}}'
docker compose version
echo 'OS dependencies ready. Keep SSH open and allow inbound TCP/443 in the host/provider firewall.'
