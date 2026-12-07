# Security Evidence — AI Arcade

## 1. Transport Security & Caddy Pinning (Section 4.4)

Day-to-day local development uses `http://localhost:3100` (loopback only), while deliverable transport security uses **HTTPS** via [Caddyfile](Caddyfile) and [docker-compose.https.yml](docker-compose.https.yml).

### Pinned Reverse Proxy Choice (`caddy:2.11.9-alpine`)
[Caddyfile](Caddyfile) uses **only** `reverse_proxy web:3100`, an automatic HTTP→HTTPS redirect, internal local TLS (`tls internal`), and the `Strict-Transport-Security` header (`max-age=31536000; includeSubDomains`). Dangerous or unused directives (`file_server`, `rewrite`, `php_fastcgi`) are excluded.

| Dependency | Pinned Version | Known Advisories Reviewed | Impact & Action |
| --- | --- | --- | --- |
| **Caddy** | `caddy:2.11.9-alpine` | CVE-2026-52844 (Windows `file_server` backslash traversal, fixed 2.11.4); CVE-2026-55458 (hop-by-hop header leak, fixed 2.11.5); Nov 2026 advisories (`file_server`/`rewrite`/`file`/`php_fastcgi`, fixed 2.11.8) | Pinned ≥ `2.11.9`; `Caddyfile` enables only `reverse_proxy`. Verified image pull and live TLS proxy. |
| **Nuxt / Nitro** | `nuxt@^4.0.0` (`4.7.1`) | GHSA-r99w-jh2x-3mg9, GHSA-hf59-9xwc-2g4p, GHSA-f3x9-2chm-73c8, GHSA-mjrq-cffv-q4qc (all fixed in `>= 4.6.4`) | Running `4.7.1`, past all listed Nuxt/Nitro advisories; `app/server/api/[...path].ts` also strictly rejects `..`, `//`, `?`, and `#` in paths. |
| **FastAPI / Gateway** | `fastapi==0.115.12`, `PyJWT==2.10.1` | FastAPI transitive `starlette 0.46.2` CVEs; `PyJWT` advisories fixed in `2.12.0+` | Gateway enforces HS256-only JWT verification (never `alg=none`), strict Pydantic models, private network isolation (`arcade_net`), no user file uploads/Range static serving, and strict `no-store` headers. Upgrade `PyJWT` before public production deployment. |
| **Game Frameworks** | `langgraph==1.2.25`, `crewai==0.193.2`, `google-adk==1.20.0` | `crewai` transitive `litellm==1.74.9` / `chromadb==1.5.9`; `google-adk==1.20.0` PYSEC-2026-344 | All three game services reject non-gateway traffic (`403` without `x-internal-secret` + `x-player-id`), do not run standalone LiteLLM proxy servers or expose `/metrics`/`/admin`, and validate inputs cleanly before invocation. |

### Observed Live HTTPS Verification
Started the full 9-container HTTPS Compose profile (`docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build`) and verified live transport controls:
- **HTTP → HTTPS redirect**: `GET http://127.0.0.1:8080/login` returned `301` with `Location: https://localhost:8443/login`.
- **HSTS header**: `GET https://localhost:8443/api/health` returned `200` with `Strict-Transport-Security: max-age=31536000; includeSubDomains`.
- **Secure cookies**: `POST https://localhost:8443/api/auth/register` (`COOKIE_SECURE=true`) returned `201` with both `arcade_access` and `arcade_refresh` carrying `HttpOnly; Path=/; SameSite=lax; Secure`.
- **Cross-service JSON logging**: Authenticated Mystery interrogation over HTTPS returned `X-Request-ID: req_63de38faf7ad`, appearing across both `gateway` and `mystery` container logs as single-line JSON without plaintext passwords, emails, or tokens.

---

## 2. HTTP vs. HTTPS Loopback Capture Evidence

Start the HTTPS profile with `Start-AI-Arcade.bat -Https`. It publishes the HTTP app on port 3100 and the HTTPS app on port 8443 at the same time.

