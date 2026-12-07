param(
    [switch]$Https,
    [switch]$OpenBrowser,
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker Desktop was not found. Install it for Windows, then open Start-AI-Arcade.bat again."
}

docker info --format '{{.ServerVersion}}' 2>$null
if ($LASTEXITCODE -ne 0) {
    $desktop = Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"
    if (-not $OpenBrowser -or $CheckOnly -or -not (Test-Path -LiteralPath $desktop)) {
        throw "Docker is not running. Start Docker Desktop and run this launcher again."
    }
    Write-Host "Starting Docker Desktop..."
    Start-Process -FilePath $desktop -WindowStyle Hidden
    $dockerDeadline = (Get-Date).AddSeconds(90)
    do {
        Start-Sleep -Seconds 2
        docker info --format '{{.ServerVersion}}' 2>$null
    } while ($LASTEXITCODE -ne 0 -and (Get-Date) -lt $dockerDeadline)
    if ($LASTEXITCODE -ne 0) {
        throw "Docker did not become ready. Open Docker Desktop, finish its setup, then run this launcher again."
    }
}

docker compose version
if ($LASTEXITCODE -ne 0) { throw "Docker Compose is missing. Update Docker Desktop and try again." }
if ($CheckOnly) {
    Write-Host "Ready to start AI Arcade."
    exit 0
}

$composeFiles = if ($Https) { @("-f", "docker-compose.yml", "-f", "docker-compose.https.yml") } else { @("-f", "docker-compose.yml") }
$previousLangfuse = @{}
if (Test-Path -LiteralPath (Join-Path $RepoRoot ".env") -PathType Leaf) {
    foreach ($name in @("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL", "LANGFUSE_HOST", "LANGFUSE_CAPTURE_PROMPTS", "LANGFUSE_PRIVATE_PUBLIC_KEY", "LANGFUSE_PRIVATE_SECRET_KEY", "LANGFUSE_PRIVATE_BASE_URL")) {
        $previousLangfuse[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
        [Environment]::SetEnvironmentVariable($name, $null, "Process")
    }
}
try {
    docker compose @composeFiles up -d --build
    $composeExit = $LASTEXITCODE
} finally {
    foreach ($name in $previousLangfuse.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousLangfuse[$name], "Process")
    }
}
if ($composeExit -ne 0) { exit $composeExit }

$service = if ($Https) { "caddy" } else { "web" }
$containerPort = if ($Https) { 8443 } else { 3100 }
$published = docker compose @composeFiles port $service $containerPort
if ($LASTEXITCODE -ne 0 -or $published -notmatch ':(\d+)$') {
    throw "Could not find the published arcade port. Check 'docker compose ps'."
}
$scheme = if ($Https) { "https" } else { "http" }
$url = "${scheme}://localhost:$($Matches[1])"
$targetHealth = "$url/api/health"
Write-Host "Waiting for readiness at $targetHealth..."
$deadline = (Get-Date).AddSeconds(60)
$ready = $false
while ((Get-Date) -lt $deadline) {
    $healthOptions = @("--noproxy", "*", "--fail", "--silent", "--max-time", "3")
    if ($Https) { $healthOptions += "--insecure" }
    curl.exe @healthOptions $targetHealth | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $ready = $true
        break
    }
    Start-Sleep -Seconds 1
}
if (-not $ready) {
    throw "The services started, but the page did not become ready. Run 'docker compose logs' to check which service failed."
}

Write-Host "AI Arcade is ready at $url"
if ($OpenBrowser) { Start-Process $url }
