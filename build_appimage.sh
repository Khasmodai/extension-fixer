#!/bin/bash
set -euo pipefail

APP_ID="io.github.khasmodai.FileExtensionFixer"

if [ -z "${VIRTUAL_ENV:-}" ]; then
    echo "Error: You must activate your Python virtual environment first."
    echo "Please run: source venv/bin/activate"
    exit 1
fi

echo "==> Preparing environment..."
if ! command -v pyinstaller >/dev/null 2>&1; then
    pip install pyinstaller
fi

echo "==> Freezing Python application with PyInstaller..."
pyinstaller --noconfirm file-extension-fixer.spec

echo "==> Creating AppDir structure..."
APPDIR="AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin"
mkdir -p "$APPDIR/usr/share/applications"
mkdir -p "$APPDIR/usr/share/icons/hicolor/scalable/apps"

# Copy compiled binary and bundled runtime files
cp -r dist/file-extension-fixer/* "$APPDIR/usr/bin/"

# Copy desktop metadata (both standard XDG location and AppDir root)
cp "${APP_ID}.desktop" "$APPDIR/usr/share/applications/"
cp "${APP_ID}.desktop" "$APPDIR/"

# Copy single-source SVG icon under the canonical App ID name
cp "src/assets/icon.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/${APP_ID}.svg"
cp "src/assets/icon.svg" "$APPDIR/${APP_ID}.svg"

# Create AppRun entry point with bundled magic.mgc fallback
cat << 'EOF' > "$APPDIR/AppRun"
#!/bin/sh
HERE="$(dirname "$(readlink -f "${0}")")"
export PATH="${HERE}/usr/bin:${PATH}"
if [ -z "${MAGIC:-}" ] && [ -f "${HERE}/usr/bin/_internal/magic/magic.mgc" ]; then
    export MAGIC="${HERE}/usr/bin/_internal/magic/magic.mgc"
fi
exec "${HERE}/usr/bin/file-extension-fixer" "$@"
EOF
chmod +x "$APPDIR/AppRun"

echo "==> Ensuring appimagetool is available..."
if [ ! -f "appimagetool-x86_64.AppImage" ]; then
    wget -q https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x appimagetool-x86_64.AppImage
fi

echo "==> Building AppImage..."
ARCH=x86_64 ./appimagetool-x86_64.AppImage --appimage-extract-and-run "$APPDIR"

echo "==> Done! AppImage created successfully."
