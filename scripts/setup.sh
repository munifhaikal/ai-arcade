#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "1/4 Checking tools (uv, Node/npm, Docker)..."
command -v uv >/dev/null 2>&1 || { echo "uv is required" >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "npm is required" >&2; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "docker is required" >&2; exit 1; }

if [ ! -f .env ]; then
  echo "2/4 Creating local .env with fake practice defaults..."
  cat > .env <<'EOF'
# Select openai, google, openai-compatible, or fake.
LLM_PROVIDER=fake
OPENAI_MODEL=
OPENAI_API_KEY=
GEMINI_MODEL=
GEMINI_API_KEY=
LLM_MODEL=
LLM_API_KEY=
LLM_BASE_URL=
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_BASE_URL=
PRICE_INPUT_PER_M=0.0
PRICE_OUTPUT_PER_M=0.0
SPENDING_LIMIT_USD=5.0
DATABASE_URL=postgresql+psycopg://arcade:arcade@postgres:5432/arcade
REDIS_URL=redis://redis:6379/0
JWT_SECRET=dev-only-jwt-secret-change-in-env-32bytes-min
INTERNAL_SECRET=dev-only-internal-secret-change-in-env
SMTP_HOST=mailpit
SMTP_PORT=1025
SMTP_USER=
SMTP_PASS=
SMTP_FROM=noreply@ai-arcade.local
RESET_EMAIL_ENABLED=true
SITE_URL=http://localhost:3100
ALLOWED_ORIGIN=http://localhost:3100
COOKIE_SECURE=false
TRUSTED_PROXIES=
EOF
else
  echo "2/4 Keeping existing .env."
fi

echo "3/4 Creating Python 3.12 virtual environments..."
uv python install 3.12 >/dev/null

setup_venv() {
  local venv_dir="$1"
  local req_file="$2"
  if [ ! -d "$venv_dir" ]; then
    uv venv "$venv_dir" --python 3.12
  fi
  uv pip install --python "$venv_dir/bin/python" -r "$req_file"
  if [ "$venv_dir" != ".venv" ]; then
    uv pip install --python "$venv_dir/bin/python" pytest
  fi
}

setup_venv ".venv" "requirements-dev.txt"
setup_venv "gateway/.venv" "gateway/requirements.txt"
setup_venv "mystery/.venv" "mystery/requirements.txt"
setup_venv "kitchen/.venv" "kitchen/requirements.txt"
setup_venv "quiz/.venv" "quiz/requirements.txt"

echo "4/4 Installing Nuxt frontend dependencies..."
(cd app && npm ci)

echo "Setup complete! Run ./scripts/start.sh to start AI Arcade."
