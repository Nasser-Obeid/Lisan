#!/usr/bin/env bash
# Lisan installer for Linux and macOS.
#
#   ./install.sh            interactive install (asks one question: Full or Light)
#   ./install.sh --full     skip the question, Full install
#   ./install.sh --light    skip the question, Light install
#   ./install.sh --yes      accept every default (unattended)
#   PYTHON=/path/to/python3.12 ./install.sh    use a specific Python
#
# Safe to run again at any time: finished steps are detected and skipped.
# Written for bash 3.2 (the version macOS ships), so no bash-4-only features.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

VENV="$ROOT/.venv"
VPY="$VENV/bin/python"
MARKER="$VENV/lisan-install.txt"
TORCH_CUDA="https://download.pytorch.org/whl/cu128"
TORCH_CPU="https://download.pytorch.org/whl/cpu"
OLLAMA_MODEL="qwen3:8b"

MODE=""
ASSUME_YES=0
for arg in "$@"; do
  case "$arg" in
    --full) MODE="full" ;;
    --light) MODE="light" ;;
    -y|--yes) ASSUME_YES=1 ;;
    -h|--help)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 1 ;;
  esac
done
# No keyboard attached (e.g. piped): use the defaults.
if [ ! -t 0 ]; then ASSUME_YES=1; fi

# ------------------------------------------------------------------ messages
if [ -t 1 ]; then
  C_STEP=$'\033[1;36m'; C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[1;31m'; C_B=$'\033[1m'; C_0=$'\033[0m'
else
  C_STEP=""; C_OK=""; C_WARN=""; C_ERR=""; C_B=""; C_0=""
fi
STEP_NO=0
WARNINGS=""

step() { STEP_NO=$((STEP_NO + 1)); printf '\n%s[%d] %s%s\n' "$C_STEP" "$STEP_NO" "$1" "$C_0"; }
ok()   { printf '    %sOK%s  %s\n' "$C_OK" "$C_0" "$1"; }
info() { printf '        %s\n' "$1"; }
warn() { printf '    %s!   %s%s\n' "$C_WARN" "$1" "$C_0"; WARNINGS="${WARNINGS}    - $1"$'\n'; }
die() {
  # die "what went wrong" "fix line 1" "fix line 2" ...
  printf '\n    %sX   %s%s\n' "$C_ERR" "$1" "$C_0"
  shift
  if [ "$#" -gt 0 ]; then
    printf '        %sHow to fix it:%s\n' "$C_WARN" "$C_0"
    for line in "$@"; do printf '          - %s\n' "$line"; done
  fi
  printf '\n        More help: docs/TROUBLESHOOTING.md\n'
  exit 1
}

# ask_yn "Question" Y|N  -> returns 0 for yes
ask_yn() {
  local q="$1" def="$2" hint ans
  if [ "$def" = "Y" ]; then hint="[Y/n]"; else hint="[y/N]"; fi
  if [ "$ASSUME_YES" = 1 ]; then
    printf '    ?   %s %s (automatic: default)\n' "$q" "$hint"
    [ "$def" = "Y" ]; return
  fi
  while true; do
    printf '    ?   %s %s ' "$q" "$hint"
    read -r ans || ans=""
    case "$ans" in
      "") [ "$def" = "Y" ]; return ;;
      y|Y|yes|YES|Yes) return 0 ;;
      n|N|no|NO|No) return 1 ;;
      *) echo "        Please type y or n, then press Enter." ;;
    esac
  done
}

have() { command -v "$1" >/dev/null 2>&1; }

SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo"; fi

OS="$(uname -s)"
case "$OS" in
  Linux) PLATFORM="linux" ;;
  Darwin) PLATFORM="mac" ;;
  *) die "This installer supports Linux and macOS (found: $OS)." "On Windows, double-click install.bat instead." ;;
esac

printf '\n  %s==============================================%s\n' "$C_STEP" "$C_0"
printf '  %s Lisan installer - AI subtitles and translation%s\n' "$C_STEP" "$C_0"
printf '  %s==============================================%s\n' "$C_STEP" "$C_0"
echo "   Folder: $ROOT"
echo "   You can run this installer again at any time; it skips finished steps."

