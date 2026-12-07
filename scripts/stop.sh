#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [ "${1:-}" = "--volumes" ]; then
  docker compose -f docker-compose.yml -f docker-compose.https.yml down -v
else
  docker compose -f docker-compose.yml -f docker-compose.https.yml down
fi
echo "AI Arcade Compose stack stopped."
