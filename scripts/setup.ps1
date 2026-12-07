$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

Write-Host "1/4 Checking tools (uv, Node/npm, Docker)..."
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv is required (https://docs.astral.sh/uv/)."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    if (Test-Path "C:\Program Files\nodejs\npm.cmd") {
        $env:PATH = "C:\Program Files\nodejs;" + $env:PATH
    } else {
        throw "Node.js / npm is required."
    }
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is required to run the Developer stack."
}

if (-not (Test-Path ".env")) {
    Write-Host "2/4 Creating local .env from .env.example (fake practice defaults)..."
    @"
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
"@ | Set-Content -Path ".env" -Encoding UTF8
} else {
    Write-Host "2/4 Keeping existing local .env."
}

Write-Host "3/4 Creating Python 3.12 virtual environments..."
uv python install 3.12 | Out-Null

$venvSpecs = @(
    @{ Path = ".venv"; Req = "requirements-dev.txt" },
    @{ Path = "gateway\.venv"; Req = "gateway\requirements.txt" },
    @{ Path = "mystery\.venv"; Req = "mystery\requirements.txt" },
    @{ Path = "kitchen\.venv"; Req = "kitchen\requirements.txt" },
    @{ Path = "quiz\.venv"; Req = "quiz\requirements.txt" }
)
foreach ($spec in $venvSpecs) {
    if (-not (Test-Path $spec.Path)) {
        uv venv $spec.Path --python 3.12
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    $py = Join-Path $spec.Path "Scripts\python.exe"
    uv pip install --python $py -r $spec.Req
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if ($spec.Path -ne ".venv") {
        uv pip install --python $py pytest
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
}

Write-Host "4/4 Installing Nuxt frontend dependencies..."
Push-Location "app"
try {
    npm ci
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host "Setup complete! Run .\scripts\start.ps1 to start AI Arcade."