# ------------------------------------------------------------------ 1. system packages
if [ "$PLATFORM" = "linux" ]; then
  step "Checking system packages (Python, ffmpeg, libraries for the window)"
  PM=""
  for p in apt-get dnf pacman zypper; do
    if have "$p"; then PM="$p"; break; fi
  done

  # Package lists per package manager. The Qt libraries are what PySide6 needs to open a window.
  case "$PM" in
    apt-get)
      PKGS="python3 python3-venv python3-pip ffmpeg curl libxcb-cursor0 libxkbcommon-x11-0 libegl1 libgl1 \
libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 \
libxcb-xinerama0 libxcb-xkb1 libfontconfig1 libdbus-1-3 fonts-noto-core" ;;
    dnf)
      PKGS="python3 python3-pip ffmpeg curl xcb-util-cursor libxkbcommon-x11 mesa-libEGL mesa-libGL \
xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil fontconfig dbus-libs google-noto-sans-arabic-fonts" ;;
    pacman)
      PKGS="python ffmpeg curl xcb-util-cursor libxkbcommon-x11 libglvnd xcb-util-wm xcb-util-image \
xcb-util-keysyms xcb-util-renderutil fontconfig noto-fonts" ;;
    zypper)
      PKGS="python3 python3-pip ffmpeg curl libxcb-cursor0 libxkbcommon-x11-0 libEGL1 libGL1 libxcb-icccm4 \
libxcb-image0 libxcb-keysyms1 libxcb-render-util0 fontconfig google-noto-sans-arabic-fonts" ;;
    *) PKGS="" ;;
  esac

  is_installed() {
    case "$PM" in
      apt-get) dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "install ok installed" ;;
      dnf|zypper) rpm -q --whatprovides "$1" >/dev/null 2>&1 ;;
      pacman) pacman -Qq "$1" >/dev/null 2>&1 ;;
    esac
  }
  pm_install() {
    case "$PM" in
      apt-get) $SUDO apt-get install -y "$@" ;;
      dnf) $SUDO dnf install -y "$@" ;;
      pacman) $SUDO pacman -S --needed --noconfirm "$@" ;;
      zypper) $SUDO zypper --non-interactive install "$@" ;;
    esac
  }

  if [ -z "$PM" ]; then
    warn "Unknown package manager. Please install Python 3.10-3.12 (with venv), ffmpeg and libxcb-cursor0 yourself."
  else
    MISSING=""
    for p in $PKGS; do
      if ! is_installed "$p"; then MISSING="$MISSING $p"; fi
    done
    if [ "$PM" = "apt-get" ] && [ -n "$MISSING" ]; then
      # Drop names this distribution release does not have, so one unknown name cannot block the rest.
      KNOWN=""
      for p in $MISSING; do
        if apt-cache show "$p" >/dev/null 2>&1; then KNOWN="$KNOWN $p"; fi
      done
      MISSING="$KNOWN"
    fi
    if [ -z "${MISSING// /}" ]; then
      ok "All system packages are already installed"
    else
      info "Missing:$MISSING"
      if ask_yn "Install them now with $PM (uses sudo, may ask for your password)?" Y; then
        if [ "$PM" = "apt-get" ]; then $SUDO apt-get update || warn "apt-get update reported a problem"; fi
        # shellcheck disable=SC2086
        if ! pm_install $MISSING; then
          warn "Installing all at once failed; trying the packages one by one."
          for p in $MISSING; do
            pm_install "$p" || warn "Could not install $p"
          done
        fi
        ok "System packages done"
      else
        warn "Skipped system packages. Lisan may not start without them (see docs/TROUBLESHOOTING.md)."
      fi
    fi
    if [ "$PM" = "dnf" ] && ! have ffmpeg; then
      warn "ffmpeg is missing. On Fedora, enable RPM Fusion (https://rpmfusion.org) and run: sudo dnf install ffmpeg"
      info "(The 'ffmpeg-free' package also works, but cannot encode H.264 for burned-in videos.)"
    fi
  fi
