#!/usr/bin/env bash
# Starts Lisan (Linux and macOS).
#   ./run.sh                 open the window
#   ./run.sh cli --help      the command-line interface (same as .venv/bin/lisan-cli)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -x "$ROOT/.venv/bin/python" ]; then
  echo "Lisan is not installed yet. Run ./install.sh first (macOS: double-click install.command)."
  exit 1
fi
# The app also looks in tools/ffmpeg/bin itself; adding it here is harmless.
export PATH="$ROOT/tools/ffmpeg/bin:$PATH"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
exec "$ROOT/.venv/bin/python" -m lisan "$@"
