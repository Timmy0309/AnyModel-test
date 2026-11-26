#!/usr/bin/env bash
set -euo pipefail
umask 077

TASK_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd -- "${TASK_ROOT}"

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    echo 'Run bash scripts/bootstrap-ubuntu.sh first.' >&2
    exit 1
fi

python3 scripts/configure.py "$@"
docker compose config --quiet
docker compose run --rm --no-deps xray run -test -config /etc/xray/config.json
docker compose up -d --force-recreate xray
docker compose ps
echo 'Configuration validated and service started. Test an actual connection from the client.'
echo 'Private client profile: .private/client-uri.txt (do not publish in Git).'