else
  step "Checking Homebrew, Python and ffmpeg"
  if ! have brew; then
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
      if [ -x "$b" ]; then eval "$("$b" shellenv)"; break; fi
    done
  fi
  if ! have brew; then
    die "Homebrew is required on macOS (it installs Python and ffmpeg)." \
      'Install it by pasting this into Terminal: /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"' \
      "Then run install.command (or ./install.sh) again."
  fi
  ok "Homebrew found"
  NEED=""
  brew list --versions python@3.12 >/dev/null 2>&1 || NEED="$NEED python@3.12"
  # Homebrew's regular "ffmpeg" has no libass (needed to burn subtitles) since Jan 2026;
  # "ffmpeg-full" has it. It is keg-only (not on PATH); Lisan finds it on its own.
  brew list --versions ffmpeg-full >/dev/null 2>&1 || NEED="$NEED ffmpeg-full"
  if [ -n "$NEED" ]; then
    info "Installing with Homebrew:$NEED (a few minutes)"
    # shellcheck disable=SC2086
    brew install $NEED || die "Homebrew could not install:$NEED" "Run 'brew doctor' and fix what it reports, then try again."
  fi
  ok "Python 3.12 and ffmpeg are installed"
  if [ "$(uname -m)" != "arm64" ]; then
    warn "This is an Intel Mac. Lisan works, but slowly; the Light install with a cloud API is recommended."
  fi
fi

# ------------------------------------------------------------------ 2. Python
step "Looking for Python 3.10 - 3.12"

py_version() { "$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null; }
py_ok() {
  # 0 = 3.10-3.12, 2 = 3.13 (accepted with a warning), 1 = unusable
  local v
  v="$(py_version "$1")" || return 1
  case "$v" in
    3.10|3.11|3.12) return 0 ;;
    3.13) return 2 ;;
    *) return 1 ;;
  esac
}

PY=""
PY_WARN=0
if [ -x "$VPY" ]; then
  rc=0; py_ok "$VPY" || rc=$?
  if [ "$rc" -ne 1 ]; then
    ok "Existing environment .venv uses Python $(py_version "$VPY") - keeping it."
    PY="$VPY"
  else
    warn "The existing .venv is broken or uses an unsupported Python. It will be rebuilt."
    rm -rf "$VENV"
  fi
fi

if [ -z "$PY" ]; then
  CANDIDATES=""
  if [ -n "${PYTHON:-}" ]; then
    rc=0; py_ok "$PYTHON" || rc=$?
    if [ "$rc" -eq 1 ]; then
      die "PYTHON=$PYTHON is not a working Python 3.10-3.13." "Point PYTHON at a python3.12 executable, or unset it."
    fi
    PY="$PYTHON"
    if [ "$rc" -eq 2 ]; then PY_WARN=1; fi
  fi
  if [ "$PLATFORM" = "mac" ]; then
    CANDIDATES="$CANDIDATES $(brew --prefix)/opt/python@3.12/bin/python3.12"
  fi
  CANDIDATES="$CANDIDATES python3.12 python3.11 python3.10 python3 python"
  for c in $CANDIDATES; do
    if [ -n "$PY" ]; then break; fi
    if [ -x "$c" ] || have "$c"; then
      rc=0; py_ok "$c" || rc=$?
      if [ "$rc" -eq 0 ]; then PY="$(command -v "$c" || echo "$c")"; break; fi
    fi
  done
  if [ -z "$PY" ]; then
    for c in python3.13 python3; do
      if have "$c"; then
        rc=0; py_ok "$c" || rc=$?
        if [ "$rc" -eq 2 ]; then PY="$(command -v "$c")"; PY_WARN=1; break; fi
      fi
    done
  fi
  if [ -z "$PY" ]; then
    die "No Python 3.10, 3.11 or 3.12 was found (your system Python may be too new or too old)." \
      "Easiest: install uv (curl -LsSf https://astral.sh/uv/install.sh | sh), run: uv python install 3.12" \
      "then run: PYTHON=\"\$(uv python find 3.12)\" ./install.sh" \
      "Or install python3.12 with your package manager and run ./install.sh again."
  fi
  if [ "$PY_WARN" = 1 ]; then
    warn "Using Python 3.13. It should work, but 3.12 is the tested version; if a package fails to install, use 3.12."
  fi
  ok "Using $PY (Python $(py_version "$PY"))"
fi

