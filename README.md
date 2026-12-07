# AI Arcade

Three independent AI games unified behind one **Nuxt 4** web app, one **FastAPI** account/rate-limit/leaderboard gateway, and one shared sign-in:

1. **Midnight Mansion** (LangChain + LangGraph) — 12-question murder mystery with persistent checkpoints, SSE suspect streaming, and confirmation-gated accusations.
2. **Fridge Wars** (CrewAI) — Ingredient-to-recipe kitchen flow with Python-enforced allergen safety checks and a 2-redo cap.
3. **Quiz Showdown** (Google ADK) — 5-round timed trivia showdown against 3 parallel AI contestants and an AI host/fact-checker panel with strict server-owned answer keys.

---

## 1. For Players — Download, Install & Play

You do **not** need Python, Node.js, Docker, or a terminal to play the packaged **Player build**.

### Step 1: Download & Install
Download the installer for your operating system from this repository's **GitHub Releases** page:
- **Windows**: `AIArcade-Setup-<version>.exe` — run the wizard (installs to `%LOCALAPPDATA%\AIArcade`).
- **Linux**: `AIArcade-<version>.AppImage` — mark executable (`chmod +x AIArcade-*.AppImage`) and run.

### Step 2: Launch & First-Run Setup (`/setup`)
1. Open **AI Arcade** from the Start menu, desktop shortcut, or Applications menu. A browser tab opens automatically at `http://127.0.0.1:3100`.
2. On first launch, the **First-Run Setup** page asks you for:
   - **Model provider & name** (for example `openai` / `gpt-4o-mini`, `google` / `gemini-2.5-flash`, or **Practice mode (`fake`)** for offline deterministic play with zero API key).
   - **API key** — click **Test key** to verify it before saving.
   - **Optional Forgot-Password Email** — enter your SMTP host, port, email, and app password if you want password-reset emails; otherwise leave unchecked (the sign-in page clearly displays *"Password reset is off"*).
3. Your settings, SQLite account database (`arcade.sqlite3`), and game checkpoints stay strictly in your own data folder (`%APPDATA%\AIArcade` on Windows, `~/.local/share/ai-arcade` on Linux). They are **never** baked into installers and are preserved when upgrading versions.

### Step 3: Sign Up, Play & Stop
1. Create an account (email, 3–20 char username, strong 10+ char password) to receive your public Game ID (`AA-XXXXXXXX`).
2. Pick **Midnight Mansion**, **Fridge Wars**, or **Quiz Showdown**, track your score on each isolated leaderboard, or manage your profile under **Account**.
3. Closing the **AI Arcade** launcher window automatically stops all four local services on `127.0.0.1` cleanly.

> [!NOTE]
> **Single-process Player rate limiters**: The standalone Player build uses SQLite and in-memory rate-limit/daily-budget counters inside the local gateway process (whereas the Developer stack uses PostgreSQL and Redis across workers).

### Player Troubleshooting
- **"Address already in use"**: If port `3100` (or `8301–8303`) is busy, the launcher automatically picks the next free loopback port on `127.0.0.1` and opens that URL.
- **Password reset disabled**: In the installed Player version, open **Settings → Game settings → Manage recovery email** to add email recovery. You can also change your password under **User information** while signed in.
- **Replace your API key**: In the installed Player version, open **Settings → Game settings → Manage AI provider and key**. Enter the replacement, select **Test key**, then save. Docker Developer installs use provider credentials from the server's `.env`.
- **Audio**: Adjust master, music, and sound effects volume under **Settings → Game settings**. Your sliders are saved on the current device.
- **Sign-in**: Refreshing a signed-in tab keeps your session. New Arcade tabs in the same browser can join while a signed-in Arcade tab is open. After closing all Arcade tabs, a fresh tab asks you to sign in. Use **Sign out** to end the session explicitly.

---

## 2. For Developers — Quick Start

Full setup, testing, benchmark, and contribution workflow live in [DEVELOPING.md](DEVELOPING.md).

