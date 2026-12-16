#!/usr/bin/env bash
# Builds dist/Candide-x86_64-setup.exe: python-build-standalone, uv, and Candide with its
# dependencies from PyPI (prism-gui included), wrapped by Inno Setup. Runs in Git Bash on Windows
# (curl, cygpath) with Inno Setup 6 installed. Unsigned: SmartScreen warns on first run.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PYTHON_VERSION=3.13
UV_VERSION=0.13.14
WORK=${WORK:-$ROOT/build-windows}
STAGE=$WORK/Candide
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/src/candide/__init__.py")

mkdir -p "$WORK" "$ROOT/dist"
rm -rf "$STAGE"
mkdir -p "$STAGE/uv"

if [ ! -f "$WORK/uv.zip" ]; then
    curl -fLsS -o "$WORK/uv.zip" \
        "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-x86_64-pc-windows-msvc.zip"
fi
rm -rf "$WORK/uv-unzipped" && mkdir -p "$WORK/uv-unzipped"
# Git Bash has no unzip; Windows' own tar (bsdtar) reads zip files.
/c/Windows/System32/tar.exe -xf "$(cygpath -w "$WORK/uv.zip")" -C "$(cygpath -w "$WORK/uv-unzipped")"
cp "$(find "$WORK/uv-unzipped" -name uv.exe | head -1)" "$STAGE/uv/uv.exe"
UV="$STAGE/uv/uv.exe"

STAGING=$WORK/python-staging
rm -rf "$STAGING"
"$UV" python install "$PYTHON_VERSION" --install-dir "$STAGING" --no-bin
mv "$(find "$STAGING" -maxdepth 1 -type d -name 'cpython-*' | head -1)" "$STAGE/python"
PYTHON="$STAGE/python/python.exe"
rm -f "$STAGE"/python/Lib/EXTERNALLY-MANAGED

"$UV" pip install --python "$PYTHON" --no-cache "$ROOT"
# Byte-compile now: an install for all users goes to Program Files, where python cannot write
# its caches, and every launch would compile again. Some packages ship files written for other
# python versions, so a few failures are expected and harmless.
"$PYTHON" -I -m compileall -q -j 0 "$STAGE/python/Lib" > /dev/null || true

cp "$HERE/launch.pyw" "$STAGE/launch.pyw"
"$UV" run --no-project --with pillow python -I -c \
    "import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2], sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])" \
    "$(cygpath -w "$ROOT/packaging/icon/candide.png")" "$(cygpath -w "$STAGE/candide.ico")"

ISCC=$(command -v iscc || echo "/c/Program Files (x86)/Inno Setup 6/ISCC.exe")
CANDIDE_VERSION=$VERSION CANDIDE_STAGE=$(cygpath -w "$STAGE") \
    "$ISCC" //Q "//O$(cygpath -w "$ROOT/dist")" "$(cygpath -w "$HERE/candide.iss")"