# ------------------------------------------------------------------ 3. venv
step "Preparing the private Python environment (.venv)"
if [ ! -x "$VPY" ]; then
  if ! "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; then
    v="$(py_version "$PY")"
    die "Python's venv module is missing." \
      "Debian/Ubuntu: sudo apt install python3-venv python${v}-venv" \
      "Then run ./install.sh again."
  fi
  "$PY" -m venv "$VENV" || die "Could not create the .venv folder." \
    "Make sure this folder is writable and has free space, then try again."
  ok "Created .venv"
else
  ok ".venv already exists"
fi
"$VPY" -m pip install --upgrade pip --disable-pip-version-check --quiet \
  || die "Could not update pip." "Check your internet connection (and proxy), then run the installer again."
ok "pip is up to date"

# ------------------------------------------------------------------ 4. GPU + install type
step "Checking your graphics card"
HAS_NVIDIA=0
if [ "$PLATFORM" = "linux" ] && have nvidia-smi; then
  if GPU="$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null)" && [ -n "$GPU" ]; then
    HAS_NVIDIA=1
    while IFS= read -r g; do ok "NVIDIA GPU: $g"; done <<EOF_GPU
$GPU
EOF_GPU
  fi
fi
if [ "$HAS_NVIDIA" = 0 ]; then
  if [ "$PLATFORM" = "mac" ]; then
    info "macOS: transcription runs on the CPU; translation with Ollama uses the Apple GPU."
  else
    info "No NVIDIA GPU found (or its driver is not installed). Lisan will use the CPU for transcription."
  fi
fi

if [ -z "$MODE" ]; then
  if [ "$HAS_NVIDIA" = 1 ]; then DEF="1"; else DEF="2"; fi
  # On a re-run, default to the type chosen last time.
  if [ -f "$MARKER" ]; then
    if grep -q '^type=full' "$MARKER"; then DEF="1"; elif grep -q '^type=light' "$MARKER"; then DEF="2"; fi
  fi
  echo ""
  printf '    %sWhich kind of install do you want?%s\n' "$C_B" "$C_0"
  echo "      [1] Full  - recommended for NVIDIA GPU users. Local transcription AND local"
  echo "                  translation models (Hugging Face, NLLB) with PyTorch. Download: about 4-5 GB."
  echo "      [2] Light - local transcription, translation through Ollama or a cloud API."
  echo "                  No PyTorch, much smaller download (about 0.3-1.5 GB)."
  if [ "$ASSUME_YES" = 1 ]; then
    CHOICE="$DEF"
  else
    while true; do
      printf '    ?   Type 1 or 2 and press Enter (Enter = %s): ' "$DEF"
      read -r CHOICE || CHOICE=""
      if [ -z "$CHOICE" ]; then CHOICE="$DEF"; fi
      case "$CHOICE" in 1|2) break ;; *) echo "        Please type 1 or 2." ;; esac
    done
  fi
  if [ "$CHOICE" = "1" ]; then MODE="full"; else MODE="light"; fi
fi
ok "Install type: $MODE"

