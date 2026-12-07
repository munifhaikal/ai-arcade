#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-1.0.0}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "1/5 Generating static Nuxt 4 frontend..."
(cd app && npm ci && npm run generate)

APPDIR="$REPO_ROOT/build/AIArcade.AppDir"
rm -rf "$APPDIR" "$REPO_ROOT/build/py_linux"
mkdir -p "$APPDIR/usr/bin" "$REPO_ROOT/installer/Output"

echo "2/5 Installing standalone Python 3.12 runtime into AppDir..."
uv python install 3.12 --install-dir "$REPO_ROOT/build/py_linux"
# In uv's standalone runtime, bin/python3 is a symlink to python3.12, so match links as well as files.
FOUND_PY="$(find "$REPO_ROOT/build/py_linux" \( -type f -o -type l \) -path '*/bin/python3' | head -n 1)"
if [ -z "$FOUND_PY" ]; then
  echo "ERROR: Could not locate standalone Python 3.12 runtime." >&2
  exit 1
fi
PY_SRC_DIR="$(cd "$(dirname "$FOUND_PY")/.." && pwd)"
cp -a "$PY_SRC_DIR" "$APPDIR/usr/bin/python"
BUNDLED_PY="$APPDIR/usr/bin/python/bin/python3"

echo "3/5 Installing isolated per-service packages..."
mkdir -p "$APPDIR/usr/bin/pkgs"
for svc in gateway mystery kitchen quiz; do
  uv pip install --python "$BUNDLED_PY" --target "$APPDIR/usr/bin/pkgs/$svc" -r "$REPO_ROOT/$svc/requirements.txt"
done

echo "4/5 Staging AI Arcade sources and static Nuxt bundle..."
cp "$REPO_ROOT/launcher.py" "$APPDIR/usr/bin/"
cp -a "$REPO_ROOT/shared" "$APPDIR/usr/bin/"
cp -a "$REPO_ROOT/harness" "$APPDIR/usr/bin/"
for svc in gateway mystery kitchen quiz; do
  mkdir -p "$APPDIR/usr/bin/$svc"
  rsync -a --exclude '.venv' --exclude '__pycache__' --exclude 'tests' --exclude 'runtime_data' --exclude '*.sqlite3*' \
    "$REPO_ROOT/$svc/" "$APPDIR/usr/bin/$svc/"
done
cp -a "$REPO_ROOT/app/.output/public" "$APPDIR/usr/bin/static"
find "$APPDIR" -type d -name '__pycache__' -exec rm -rf {} +

if [ -e "$APPDIR/usr/bin/.env" ]; then
  echo "ERROR: .env must never be bundled!" >&2
  exit 1
fi
# Scan everything this project puts in the bundle (launcher, shared code, services, settings, pages).
# The Python runtime and the PyPI packages under pkgs/ are third-party downloads that cannot hold the
# developer's key; LiteLLM, for one, ships placeholder keys like "sk-1234..." in its docstrings.
if grep -rnIP --exclude-dir=pkgs --exclude-dir=python \
    "(?<![A-Za-z0-9_-])(sk-(proj-)?[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,})" "$APPDIR/usr/bin/"; then
  echo "ERROR: Potential API key detected in Linux bundle!" >&2
  exit 1
fi

echo "5/5 Building Linux AppImage..."
cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/python/bin/python3" "$HERE/usr/bin/launcher.py" "$@"
EOF
chmod +x "$APPDIR/AppRun"

cat > "$APPDIR/ai-arcade.desktop" <<'EOF'
[Desktop Entry]
Name=AI Arcade
Exec=AppRun
Icon=ai-arcade
Type=Application
Categories=Game;
EOF

cp "$REPO_ROOT/app/public/images/arcade-homepage.png" "$APPDIR/ai-arcade.png"

APPIMAGETOOL="${APPIMAGETOOL:-appimagetool}"
ARCH=x86_64 "$APPIMAGETOOL" "$APPDIR" "$REPO_ROOT/installer/Output/AIArcade-${VERSION}.AppImage"
chmod +x "$APPDIR/../.." "$REPO_ROOT/installer/Output/AIArcade-${VERSION}.AppImage" 2>/dev/null || chmod +x "$REPO_ROOT/installer/Output/AIArcade-${VERSION}.AppImage"
echo "Done! Output in installer/Output/AIArcade-${VERSION}.AppImage"
