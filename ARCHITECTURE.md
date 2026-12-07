# Architecture — AI Arcade

## 1. System Topology

```mermaid
flowchart LR
    Browser["Browser (http://localhost:3100 or https://localhost:8443)"]
    Caddy["Caddy >= 2.11.9 (HTTPS profile reverse_proxy + HSTS)"]
    Nuxt["Nuxt 4 Frontend + Nitro /api/[...path] Proxy"]
    GW["FastAPI Gateway (:8300)\nAuth · JWT · Rate Limits · Results"]
    PG["PostgreSQL (:5432)\n(or SQLite in Player mode)"]
    RD["Redis (:6379)\n(or Memory in Player mode)"]
    MP["Mailpit SMTP (:1025)\n(or Player SMTP)"]
    MYS["Midnight Mansion (:8301)\nLangChain + LangGraph + SqliteSaver"]
    KIT["Fridge Wars (:8302)\nCrewAI Flow + Allergy Scanner"]
    QUZ["Quiz Showdown (:8303)\nGoogle ADK ParallelAgent"]

    Browser --> Caddy --> Nuxt
    Browser --> Nuxt
    Nuxt -- "Cookies + X-Request-ID" --> GW
    GW --> PG
    GW --> RD
    GW --> MP
    GW -- "x-internal-secret + x-player-id + x-player-game-id" --> MYS
    GW -- "x-internal-secret + x-player-id + x-player-game-id" --> KIT
    GW -- "x-internal-secret + x-player-id + x-player-game-id" --> QUZ
```

---

## 2. Front-End to Back-End Click Path

Tracing a single authenticated click (for example asking a suspect in **Midnight Mansion**):

1. **Browser → Nuxt (`/api/games/mystery/games/{id}/ask`)**:
   - A Vue composable ([useMystery.ts](app/app/composables/useMystery.ts)) calls `fetch('/api/games/mystery/games/${id}/ask', { method: 'POST', credentials: 'include', headers: { Accept: 'text/event-stream' }, body: ... })`.
   - The browser automatically sends the `HttpOnly`, `SameSite=lax` (and `Secure` under HTTPS) `arcade_access` and `arcade_refresh` cookies to the **same origin** (`localhost:3100` or `https://localhost:8443`).
2. **Nuxt Server Proxy ([server/api/[...path].ts](app/server/api/%5B...path%5D.ts))**:
   - Checks `(method, path)` against the strict `ALLOWED_ROUTES` allowlist and rejects `..`, `//`, `?`, or `#` with `404`.
   - Reads the server-only `runtimeConfig.gatewayUrl` (`http://gateway:8300` in Compose), forwards cookies, `Accept`, `Content-Type`, and `X-Request-ID`, and streams SSE chunks back transparently via `sendStream()`.
   - *(In the standalone **Player build**, FastAPI serves pre-rendered static Nuxt pages directly on `127.0.0.1` so browser requests go straight to the same FastAPI `/api/*` origin with identical routes and cookies.)*
3. **FastAPI Gateway ([gateway/main.py](gateway/main.py))**:
   - Attaches or generates `req_<hex>` (`X-Request-ID`) and marks responses `Cache-Control: no-store`.
   - Verifies the `arcade_access` HS256 JWT (algorithm pinned, signature/expiry checked, `jti` checked against `revoked_tokens`, `ver` checked against `user.token_version`).
   - Runs sliding-window rate limits ([gateway/limits.py](gateway/limits.py): `action` `30/min`, `new_game` `10/h`, `leaderboard` `60/min`) backed by Redis in Developer mode or in-memory counters in Player mode.
   - Injects trusted internal headers (`x-internal-secret`, `x-player-id`, `x-player-game-id`, `x-request-id`) via [gateway/proxy.py](gateway/proxy.py). Notice the gateway **never** passes raw emails or secrets downstream.
4. **Game Service ([mystery/main.py](mystery/main.py))**:
   - Validates `x-internal-secret` (constant-time `hmac.compare_digest`) and `x-player-id` via `from_gateway` dependency — direct calls without them receive `403`.
   - Cleans player input (`clean_question`), checks per-game question/token caps and ownership, invokes the framework (`LangGraph` / `CrewAI` / `Google ADK`), emits redacted JSON logs with the shared `request_id` ([shared/logs.py](shared/logs.py)), and writes model call telemetry to SQLite WAL ([shared/recorder.py](shared/recorder.py)).