**Windows one-click start.** With Docker Desktop installed, double-click [Start-AI-Arcade.bat](Start-AI-Arcade.bat). It starts Docker if needed, builds and starts the arcade, checks readiness, and opens the browser. A fresh checkout starts in Practice mode with Compose defaults. For the assessment HTTPS demo, run `Start-AI-Arcade.bat -Https`.

```powershell
# Windows (PowerShell 5.1): setup, start Developer stack, run all 5 test suites
.\scripts\setup.ps1
.\scripts\start.ps1
.\.venv\Scripts\python.exe scripts\test_all.py
.\.venv\Scripts\python.exe evals\run.py --model fake
.\scripts\stop.ps1
```

---

## 3. Repository File Map

| Path | Responsibility |
| --- | --- |
| [app/](app/) | Nuxt 4 UI (`/login`, `/forgot-password`, `/reset-password`, `/setup`, `/`, `/account`, game pages, leaderboards) + private `/api/[...path]` server proxy |
| [gateway/](gateway/) | FastAPI auth gateway: Argon2 hashing, rotating HS256 JWT/refresh cookies, SMTP reset, Redis/Memory sliding limits, daily budgets, server-only leaderboards, Player setup/SPA serving |
| [mystery/](mystery/) | Midnight Mansion (LangChain + LangGraph + `SqliteSaver`, `case.json` + private `solution.json` judge, grounded `case_files/`) |
| [kitchen/](kitchen/) | Fridge Wars (CrewAI `CookingFlow`, blind critic isolation, Python allergen scanner with custom `sesame` & false-positive exclusions, 1 active job/player) |
| [quiz/](quiz/) | Quiz Showdown (Google ADK `ParallelAgent` + isolated writer session, server-owned deadline & exact-match scoring) |
| [shared/](shared/) | Cross-process settings ([shared/arcade.py](shared/arcade.py)), deterministic practice replies ([shared/fake_model.py](shared/fake_model.py)), SQLite WAL call recorder ([shared/recorder.py](shared/recorder.py)), structured redacted JSON logging ([shared/logs.py](shared/logs.py)) |
| [harness/](harness/) | Shared AI guard helpers ([harness/guard.py](harness/guard.py)) |
| [evals/](evals/) | 63 deterministic & attack eval cases (`21` per game), code/rubric graders ([evals/graders.py](evals/graders.py)), CLI runner ([evals/run.py](evals/run.py)), saved results |
| [report.py](report.py), [reports/](reports/) | Fixed-scenario 20-run benchmark runner, CSV (`cost_report_<date>.csv`), machine summary (`summary.json`), Markdown report |
| [launcher.py](launcher.py), [installer/](installer/) | One-click Player launcher and Windows (Inno Setup) / Linux (AppImage) packaging + CI workflow ([.github/workflows/release.yml](.github/workflows/release.yml)) |
| [Caddyfile](Caddyfile), [docker-compose.https.yml](docker-compose.https.yml) | Pinned Caddy `2.11.9-alpine` HTTPS reverse proxy with HTTP→HTTPS redirect, HSTS, and `Secure` cookies |
| [arcade.json](arcade.json) | Machine-readable grader contract |

---

## 4. Framework Choices & Rationales

| Game | Framework | Why It Fits |
| --- | --- | --- |
| **Midnight Mansion** | **LangChain + LangGraph** | Explicit cyclic state graph (`interrogate` / `search_room` / `consult_files` / `accuse`), persistent `SqliteSaver` checkpoints surviving restarts, `interrupt()` pausing for irreversible accusations, and per-token SSE streaming. |
| **Fridge Wars** | **CrewAI** | Role-oriented multi-agent kitchen brigade (`Pantry Inspector` -> `Chef` + `Nutritionist` -> isolated `Critic`) inside `CookingFlow` with structured Pydantic hand-offs, Python allergen gates, and deterministic 2-redo routing. |
| **Quiz Showdown** | **Google ADK** | `ParallelAgent` fans out 5 independent public-only panel agents (`fact_checker`, `host`, `rookie`, `professor`, `joker`) concurrently per round while keeping `question_writer` (`include_contents="none"`) and the answer key cleanly isolated. |

---

## 5. Leaderboard Ranking Rules & Privacy