# ------------------------------------------------------------------ 5. Python packages
step "Installing Lisan's Python packages (this can take a while the first time)"
TORCH_INDEX=""
if [ "$MODE" = "full" ]; then
  if [ "$PLATFORM" = "linux" ]; then
    if [ "$HAS_NVIDIA" = 1 ]; then TORCH_INDEX="$TORCH_CUDA"; else TORCH_INDEX="$TORCH_CPU"; fi
  fi
  FORCE_TORCH=0
  TORCH_OK=0
  if TORCH_CUDA_VER="$("$VPY" -c 'import torch; print(torch.version.cuda)' 2>/dev/null)"; then
    TORCH_OK=1
    if [ "$HAS_NVIDIA" = 1 ] && [ "$TORCH_CUDA_VER" = "None" ]; then
      warn "PyTorch is installed without GPU support; replacing it with the CUDA build."
      FORCE_TORCH=1
    else
      ok "PyTorch is already installed"
    fi
  fi
  if [ "$TORCH_OK" = 0 ] || [ "$FORCE_TORCH" = 1 ]; then
    if [ "$HAS_NVIDIA" = 1 ]; then info "Downloading PyTorch with CUDA 12.8 (about 3 GB)...";
    elif [ "$PLATFORM" = "mac" ]; then info "Downloading PyTorch with Apple GPU (MPS) support...";
    else info "Downloading PyTorch for CPU (about 200 MB)..."; fi
    TORCH_ARGS="torch"
    if [ -n "$TORCH_INDEX" ]; then TORCH_ARGS="torch --index-url $TORCH_INDEX"; fi
    if [ "$FORCE_TORCH" = 1 ]; then TORCH_ARGS="--upgrade --force-reinstall $TORCH_ARGS"; fi
    # shellcheck disable=SC2086
    "$VPY" -m pip install $TORCH_ARGS || die "PyTorch could not be installed." \
      "Check your internet connection and free disk space (about 10 GB), then try again." \
      "Or choose the Light install (./install.sh --light), which does not need PyTorch."
    ok "PyTorch installed"
  fi
  # bitsandbytes is skipped on macOS by an environment marker inside requirements-full.txt.
  "$VPY" -m pip install -r "$ROOT/requirements-full.txt" || die "Some packages could not be installed (see above)." \
    "Check your internet connection, then run the installer again."
else
  if [ "$HAS_NVIDIA" = 1 ]; then
    info "Adding the NVIDIA cuBLAS and cuDNN 9 libraries for GPU transcription (about 1 GB)..."
    "$VPY" -m pip install -r "$ROOT/requirements.txt" nvidia-cublas-cu12 'nvidia-cudnn-cu12==9.*' \
      || die "Some packages could not be installed (see above)." "Check your internet connection, then try again."
  else
    "$VPY" -m pip install -r "$ROOT/requirements.txt" \
      || die "Some packages could not be installed (see above)." "Check your internet connection, then try again."
  fi
fi
"$VPY" -m pip install --no-deps --quiet -e "$ROOT" || warn "Could not register the lisan-cli command (run.sh still works)."
{
  echo "type=$MODE"
  echo "nvidia=$HAS_NVIDIA"
  if [ -n "$TORCH_INDEX" ]; then echo "torch_index=$TORCH_INDEX"; fi
  if [ "$MODE" = "light" ] && [ "$HAS_NVIDIA" = 1 ]; then echo "cuda_libs=1"; fi
} > "$MARKER"
ok "Python packages installed"

# ------------------------------------------------------------------ 6. ffmpeg
step "Checking ffmpeg (needed to read and write video)"
MAC_FF=""
for d in /opt/homebrew/opt/ffmpeg-full/bin /usr/local/opt/ffmpeg-full/bin; do
  if [ -x "$d/ffmpeg" ]; then MAC_FF="$d"; break; fi
done
if [ -n "$MAC_FF" ]; then
  ok "ffmpeg found: $MAC_FF/ffmpeg (Homebrew ffmpeg-full)"
elif have ffmpeg && have ffprobe; then
  ok "ffmpeg found: $(command -v ffmpeg)"
elif [ -x "$ROOT/tools/ffmpeg/bin/ffmpeg" ] && [ -x "$ROOT/tools/ffmpeg/bin/ffprobe" ]; then
  ok "ffmpeg found in tools/ffmpeg/bin"
else
  warn "ffmpeg is missing. Linux: install the 'ffmpeg' package. macOS: brew install ffmpeg-full"
fi

