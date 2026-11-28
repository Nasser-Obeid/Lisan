#!/bin/bash
# macOS: double-click to install Lisan. Runs install.sh in this folder.
cd "$(dirname "$0")" || exit 1
bash ./install.sh "$@"
status=$?
echo ""
read -r -p "Press Enter to close this window..." _ || true
exit "$status"