Each game ranks **Top 10** players on an isolated board (showing only **username** and public **Game ID**, never emails) plus the signed-in player's personal rank even outside the Top 10:
- **Midnight Mansion**: Most cases **won** first, then fewest total **questions used** — rewards accurate deduction without brute-forcing all 12 questions.
- **Fridge Wars**: Highest total **critic score** across served dishes, then fewest **redos** — rewards culinary quality and safe first-pass allergy compliance.
- **Quiz Showdown**: Most **total points** across finished games (`10` pts/round), then most **games finished** — rewards trivia accuracy and steady participation.
- Results are written **exclusively server-side** by the gateway with idempotent unique `(user_id, game, game_ref)` constraints and automatically cascade-deleted when an account is deleted.

---

## 6. Optional Account Features Included

All optional account features are implemented end-to-end across gateway + Nuxt `/account`:
- Change **username** (case-insensitive uniqueness check + current password verification).
- Change **password** (current password required, revokes active sessions and clears cookies).
- **Sign out all devices** (`/api/auth/logout-all` increments `token_version` and revokes refresh families).
- **Delete account** (current password required; cascades across `users`, `refresh_tokens`, `reset_tokens`, `revoked_tokens`, and all 3 `results` leaderboards).
- **Forgot / reset password** via local Mailpit (Developer build) or optional player-configured SMTP (Player build).

---

## 7. Benchmark Summary & Cost Estimates

The [December 6 real-model benchmark](reports/cost_report_2026-12-06.md) used OpenAI GPT-6 Luna for 20 measured runs and one excluded warm-up per game. The [machine-readable summary](reports/summary.json) comes from the [raw measurements](reports/cost_report_2026-12-06.csv).

| Game | Mean Token Cost (USD) | Player Action p50 / p95 (s) | Mean Game Wall Time (s) |
| --- | ---: | ---: | ---: |
| **Midnight Mansion** | $0.000360 | 1.33 / 2.61 | 8.42 |
| **Fridge Wars** | $0.001547 | 26.99 / 40.30 | 25.80 |
| **Quiz Showdown** | $0.002087 | 2.04 / 3.21 | 24.10 |

The [Practice-mode report](reports/cost_report_2026-12-04.md) remains available for comparison.

Since that run, Fridge Wars records one CSV row per CrewAI provider call instead of a combined `recipe+nutrition` stage. The [Gemini per-call benchmark](docs/evidence/gemini_per_call_benchmark_2026-12-07.md) (Gemini 3.5 Flash-Lite, priced at Google's US$0.30 / US$2.50 per million tokens) completed 20 measured Fridge Wars and Midnight Mansion games with 0 errors, and shows the separate `pantry`, `recipe`, `nutrition` and `verdict` rows. Quiz stopped after 5 games because the Gemini key is on the free tier (15 requests a minute, 500 a day).

---

## 8. Additional Evidence & Notes

- **Hand-in readiness** [SUBMISSION_CHECKLIST.md](SUBMISSION_CHECKLIST.md)
- **AI Harness & Attack Proofs**: [HARNESS.md](HARNESS.md)
- **HTTPS, Response Scans, Dependency Audits & Capture Steps**: [SECURITY.md](SECURITY.md)
- **Production CI Evals, Budgets, Alerting & Structured Logs**: [PRODUCTION.md](PRODUCTION.md)
- **Developer Guide & Architecture**: [DEVELOPING.md](DEVELOPING.md), [ARCHITECTURE.md](ARCHITECTURE.md)
- **Open Implementation Clarifications**:
  1. **Player Nuxt runtime**: Packaged Player builds serve pre-rendered `nuxt generate` static pages + `_nuxt/` assets directly from the FastAPI gateway (`PLAYER_STATIC_DIR`) on identical `/api/*` routes so Node.js does not need to be bundled; Developer Compose runs the full Nitro SSR server on port `3100`.
  2. **Internal ports (`internal_urls`)**: Compose publishes `127.0.0.1:8301–8303` with `403 Forbidden` enforcement whenever `x-internal-secret` / `x-player-id` headers are absent so both Docker-internal DNS (`http://mystery:8301`) and host-side `403` security probes work cleanly.