5. **Response & Server-Owned Scoring**:
   - Mystery streams `event: chunk` + `event: done` SSE events back through Gateway → Nuxt → Browser.
   - When a game finishes cleanly, the service includes `terminal_result`; only the Gateway reads `terminal_result` and writes one idempotent row to `results` ([gateway/results.py](gateway/results.py)). The browser cannot submit scores directly.

---

## 3. HTTP Endpoints

### Public / Gateway Endpoints (`/api/*`)
| Endpoint | Auth | Rate Limit / Rules |
| --- | --- | --- |
| `GET /api/health` | Public | Readiness check (`{"status": "ok"}`) |
| `GET /api/setup/status`, `POST /api/setup/{test-key,save}` | Public in Player mode (`403` in Developer mode) | First-run API key test/save + optional SMTP config |
| `POST /api/auth/register` | Public | `10/hour` per IP; Argon2id hashing; sets `HttpOnly` access + refresh cookies |
| `POST /api/auth/login` | Public | `5/15m` per `IP:email` on failures (`429` + `Retry-After`) |
| `POST /api/auth/refresh` | Refresh cookie | Rotates refresh token; reuse of old token revokes entire token family |
| `POST /api/auth/logout`, `POST /api/auth/logout-all` | Cookie / JWT | Revokes current JTI + refresh token, or increments `token_version` globally |
| `POST /api/auth/forgot`, `POST /api/auth/reset` | Public | Generic response (`3/h IP:email`, `10/h IP`); single-use 30m code; revokes sessions |
| `GET /api/me`, `PATCH /api/account/{username,password}`, `POST /api/account/delete` | JWT | Current password required for profile updates and cascading account delete |
| `GET /api/leaderboard/{mystery,kitchen,quiz}` | JWT | `60/min`; 30s cache; Top 10 (username + Game ID only) + caller's own rank |
| `POST /api/games/mystery/games`, `GET .../games/{id}`, `POST .../games/{id}/{ask,search,files,accuse,confirm}` | JWT | Proxied allowlist; SSE streaming on `/ask` when `Accept: text/event-stream` |
| `POST /api/games/kitchen/orders`, `GET .../orders/{id}`, `POST .../orders/{id}/cook` | JWT | Proxied allowlist; 1 active cooking job/player (`409 game_busy`) |
| `POST /api/games/quiz/games`, `GET .../games/{id}`, `POST .../games/{id}/{answer,next}` | JWT | Proxied allowlist; server-owned answer key & 30s+2s grace timer |

### Internal Service Endpoints (`8301`, `8302`, `8303`, `/internal/budget/{reserve,settle}`)
- Every internal endpoint (except `/health`) requires `x-internal-secret` + `x-player-id` (`403` otherwise).
- `POST /internal/budget/reserve` and `/internal/budget/settle` on the gateway (internal secret only; not reachable through the Nuxt proxy) hold and settle each model call against the player's daily token budget. Game services reach them at `GATEWAY_INTERNAL_URL`. `GET /api/account/budget` shows a signed-in player their own usage.

---

## 4. Failure Paths & Runtime Profiles

| Failure Scenario | Behavior |
| --- | --- |
| **Rate limit hit** | Gateway returns `429 Too Many Requests` with integer `Retry-After` header; UI displays countdown seconds and disables rapid re-submit. |
| **Expired access token** | `apiFetch()` in Nuxt intercepts `401`, sends one `POST /api/auth/refresh`, retries the original request once if rotation succeeds, or redirects to `/login`. |
| **Daily model budget used up** | The game service's reservation is refused before the provider is called; it returns `429 daily_budget_reached` with `Retry-After` (seconds to midnight UTC). The Mystery stream sends an `error` event and a Kitchen order ends `failed` with the reason. Saved game state is unchanged. If the budget ledger is unreachable: `503 budget_unavailable` (fail closed). |
| **Model timeout / provider error** | Game service catches provider exceptions (`504` / `502`) before mutating saved state (`questions_used`, Quiz scores intact; Kitchen job marked `failed` with `served: null` and lock cleared). |
| **One game service down** | Gateway returns `503 This game is not running right now.` only for that game; authentication, leaderboards, and the other two game services remain 100% operational. |
| **Developer vs. Player profiles** | Developer uses Docker Compose (`postgres:16-alpine`, `redis:7-alpine`, Mailpit, Nitro SSR, optional Caddy `2.11.9-alpine` HTTPS). Player uses `launcher.py` on `127.0.0.1` (`arcade.sqlite3`, memory rate limiter, static Nuxt SPA served by FastAPI). |
