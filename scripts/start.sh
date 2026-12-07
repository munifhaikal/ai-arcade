#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [ -f .env ]; then
  unset LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY LANGFUSE_BASE_URL LANGFUSE_HOST
fi

HTTPS=0
if [ "${1:-}" = "--https" ]; then
  HTTPS=1
fi

if [ "$HTTPS" -eq 1 ]; then
  docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
  HEALTH_URL="https://localhost:8443/api/health"
else
  docker compose up -d --build
  HEALTH_URL="http://127.0.0.1:3100/api/health"
fi

echo "Waiting for readiness at $HEALTH_URL..."
for _ in $(seq 1 60); do
  if curl -skf "$HEALTH_URL" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if [ "$HTTPS" -eq 1 ]; then
  echo "AI Arcade HTTPS demo is up at https://localhost:8443 (HTTP redirect on http://localhost:8080)"
else
  echo "AI Arcade is up at http://localhost:3100 (Mailpit UI at http://localhost:8025)"
fi
