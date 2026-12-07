param(
    [switch]$Volumes
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

if ($Volumes) {
    docker compose -f docker-compose.yml -f docker-compose.https.yml down -v
} else {
    docker compose -f docker-compose.yml -f docker-compose.https.yml down
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "AI Arcade Compose stack stopped."
