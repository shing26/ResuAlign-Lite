#!/usr/bin/env sh
# Thin wrapper: all startup logic lives in bootstrap.py (single source of
# truth; see README quick start).
set -eu

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  PY="python3"
else
  PY="python"
fi

exec "$PY" "$ROOT/bootstrap.py" --init --start "$@"
