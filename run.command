#!/bin/bash
# macOS: double-click to start Lisan. Keep the Terminal window open while Lisan is running;
# any error messages appear there.
cd "$(dirname "$0")" || exit 1
echo "Starting Lisan... (keep this window open while you use it)"
bash ./run.sh "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo ""
  echo "Lisan stopped with an error (code $status). See docs/TROUBLESHOOTING.md."
  read -r -p "Press Enter to close this window..." _ || true
fi
exit "$status"
