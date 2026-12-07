param(
    [string]$Version = "1.0.0"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

Write-Host "1/6 Generating static Nuxt 4 frontend..."
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    if (Test-Path "C:\Program Files\nodejs\npm.cmd") {
        $env:PATH = "C:\Program Files\nodejs;" + $env:PATH
    }
}
Push-Location (Join-Path $RepoRoot "app")
try {
    npm ci
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm run generate
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

$StageDir = Join-Path $RepoRoot "dist\AIArcade"
if (Test-Path $StageDir) { Remove-Item $StageDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

Write-Host "2/6 Installing standalone Python 3.12 runtime into bundle..."
$PyStage = Join-Path $StageDir "python"
uv python install 3.12 --install-dir (Join-Path $RepoRoot "build\py_win")
$FoundPy = Get-ChildItem (Join-Path $RepoRoot "build\py_win") -Filter "python.exe" -Recurse | Select-Object -First 1
if (-not $FoundPy) { throw "Could not locate standalone Python 3.12 runtime." }
Copy-Item -Path $FoundPy.Directory.FullName -Destination $PyStage -Recurse -Force
$BundledPython = Join-Path $PyStage "python.exe"

Write-Host "3/6 Installing isolated per-service packages..."
$PkgRoot = Join-Path $StageDir "pkgs"
New-Item -ItemType Directory -Force -Path $PkgRoot | Out-Null
foreach ($svc in @("gateway", "mystery", "kitchen", "quiz")) {
    $Target = Join-Path $PkgRoot $svc
    uv pip install --python $BundledPython --target $Target -r (Join-Path $RepoRoot "$svc\requirements.txt")
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "4/6 Copying source modules and built static pages..."
Copy-Item -Path (Join-Path $RepoRoot "launcher.py") -Destination $StageDir -Force
foreach ($dir in @("shared", "harness")) {
    Copy-Item -Path (Join-Path $RepoRoot $dir) -Destination (Join-Path $StageDir $dir) -Recurse -Force
}
foreach ($svc in @("gateway", "mystery", "kitchen", "quiz")) {
    $DstSvc = Join-Path $StageDir $svc
    New-Item -ItemType Directory -Force -Path $DstSvc | Out-Null
    Copy-Item -Path (Join-Path $RepoRoot "$svc\*") -Destination $DstSvc -Recurse -Force -Exclude ".venv","__pycache__","tests","runtime_data","*.sqlite3*"
}
Copy-Item -Path (Join-Path $RepoRoot "app\.output\public") -Destination (Join-Path $StageDir "static") -Recurse -Force

# Prune cache/test files and verify no developer .env or API key leaked
Get-ChildItem $StageDir -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
if (Test-Path (Join-Path $StageDir ".env")) { throw "ERROR: .env must never be bundled!" }
# Scan everything this project puts in the bundle (launcher, shared code, services, settings, pages).
# The Python runtime and the PyPI packages under pkgs\ are third-party downloads that cannot hold the
# developer's key; LiteLLM, for one, ships placeholder keys like "sk-1234..." in its docstrings.
$LeakHits = Get-ChildItem -Path $StageDir -Recurse -File |
    Where-Object { -not $_.FullName.StartsWith($PkgRoot) -and -not $_.FullName.StartsWith($PyStage) } |
    Select-String -Pattern "\bsk-(?:proj-)?[A-Za-z0-9]{20,}|\bAIza[0-9A-Za-z_-]{30,}" -ErrorAction SilentlyContinue
if ($LeakHits) { throw "ERROR: Potential API key detected in Windows bundle!" }

Write-Host "5/6 Building native AIArcade.exe launcher stub..."
uv pip install --system pyinstaller | Out-Null
# Folder mode, not --onefile: a one-file exe runs as two processes (unpacker + program), and killing
# the outer one would leave the program and the games running. Folder mode is one process.
$StubDist = Join-Path $RepoRoot "build\stub_dist"
pyinstaller --onedir --name AIArcade --distpath $StubDist --workpath (Join-Path $RepoRoot "build\pyinstaller_win") --specpath (Join-Path $RepoRoot "build") (Join-Path $RepoRoot "installer\win_stub.py") --clean --noconfirm
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Copy-Item -Path (Join-Path $StubDist "AIArcade\*") -Destination $StageDir -Recurse -Force
# The stub runs launcher.py with the bundled runtime; check both are really in the bundle.
foreach ($needed in @("AIArcade.exe", "launcher.py", "python\python.exe")) {
    if (-not (Test-Path (Join-Path $StageDir $needed))) { throw "ERROR: $needed missing from bundle." }
}

$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $iscc) {
    $fallback = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if (Test-Path $fallback) { $iscc = Get-Item $fallback }
}
if (-not $iscc) {
    throw "Inno Setup 6 (iscc) not found. Install Inno Setup 6 and retry."
}

Write-Host "6/6 Compiling Windows Installer..."
& $iscc "/DAppVersion=$Version" "installer\windows.iss"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Done! Output in installer\Output\AIArcade-Setup-$Version.exe"