1. Install Wireshark with Npcap on Windows and select **Adapter for loopback traffic capture**. Use a disposable local Arcade account and a password created only for this demonstration.
2. Start a capture and submit that login at `http://localhost:3100/login`. Filter with `tcp.port == 3100`, then select the sign-in request and choose **Follow → TCP Stream**. Select the client-to-server direction so the screenshot shows the readable request body. Save it to `docs/evidence/http_capture.png`.
3. Start a fresh capture and submit the same login at `https://localhost:8443/login`. Filter with `tcp.port == 8443 && tls` and select a **TLS Application Data** packet. Save that view to `docs/evidence/https_capture.png`.
4. If the browser upgrades the HTTP URL automatically, send the two login requests with curl as shown below. Use the disposable account details and keep cookies and response headers out of the screenshots.

```powershell
$demoLogin = '{"email":"capture@example.com","password":"DisposableDemoOnly2026!"}'
$demoLogin | curl.exe --http1.1 --noproxy "*" -s -o NUL -H "Content-Type: application/json" --data-binary "@-" http://localhost:3100/api/auth/login
$demoLogin | curl.exe --http1.1 --noproxy "*" -sk -o NUL -H "Content-Type: application/json" --data-binary "@-" https://localhost:8443/api/auth/login
```

The HTTPS command uses `-k` for the local Caddy development certificate. Port 8080 redirects to HTTPS, so use port 3100 for the HTTP comparison.

### Captured evidence (7 December 2026)

Both captures were taken with Wireshark's `tshark` (the command-line capture tool installed with Wireshark) on **Adapter for loopback traffic capture** (Npcap), using a disposable `@example.com` account registered only for this demonstration and a password made up for it. The sign-ins were sent with the curl commands above (`--http1.1`, no cookies). TLS decryption was **off**. Each screenshot shows the actual `tshark` command and its output for the saved capture file. Only the client-to-server direction of the HTTP stream is shown, so no response headers or session cookies appear. The raw `.pcapng` files stay on the capture machine and are not committed.

**HTTP — port 3100: the password is readable.** `tcp.port == 3100 && http` shows the `POST /api/auth/login`, and *Follow TCP Stream* (client → server) shows the JSON body with the demo password in plain text. A byte search of the raw capture also finds the password.

![HTTP loopback capture: readable POST body with the disposable demo password](docs/evidence/http_capture.png)

**HTTPS — port 8443: the password is not readable.** `tcp.port == 8443 && tls` shows only a TLS 1.3 handshake followed by **Application Data** records. The hex dump of the client's 292-byte Application Data record (the encrypted login request) is unreadable ciphertext, and a byte search of the raw capture does **not** find the password.

![HTTPS loopback capture: TLS 1.3 Application Data only, no readable credentials](docs/evidence/https_capture.png)

### Live response scan (7 December 2026)

Run against the local Compose stack in **Practice mode** (`LLM_PROVIDER=fake` set for the run only, so no paid model calls). Credential values are omitted.

| Endpoint | Stack profile | Command | Result |
| --- | --- | --- | --- |
| `https://localhost:8443` | HTTPS (`docker-compose.yml` + `docker-compose.https.yml`, `COOKIE_SECURE=true`) | `$env:ARCADE_E2E_URL='https://localhost:8443'; $env:SSL_CERT_FILE='<Caddy local root.crt>'; .\.venv\Scripts\python.exe -m pytest tests/test_security.py -q -rs` | **2 passed** (repo check + live scan) |
| `http://127.0.0.1:3100` | Plain HTTP (`docker-compose.yml` only, `COOKIE_SECURE=false`) | `$env:ARCADE_E2E_URL='http://127.0.0.1:3100'; .\.venv\Scripts\python.exe -m pytest tests/test_security.py -q -rs` | **2 passed** |

- The Caddy local CA (`/data/caddy/pki/authorities/local/root.crt`, copied out of the `caddy` container) was trusted **only for the test process** through `SSL_CERT_FILE`. TLS verification stayed on, with no `-k` or `verify=False`.
- Running the HTTP scan against port 3100 *while the HTTPS profile is active* fails with `401` on the first authenticated call. This is expected: in that profile the session cookies are `Secure`, so a client refuses to send them back over plain HTTP. That is why the HTTP scan uses the plain profile.
- Separate HTTPS check on the same stack: `POST https://localhost:8443/api/auth/register` → `201`, `Strict-Transport-Security: max-age=31536000; includeSubDomains`, and both `arcade_access` and `arcade_refresh` set with `HttpOnly; Path=/; SameSite=lax; Secure`. `GET http://127.0.0.1:8080/login` → `301` to `https://localhost:8443/login`.

---

## 3. Response-Scan, Cookie & Log-Redaction Tests

