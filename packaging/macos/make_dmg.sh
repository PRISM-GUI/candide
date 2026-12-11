#!/usr/bin/env bash
# Builds dist/Candide-<arch>.dmg: Candide.app with python-build-standalone, uv, and Candide with
# its dependencies from PyPI (prism-gui included). Unsigned but for an ad-hoc signature: the
# first launch needs right-click > Open. Runs on macOS (sips, iconutil, hdiutil, codesign).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PYTHON_VERSION=3.13
UV_VERSION=0.13.14
ARCH=$(uname -m)
UV_ARCH=$([ "$ARCH" = arm64 ] && echo aarch64 || echo x86_64)
WORK=${WORK:-$ROOT/build-macos}
APP=$WORK/Candide.app
RES=$APP/Contents/Resources
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/src/candide/__init__.py")
# prism-gui's macOS wheel carries Homebrew GCC's libstdc++, built for the runner's macOS
MIN_MACOS=${MIN_MACOS:-$(sw_vers -productVersion | cut -d. -f1).0}

mkdir -p "$WORK" "$ROOT/dist"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RES/uv"

if [ ! -f "$WORK/uv.tar.gz" ]; then
    curl -fLsS -o "$WORK/uv.tar.gz" \
        "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$UV_ARCH-apple-darwin.tar.gz"
fi
tar -xzf "$WORK/uv.tar.gz" -C "$WORK"
cp "$WORK/uv-$UV_ARCH-apple-darwin/uv" "$RES/uv/uv"
UV="$RES/uv/uv"

STAGING=$WORK/python-staging
rm -rf "$STAGING"
"$UV" python install "$PYTHON_VERSION" --install-dir "$STAGING" --no-bin
mv "$(find "$STAGING" -maxdepth 1 -type d -name 'cpython-*' | head -1)" "$RES/python"
PYTHON="$RES/python/bin/python$PYTHON_VERSION"
ln -sf "python$PYTHON_VERSION" "$RES/python/bin/python3"
rm -f "$RES"/python/lib/python*/EXTERNALLY-MANAGED

"$UV" pip install --python "$PYTHON" --no-cache "$ROOT" certifi
"$PYTHON" "$ROOT/packaging/relocatable_scripts.py" "$RES/python/bin" "python$PYTHON_VERSION" > /dev/null

ICONSET=$WORK/candide.iconset
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
for SIZE in 16 32 128 256 512; do
    sips -z $SIZE $SIZE "$ROOT/packaging/icon/candide.png" --out "$ICONSET/icon_${SIZE}x${SIZE}.png" > /dev/null
    DOUBLE=$((SIZE * 2))
    [ $DOUBLE -le 512 ] && sips -z $DOUBLE $DOUBLE "$ROOT/packaging/icon/candide.png" \
        --out "$ICONSET/icon_${SIZE}x${SIZE}@2x.png" > /dev/null
done
iconutil -c icns -o "$RES/candide.icns" "$ICONSET"

sed -e "s/@VERSION@/$VERSION/g" -e "s/@MIN_MACOS@/$MIN_MACOS/g" "$HERE/Info.plist.in" > "$APP/Contents/Info.plist"
cp "$HERE/launcher.sh" "$APP/Contents/MacOS/Candide"
chmod +x "$APP/Contents/MacOS/Candide"

codesign --force --deep --sign - "$APP"

DMGROOT=$WORK/dmg
rm -rf "$DMGROOT" && mkdir -p "$DMGROOT"
cp -R "$APP" "$DMGROOT/"
ln -s /Applications "$DMGROOT/Applications"
hdiutil create -volname Candide -srcfolder "$DMGROOT" -ov -format UDZO "$ROOT/dist/Candide-$ARCH.dmg"