# ------------------------------------------------------------------ 7. Ollama (optional)
step "Ollama (free app that runs translation models on your computer)"
ollama_up() { curl -fsS -m 3 http://localhost:11434/api/version >/dev/null 2>&1; }
if [ "$MODE" = "light" ]; then OLL_DEF="Y"; else OLL_DEF="N"; fi

if ! have ollama; then
  if ask_yn "Install Ollama now (about 1 GB)?" "$OLL_DEF"; then
    if [ "$PLATFORM" = "linux" ]; then
      have curl || die "curl is needed to install Ollama." "Install curl with your package manager and try again."
      info "Running the official Ollama installer (https://ollama.com/install.sh); it may ask for your password."
      curl -fsSL https://ollama.com/install.sh | sh || warn "The Ollama installer reported a problem."
    else
      brew install --cask ollama || brew install ollama || warn "Homebrew could not install Ollama."
    fi
    if have ollama; then ok "Ollama installed"; else warn "Ollama is not available. Get it from https://ollama.com/download"; fi
  else
    info "Skipped. You can install it later from https://ollama.com/download"
  fi
else
  ok "Ollama is already installed"
fi

if have ollama; then
  if ! ollama_up; then
    info "Starting Ollama..."
    if [ "$PLATFORM" = "mac" ] && open -a Ollama >/dev/null 2>&1; then
      :
    elif [ "$PLATFORM" = "linux" ] && have systemctl && systemctl list-unit-files ollama.service >/dev/null 2>&1 \
        && $SUDO systemctl start ollama >/dev/null 2>&1; then
      :
    else
      nohup ollama serve >"${TMPDIR:-/tmp}/lisan-ollama.log" 2>&1 &
    fi
    for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
      if ollama_up; then break; fi
      sleep 1
    done
  fi
  if ollama_up; then
    MODELS="$(ollama list 2>/dev/null || true)"
    case "$MODELS" in
      *"$OLLAMA_MODEL "*) ok "Translation model $OLLAMA_MODEL is already downloaded" ;;
      *)
        if ask_yn "Download the recommended translation model $OLLAMA_MODEL now (about 5.2 GB)?" Y; then
          if ollama pull "$OLLAMA_MODEL"; then ok "Downloaded $OLLAMA_MODEL"
          else warn "Download failed. Later, run: ollama pull $OLLAMA_MODEL"; fi
        else
          info "Skipped. Later, run: ollama pull $OLLAMA_MODEL"
        fi ;;
    esac
  else
    warn "Ollama is installed but not running. Start it, then run: ollama pull $OLLAMA_MODEL"
  fi
fi

# ------------------------------------------------------------------ 8. launchers
step "Creating a launcher"
chmod +x "$ROOT"/*.sh "$ROOT"/*.command 2>/dev/null || true
if [ "$PLATFORM" = "linux" ]; then
  APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$APPS"
  ICON="$ROOT/assets/lisan_256.png"
  [ -f "$ICON" ] || ICON="$ROOT/assets/lisan.png"
  cat > "$APPS/lisan.desktop" <<EOF_DESKTOP
[Desktop Entry]
Type=Application
Version=1.0
Name=Lisan
GenericName=Subtitle generator
Comment=AI subtitles and translation for your videos
Exec="$ROOT/run.sh"
Path=$ROOT
Icon=$ICON
Terminal=false
Categories=AudioVideo;Video;
Keywords=subtitles;captions;translation;whisper;srt;
EOF_DESKTOP
  chmod +x "$APPS/lisan.desktop"
  if have update-desktop-database; then update-desktop-database "$APPS" >/dev/null 2>&1 || true; fi
  ok "Added 'Lisan' to your applications menu ($APPS/lisan.desktop)"
else
  # Files from a downloaded ZIP are quarantined by macOS; clear that for our own launchers.
  xattr -d com.apple.quarantine "$ROOT"/*.command "$ROOT"/*.sh >/dev/null 2>&1 || true
  ok "Double-click run.command in the Lisan folder to start (you can drag it to the Dock)."
fi

# ------------------------------------------------------------------ 9. system check
step "Checking that everything works"
"$VPY" -m lisan cli --check || warn "The system check reported a problem (see above). See docs/TROUBLESHOOTING.md."

printf '\n  %s==============================================%s\n' "$C_OK" "$C_0"
printf '  %s Lisan is installed.%s\n' "$C_OK" "$C_0"
if [ "$PLATFORM" = "linux" ]; then
  printf '  %s Start it from your applications menu, or run ./run.sh%s\n' "$C_OK" "$C_0"
else
  printf '  %s Start it by double-clicking run.command (or ./run.sh)%s\n' "$C_OK" "$C_0"
fi
printf '  %s Your first video: QUICKSTART.md%s\n' "$C_OK" "$C_0"
printf '  %s==============================================%s\n' "$C_OK" "$C_0"
if [ -n "$WARNINGS" ]; then
  printf '\n   %sThings to look at:%s\n%s' "$C_WARN" "$C_0" "$WARNINGS"
fi
exit 0
