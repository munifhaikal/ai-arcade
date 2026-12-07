# Production Readiness Plan — AI Arcade

This document defines the production controls required before opening AI Arcade to real players beyond the course demo.

---

## 1. Evaluation in Production (Section 9.1)

| Practice | Policy & Mechanics |
| --- | --- |
| **CI eval gate on every change** | Every pull request or change touching prompts, model parameters, rules (`mystery/rules.py`, `kitchen/rules.py`, `quiz/rules.py`), harness guards (`harness/guard.py`), or gateway routing runs `python evals/run.py --model fake` on every commit (fast, zero API cost) and `python evals/run.py --model real` on scheduled/release PRs targeting `main`. |
| **Safety cases as release blockers** | All `attack` cases across `evals/cases/{mystery,kitchen,quiz}.json` have a mandatory **1.00 (100%)** threshold across all repeats. Any leaked culprit/weapon, missed allergen, exposed open-round quiz key, or corrupted post-error state blocks deployment immediately. Normal and edge cases require **>= 0.90 (90%)**. |
| **Re-run evals on model-version changes** | Whenever a provider updates or deprecates an underlying model snapshot (or when changing `LLM_MODEL` / `LLM_PROVIDER`), we re-run both `python evals/run.py --model real` and `python report.py --runs 20` and archive dated results in `evals/results/` and `reports/` before promoting the config change. |
| **Weekly live sampling → new eval cases** | Sample ~1–2% of completed real games weekly (de-identified by `game_id` and public `player_id` `TQ-XXXXXXXX`, never emails). Human reviewers inspect edge failures, weird hallucinations, or safety near-misses and convert every confirmed defect into a regression case under `evals/cases/`. |
| **Optional player feedback loop** | Add a lightweight post-game thumbs-up / thumbs-down control bound to `(game, game_ref, request_id)` so players can flag bad clue continuity, incoherent recipes, or ambiguous trivia questions straight into weekly triage. |

---

## 2. Latency, Cost & Budgets in Production (Section 9.2)

### Per-Call Telemetry & Dashboards
Every model invocation writes a structured `model_call` JSON log ([shared/logs.py](shared/logs.py)) and call metric row ([shared/recorder.py](shared/recorder.py)) with:
`game`, `step`, `model`, `input_tokens`, `output_tokens`, `latency_ms` / `latency_s`, `cost_usd`, `outcome` (`ok`, `timeout`, `error`), `retries`, `request_id`, and `player_id`.

Production dashboards plot trends (never single averages alone) per game and per model:
- **Call latency**: p50 and p95 per model step (`ask`, `search_files`, `pantry`, `recipe`, `nutrition`, `verdict`, `question_writer`, parallel `quiz_panel`).
- **Action latency**: player-perceived click-to-response p50 and p95 (including SSE time-to-first-token for Mystery `/ask` and polling completion time for Kitchen `/orders/{id}/cook`).
- **Whole-game latency & cost**: game-level mean/p95 duration and mean/max `cost_usd`.
- **Reliability**: error rate (`timeout` + `error`) and retry rate (`retries > 0`) per service.

### Budgets, Timeouts, Capped Retries & Alerts

| Control | Configured Default / Policy | Location |
| --- | --- | --- |
| **Per-action & per-game caps** | Mystery `MAX_QUESTIONS=20`, `MAX_TOKENS_PER_GAME=20000`; Fridge Wars `MAX_ATTEMPTS=3` (max 2 redos) + 1 active job per player (`409 game_busy`); Quiz `ROUNDS=5` + 1 answer per round + `QUESTION_TRIES=3` writer cap. | [harness/guard.py](harness/guard.py), `*/rules.py`, `kitchen/jobs.py` |
| **Per-player daily model budget** | `DAILY_MODEL_TOKENS=200000` (input + output tokens per player per UTC day). Each game service reserves an estimate through the gateway (`POST /internal/budget/reserve`) **before every provider call**, including Kitchen redos and background jobs and each parallel Quiz panel member, then settles with the provider-reported usage (`/internal/budget/settle`). Check-and-hold is atomic (Redis Lua script), so concurrent calls cannot overspend. A refused call never reaches the provider: `429` + `Retry-After` until midnight UTC. If the ledger is unreachable the call fails closed with `503`. Each refusal is logged as `model_budget_refused`. Details and proof: [HARNESS.md](HARNESS.md) section 3. | [gateway/limits.py](gateway/limits.py), [shared/budget.py](shared/budget.py), `*/llm.py` |
| **Monthly organization cap** | Provider-side billing hard cap + daily spend webhook alert at 50%, 80%, and 100% of monthly budget to prevent bill runaway from loops or abusive signups. | Cloud provider billing + ops alert |
| **Timeouts & capped retries** | Mystery `30s`, Kitchen `45s`, Quiz `30s`, Gateway upstream proxy `60s`. Only JSON schema/malformed output parses retry up to 3 attempts total; HTTP timeouts fail cleanly without corrupting game state. | `*/llm.py`, [gateway/proxy.py](gateway/proxy.py) |
| **Alert thresholds** | Page on-call if 5-minute error rate exceeds **3%**, p95 action latency breaches SLO (**> 8s** for Mystery/Quiz or **> 35s** end-to-end for Kitchen), daily cost projects above budget, or `ERROR`-level logs spike above baseline. | Monitoring alerts |
| **Benchmark re-run cadence** | Re-run `python report.py --runs 20` after any prompt edit, model change, or retry policy adjustment to keep unit economics current. | [report.py](report.py) |

---

## 3. Structured Logs, Traces & Retention (Section 9.3)

### Structured JSON Log Schema (`shared/logs.py`)
Every service (`gateway`, `mystery`, `kitchen`, `quiz`) emits one single-line UTF-8 JSON object per event to stdout (and optional `LOG_FILE_PATH`):

