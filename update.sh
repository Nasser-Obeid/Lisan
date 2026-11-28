#!/usr/bin/env bash
# Updates Lisan: pulls the latest code (if this is a git checkout) and refreshes the Python
# packages inside the existing .venv. Settings and downloaded models are kept.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
VPY="$ROOT/.venv/bin/python"
MARKER="$ROOT/.venv/lisan-install.txt"

if [ -t 1 ]; then C_STEP=$'\033[1;36m'; C_WARN=$'\033[33m'; C_OK=$'\033[32m'; C_0=$'\033[0m'
else C_STEP=""; C_WARN=""; C_OK=""; C_0=""; fi
step() { printf '\n%s%s%s\n' "$C_STEP" "$1" "$C_0"; }
warn() { printf '    %s!   %s%s\n' "$C_WARN" "$1" "$C_0"; }

if [ ! -x "$VPY" ]; then
  echo "Lisan is not installed yet. Run ./install.sh first."
  exit 1
fi

step "[1] Getting the latest version"
if [ -d .git ]; then
  if command -v git >/dev/null 2>&1; then
    if ! git pull --ff-only; then
      warn "git pull failed. If you changed files in this folder, undo the changes (or 'git stash') and try again."
      exit 1
    fi
  else
    warn "git is not installed, so the code cannot be updated automatically. Skipping to the packages."
  fi
else
  echo "    This folder is not a git checkout. To update the code, download the new ZIP from GitHub"
  echo "    and extract it over this folder (keep .venv), then run ./update.sh again."
fi

step "[2] Updating Python packages"
"$VPY" -m pip install --upgrade pip --disable-pip-version-check --quiet
REQ="requirements.txt"
if [ -f "$MARKER" ]; then
  if grep -q '^type=full' "$MARKER"; then REQ="requirements-full.txt"; fi
elif "$VPY" -c 'import torch' >/dev/null 2>&1; then
  REQ="requirements-full.txt"
fi
echo "    Using $REQ"
# The default "only-if-needed" upgrade strategy keeps the PyTorch build chosen by install.sh.
"$VPY" -m pip install --upgrade -r "$ROOT/$REQ"
if [ -f "$MARKER" ] && grep -q '^cuda_libs=1' "$MARKER"; then
  "$VPY" -m pip install --upgrade nvidia-cublas-cu12 'nvidia-cudnn-cu12==9.*'
fi
"$VPY" -m pip install --no-deps --quiet -e "$ROOT"
chmod +x "$ROOT"/*.sh "$ROOT"/*.command 2>/dev/null || true

step "[3] Checking the system"
"$VPY" -m lisan cli --check || warn "The system check reported a problem. See docs/TROUBLESHOOTING.md."
printf '\n%sUpdate finished.%s\n' "$C_OK" "$C_0"
