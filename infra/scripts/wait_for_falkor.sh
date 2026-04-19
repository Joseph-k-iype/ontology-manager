#!/usr/bin/env bash
# Block until FalkorDB is responsive. Used by reset-dev and CI bootstrap.
set -euo pipefail

HOST="${FALKOR_HOST:-localhost}"
PORT="${FALKOR_PORT:-6379}"
TIMEOUT="${TIMEOUT:-60}"

echo "Waiting for FalkorDB at ${HOST}:${PORT} (timeout ${TIMEOUT}s)…"
start=$(date +%s)
until redis-cli -h "$HOST" -p "$PORT" ping 2>/dev/null | grep -q PONG; do
  now=$(date +%s)
  if (( now - start > TIMEOUT )); then
    echo "Timed out waiting for FalkorDB." >&2
    exit 1
  fi
  sleep 1
done
echo "FalkorDB is ready."
