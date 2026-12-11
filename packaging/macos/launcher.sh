#!/bin/bash
# Candide.app's executable: starts Candide with the python bundled in the app.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RES="$HERE/../Resources"
PYTHON="$RES/python/bin/python3"

# An app started from the Dock gets a bare PATH: add Homebrew's, then the bundled tools last, so
# the user's own python, git, meson and clangd win.
export PATH="${PATH}:/opt/homebrew/bin:/usr/local/bin:$RES/python/bin:$RES/uv"
export CANDIDE_UV="$RES/uv/uv"
if [ -z "${SSL_CERT_FILE:-}" ]; then
    SSL_CERT_FILE=$("$PYTHON" -I -m certifi 2>/dev/null || true)
    [ -n "$SSL_CERT_FILE" ] && export SSL_CERT_FILE
fi
exec "$PYTHON" -I -m candide "$@"
