#!/usr/bin/env bash
# Builds dist/Candide-<arch>.AppImage: python-build-standalone, uv, and Candide with its
# dependencies from PyPI (prism-gui included). Needs curl, tar and a glibc Linux.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PYTHON_VERSION=3.13
UV_VERSION=0.13.14
ARCH=$(uname -m)
WORK=${WORK:-$ROOT/build-appimage}
APPDIR=$WORK/Candide.AppDir

mkdir -p "$WORK" "$ROOT/dist"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/opt/uv"

if [ ! -f "$WORK/uv.tar.gz" ]; then
    curl -fLsS -o "$WORK/uv.tar.gz" \
        "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$ARCH-unknown-linux-gnu.tar.gz"
fi
tar -xzf "$WORK/uv.tar.gz" -C "$WORK"
cp "$WORK"/uv-"$ARCH"-unknown-linux-gnu/uv "$APPDIR/opt/uv/uv"
UV="$APPDIR/opt/uv/uv"

"$UV" python install "$PYTHON_VERSION" --install-dir "$APPDIR/opt" --no-bin
PYTHON_DIR=$(find "$APPDIR/opt" -maxdepth 1 -type d -name 'cpython-*' | head -1)
PYTHON="$PYTHON_DIR/bin/python$PYTHON_VERSION"
ln -sf "python$PYTHON_VERSION" "$PYTHON_DIR/bin/python3"
rm -f "$PYTHON_DIR"/lib/python*/EXTERNALLY-MANAGED

"$UV" pip install --python "$PYTHON" --no-cache "$ROOT" certifi
"$PYTHON" "$HERE/../relocatable_scripts.py" "$PYTHON_DIR/bin" "python$PYTHON_VERSION" > /dev/null
# uv leaves absolute alias symlinks (opt/cpython-3.13-...): they point outside the mounted image
find "$APPDIR/opt" -maxdepth 1 -type l -delete

cp "$HERE/AppRun" "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"
cp "$ROOT/packaging/icon/candide.png" "$APPDIR/candide.png"
cp "$HERE/candide.desktop" "$APPDIR/candide.desktop"

TOOL="$WORK/appimagetool-$ARCH.AppImage"
if [ ! -f "$TOOL" ]; then
    curl -fLsS -o "$TOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-$ARCH.AppImage"
    chmod +x "$TOOL"
fi
ARCH=$ARCH "$TOOL" --appimage-extract-and-run -n "$APPDIR" "$ROOT/dist/Candide-$ARCH.AppImage"
