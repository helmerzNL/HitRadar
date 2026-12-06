#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Copy .env.example to .env and configure this installation first." >&2; exit 1; }
docker compose config --quiet
docker compose exec -T app python /app/scripts/backup.py
docker compose pull app
if ! docker compose up -d --wait --wait-timeout 600 app; then
    echo "HitRadar did not become healthy. See docker compose logs app and the README rollback instructions." >&2
    exit 1
fi
docker compose exec -T app python -c "from urllib.request import urlopen; print(urlopen('http://localhost:7272/api/version', timeout=3).read().decode())"