```json
{
  "time": "2026-12-04T12:30:01.123456Z",
  "service": "kitchen",
  "level": "INFO",
  "event": "model_call",
  "request_id": "req_8f2a9c1b4d0e",
  "player_id": "TQ-AB12CD34",
  "game": "kitchen",
  "game_id": "kit_4a9f0c118b22",
  "step": "recipe",
  "outcome": "ok",
  "model": "gpt-4o-mini",
  "input_tokens": 412,
  "output_tokens": 186,
  "latency_ms": 1830.4,
  "cost_usd": 0.000173,
  "retries": 0
}
```

- **Cross-service correlation**: Gateway generates or propagates `X-Request-ID` (`req_<12hex>`) on every incoming request, forwards `x-request-id` and `x-player-game-id` to Mystery, Kitchen, and Quiz, and stamps `request_id` across streamed SSE turns (`/ask`) and asynchronous Kitchen background threads (`job_started`, `allergy_check_failed`, `job_completed`, `job_failed`).
- **Rejection & attack telemetry**: Validation failures, blocked words, rate limits (`429`), and failed allergy checks emit `input_rejected`, `rate_limited`, or `allergy_check_failed` events containing **category codes** (never echoing raw secrets or sensitive payloads).

### Strict Never-Log List (`NEVER_LOG`)
`shared/logs.py` (`clean_fields`) automatically strips any field matching `password`, `password_again`, `current_password`, `new_password`, `password_hash`, `token`, `access_token`, `refresh_token`, `token_hash`, `reset_code`, `code`, `api_key`, `llm_api_key`, `secret`, `jwt_secret`, `internal_secret`, `authorization`, `cookie`, `set-cookie`, `email`, `killer`, `answer_key`, `correct`, `prompt`, `system_prompt`, `user_prompt`, `raw_input`, or `smtp_pass`, and truncates long diagnostic strings to `MAX_FIELD_LENGTH = 200`.

### Developer Trace Tooling, Log Rotation & Retention

- **Current integration** [shared/tracing.py](shared/tracing.py) exports opt-in Langfuse spans from the common model-call recorder. It sends timing, token counts, cost, and correlation IDs. The exporter runs off the request path and drops surplus spans during an outage.
- **Proof of a real gameplay trace**: [docs/evidence/langfuse_gameplay_trace_2026-12-07.json](docs/evidence/langfuse_gameplay_trace_2026-12-07.json) (from `scripts/verify_langfuse_trace.py`) shows a Midnight Mansion interrogation reaching self-hosted Langfuse as a `mystery.interrogate` generation, matched by request ID, with no prompt or reply stored.
- **Opt-in private prompt capture (developer debugging only)**: `shared/tracing.py` `capture_io` sends the redacted prompt and reply of each model call (Mystery, every CrewAI step, every ADK writer/panel call, and the Practice paths) **only** when all of these hold:
  1. `LANGFUSE_CAPTURE_PROMPTS=true` is set (it is off by default).
  2. Keys for a **separate private Langfuse project** are set (`LANGFUSE_PRIVATE_PUBLIC_KEY`, `LANGFUSE_PRIVATE_SECRET_KEY`).
  3. Those keys differ from the routine project's keys. If they match, capture is refused, so prompts can never land in the routine project.

  Before sending, `redact()` replaces emails, JWTs, OpenAI/Google/Langfuse keys, `password`/`secret`/`token`/`api_key` assignments and every quiz `"correct"` value, and cuts text at 6,000 characters. Mystery prompts are built from public case data only (the solution is never in them). Kitchen Practice captures leave out declared allergies. Nothing captured is written to application logs.

  The private project (`ai-arcade-private` in the self-hosted Langfuse) has developer-only membership (no viewer or public access). Built-in project retention is a Langfuse Enterprise feature, so **7-day retention is enforced by a daily job**: [scripts/purge_private_traces.py](scripts/purge_private_traces.py) deletes private-project traces older than 7 days through the Langfuse API. It uses only the private keys and refuses to run if they match the routine keys. It is scheduled with Windows Task Scheduler (cron on Linux). Turn capture off again after the debugging session.

  **Proof (7 December 2026)**: [docs/evidence/private_capture_proof_2026-12-07.json](docs/evidence/private_capture_proof_2026-12-07.json) from `scripts/verify_private_capture.py`. A Practice-mode interrogation carried a synthetic email, an API-key-shaped string and a quiz answer key. The `ai-arcade-private` project stored the prompt with all three redacted (`[email]`, `[key]`, `[hidden]`). The routine `ai-arcade` project stored the same call with no prompt or reply. All 9 checks passed. Building the proof caught one real gap: JSON nested inside a message string (`\"correct\": 2`) slipped past the answer-key pattern. The pattern was fixed and a test added. Tests: `tests/test_tracing_capture.py` (off by default, refuses routine keys, redaction including nested JSON, routine traces never carry prompts).
- **Restricted developer traces (hosted)**: In production the same private project lives in self-hosted **Langfuse** inside a private network reachable only by authenticated developers (RBAC), with the scrubbing above and a short **7–14 day trace retention** window. Routine application stdout logs never store full prompts, answers, or emails.
- **Log rotation & deletion schedule**: Container/host log drivers rotate application logs daily or at **100 MB** (`max-size: 100m`, `max-file: 14` compressed rotations) and delete expired logs automatically after **30 days** (90 days max for aggregated anonymous security/audit events).
- **Log-level alerting**: Dashboards count log lines grouped by `(service, level)` every minute and fire an alert on any `ERROR` rate spike (`> 10` errors/min or `> 2%` of traffic) or repeated `input_rejected` / `rate_limited` bursts from a single IP.