| Test File | What Was Scanned | Result |
| --- | --- | --- |
| [gateway/tests/test_security.py](gateway/tests/test_security.py) | Registration, login failures, `/api/me`, `/api/leaderboard/{mystery,kitchen,quiz}`, `/api/games/*`, unknown 404, 422 validation errors, 429 rate limits, forced unhandled `500`, stdout JSON log lines, and `COOKIE_SECURE=true` `Set-Cookie` flags. Asserted zero occurrences of `$argon2`, Python tracebacks, `JWT_SECRET`, `INTERNAL_SECRET`, `LLM_API_KEY`, another player's email, or raw passwords. | **3 passed, 0 failed** |
| [tests/test_security.py](tests/test_security.py) | Static repo checks (`.env.example` empty values, `Caddyfile` using only `reverse_proxy` + HSTS, `docker-compose.yml` hygiene) plus optional live response scan (`ARCADE_E2E_URL`) verifying no `solution.json`, culprit name, `"correct"` answer key, secret keys, or stack traces appear in HTTP responses. | **2 passed** over HTTPS (8443) and **2 passed** over plain HTTP (3100), live Practice-mode stack, 7 Dec 2026 (see section 2) |
| [tests/test_harness.py](tests/test_harness.py) | Structured log redaction (`password`, `token`, `api_key`, `email`, `system_prompt` stripped), >200 char truncation, and before/after attack fixtures. | **5 passed, 0 failed** |

---

## 4. Dependency Audit Results (`npm audit` & `pip-audit`)

### Frontend (`app/` — `npm audit`)
- **Command run**: `npm audit` in `app/` with `nuxt@4.7.1` installed (`485` audited packages).
- **Observed findings** (`12 vulnerabilities: 11 moderate, 1 high`):
  - `tar <= 8.0.1` (**high**) and transitive `minimatch 7.0.0 - 11.0.7` (**moderate**) via `readdir-glob -> archiver -> nitropack` and `@vue/language-core -> vue-tsc`.
- **Assessment & mitigation**: Running `npm audit fix` (without `--force`) attempted to downgrade `nuxt` from `4.7.1` to `4.6.3`, which introduced runtime Nuxt advisories, so `nuxt@4.7.1` was restored. All remaining `tar` / `minimatch` findings sit in build-time/dev-tooling archive helpers (`vue-tsc`, `nitropack` packager) rather than request-handling routes accepting user archives.

### Python Services (`uvx pip-audit --path <venv>\Lib\site-packages`)
| Environment | Observed Packages With Advisories | Count | Mitigation / Notes |
| --- | --- | --- | --- |
| Root dev (`.venv`) | `pytest 8.3.5` (2, dev-only), `python-dotenv 1.1.0` (2, fix `1.2.2`) | 4 | Dev/test runner only; not deployed to Player/Compose runtime containers. |
| Gateway (`gateway/.venv`) | `PyJWT 2.10.1` (22, fix `2.12.0+`), `starlette 0.46.2` (14, via `fastapi==0.115.12`), `pytest 8.3.5` (2), `python-dotenv 1.1.0` (2) | 40 | Gateway explicitly enforces `algorithms=["HS256"]`, `require=["exp", "sub", "jti", "ver"]`, no file uploads/Range static files, and `Caddy` front-end proxy. Recommended: bump `PyJWT` & `python-dotenv` before internet deployment. |
| Mystery (`mystery/.venv`) | `starlette 0.46.2` (14), `pytest 8.3.5` (2), `python-dotenv 1.1.0` (2) | 18 | Private container network only; `403` without `x-internal-secret` + `x-player-id`; no public exposure. |
| Kitchen (`kitchen/.venv`) | `litellm 1.74.9` (35, pinned by `crewai==0.193.2`), `chromadb 1.5.9` (5, transitive via `crewai`), `json-repair 0.25.2` (1), `starlette 0.46.2` (14), `pytest` (2), `python-dotenv` (2) | 58 | No LiteLLM proxy server or ChromaDB remote server is exposed; private container network only with gateway-enforced secret and input filtering. |
| Quiz (`quiz/.venv`) | `google-adk 1.20.0` (2, fix `1.28.1+`), `opentelemetry-api 1.37.0` (2), `starlette 0.46.2` (14), `pytest` (2), `python-dotenv` (2) | 22 | `adk web` is not exposed in runtime Docker/Compose or Player launcher; all endpoints require gateway internal secret. |
