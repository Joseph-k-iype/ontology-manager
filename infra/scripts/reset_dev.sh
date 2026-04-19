#!/usr/bin/env bash
# Tear everything down, wipe the FalkorDB volume, rebuild, reseed.
# Destructive — only for dev machines.
set -euo pipefail
cd "$(dirname "$0")/../.."

docker compose down -v
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
./infra/scripts/wait_for_falkor.sh
docker compose exec -T backend python -m infra.scripts.seed_hub
echo "Dev environment reset."
