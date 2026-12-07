# Developing Guide — AI Arcade

## 1. Prerequisites

- **Python 3.12** + [`uv`](https://docs.astral.sh/uv/)
- **Node.js 22 LTS** & `npm`
- **Docker Engine + Docker Compose v2+**

---

## 2. Quick Start (Developer Build)

### 1. First-Time Setup
Creates local `.env` (with fake-mode defaults, PostgreSQL/Redis/Mailpit Compose config), sets up 5 separate Python 3.12 virtual environments (`.venv`, `gateway/.venv`, `mystery/.venv`, `kitchen/.venv`, `quiz/.venv`), and installs Nuxt packages in `app/`:

```powershell
# Windows (PowerShell 5.1)
.\scripts\setup.ps1
```
```bash
# macOS / Linux
chmod +x scripts/*.sh
./scripts/setup.sh
```

### 2. Start & Verify
```powershell
.\scripts\start.ps1          # Starts 8 containers; web UI on http://localhost:3100, Mailpit on http://localhost:8025
# Optional local HTTPS demo (Caddy 2.11.9-alpine on https://localhost:8443):
.\scripts\start.ps1 -Https
```
```bash
./scripts/start.sh           # or ./scripts/start.sh --https
```

### 3. Run Tests, Evals & Benchmarks
```powershell
# Run all 5 Python suites across all venvs (root + gateway + mystery + kitchen + quiz)
.\.venv\Scripts\python.exe scripts\test_all.py

# Run live E2E + response-scan tests against running Compose stack
$env:ARCADE_E2E_URL = "http://127.0.0.1:3100"
.\.venv\Scripts\python.exe -m pytest -v tests\test_arcade_flow.py tests\test_security.py

# Run 63-case repeatable eval harness (fake mode = free, real mode checks LLM quality)
.\.venv\Scripts\python.exe evals\run.py --model fake

# Run fixed-scenario benchmark (prompts before paid runs unless --yes is given)
.\.venv\Scripts\python.exe report.py --runs 20 --yes
```

### 4. Stop
```powershell
.\scripts\stop.ps1           # Stops containers (add -Volumes to wipe DB volumes)
```

---

## 3. Repository Structure

```
ai-arcade/
├── app/                     # Nuxt 4 web application + server/api/[...path].ts proxy
├── gateway/                 # FastAPI auth, JWT, limits, leaderboards, Player setup/SPA
├── mystery/                 # Midnight Mansion (LangChain + LangGraph + SqliteSaver)
├── kitchen/                 # Fridge Wars (CrewAI Flow + allergen validator)
├── quiz/                    # Quiz Showdown (Google ADK ParallelAgent)
├── shared/                  # Settings, fake model, SQLite WAL recorder, JSON logging
├── harness/                 # Shared AI guardrails (clean_input, validate, within_budget, never_in)
├── evals/                   # 63 JSON eval cases, code/rubric graders, evals/run.py, results/
├── installer/               # Windows Inno Setup + Linux AppImage scripts
├── scripts/                 # Developer setup/start/stop/test_all orchestration
├── tests/                   # Foundation, harness, security, eval/report, E2E, Player tests
├── Caddyfile                # Local HTTPS reverse proxy (Caddy >= 2.11.9)
├── docker-compose.yml       # 8-service Developer stack
├── docker-compose.https.yml # Optional Caddy HTTPS profile
├── launcher.py              # Cross-platform Player launcher
├── report.py                # 20-run cost & latency benchmark runner
└── arcade.json              # Grader contract manifest
```

---

## 4. How to Add a New Game

1. **Create a new service folder** (e.g., `<game>/`) with its own `requirements.txt`, `Dockerfile`, and `tests/`.
2. **Protect every endpoint** (except `/health`) with `player_id: str = Depends(from_gateway)` from [shared/arcade.py](shared/arcade.py). Return `terminal_result = {"game": "<game>", "game_ref": id, "outcome": ..., "points": ..., "effort": ...}` only when a match ends.
3. **Wire model calls cleanly** using `shared.arcade.validate_llm_settings()`, `shared.fake_model` practice replies, `shared.recorder.record()`, and `shared.logs.log_event()`.
4. **Expose it safely through Gateway & Nuxt**:
   - Register the service URL and explicit HTTP `ALLOWED_ROUTES` in [gateway/proxy.py](gateway/proxy.py) and [app/server/api/[...path].ts](app/server/api/%5B...path%5D.ts).
   - Add ranking aggregation + rule description in [gateway/results.py](gateway/results.py).
   - Add a Nuxt composable (`app/app/composables/`) and page (`app/app/pages/games/<game>.vue`), card entry in [app/app/pages/index.vue](app/app/pages/index.vue), and leaderboard prerender route in [app/nuxt.config.ts](app/nuxt.config.ts).
5. **Add harness, evals, Compose & docs**:
   - Add `<game>` constants to [harness/guard.py](harness/guard.py), `>= 20` eval cases under `evals/cases/<game>.json`, service entry to [docker-compose.yml](docker-compose.yml) + [scripts/test_all.py](scripts/test_all.py) + [arcade.json](arcade.json).

---

## 5. Collaboration & Git Workflow

- **Never commit `.env` or API keys** (keep `.env` strictly local; scan diffs with `git log -p | findstr sk-` before pushing).
- **Never push directly to `main`**: always create a feature branch (`git checkout -b feat/<topic>`) and open a Pull Request.
- **Required checks before every PR**:
  1. `python scripts/test_all.py` passes across all virtual environments.
  2. `python evals/run.py --model fake` exits `0`.
  3. Any schema, route, or benchmark updates are reflected in `arcade.json` and docs.

## 6. Model providers and tracing

All three game frameworks read the same model settings. Switch the provider in `.env` for Docker or under **Setup** in the installed Player build.

| Provider | Settings |
| --- | --- |
| Practice | `LLM_PROVIDER=fake`. The games play with built-in sample questions, replies, and results. They make zero AI provider calls. |
| OpenAI | `LLM_PROVIDER=openai`, `OPENAI_MODEL`, and `OPENAI_API_KEY` |
| Google Gemini | `LLM_PROVIDER=google`, `GEMINI_MODEL`, and `GEMINI_API_KEY`. The games use Google's OpenAI-compatible endpoint. |
| Another compatible provider | `LLM_PROVIDER=openai-compatible`, `LLM_MODEL`, `LLM_API_KEY`, and `LLM_BASE_URL` pointing to its API root, for example `https://example.com/v1` |

Use a model and endpoint that handle chat completions and return usage figures. Midnight Mansion also uses streaming. The Player setup's key check uses the provider's models endpoint. In Docker, recreate gateway and the three games after a configuration change so they read the updated values.

You can fill out both provider sections at once. `LLM_PROVIDER` sets the arcade default. In the Docker app, go to **Settings → AI model provider** to choose a configured provider for your account. The choice applies to new AI requests without restarting the app. If neither provider section is filled, the games use the older generic `LLM_MODEL` and `LLM_API_KEY` settings. If Langfuse is configured, even Practice mode can export trace metadata.

Set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` in the Developer `.env` to enable [Langfuse's OpenTelemetry ingestion](https://langfuse.com/integrations/native/opentelemetry). Use your private Langfuse project URL. The start scripts prefer the project file over inherited Langfuse variables. On Docker Desktop, the exporter routes a loopback URL such as `http://localhost:3000` through `host.docker.internal` so the games can reach Langfuse on the host. Call metadata includes the model, timing, token usage, cost, outcome, retry count, and gateway request ID. Prompts, replies, player identifiers, and answer keys stay out of the export. Look for `mystery.*`, `kitchen.*`, or `quiz.*` observations after playing a round.

