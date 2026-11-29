#!/usr/bin/env bash
# Drives a real Seek window through every feature, twice: a first run, then a
# relaunch that checks the session came back. Uses a throwaway profile, never
# yours. Opens a window on your screen for a minute or two (X11/XWayland).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
PORT=${PORT:-8765}
PROFILE="$(mktemp -d)"
python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$HERE/site" >/dev/null 2>&1 &
SERVER=$!
trap 'kill $SERVER; rm -rf "$PROFILE"' EXIT
sleep 0.5
export SEEK_PROFILE="$PROFILE" GDK_BACKEND=x11
python3 "$HERE/drive.py" first "$PORT" 2>&1 | grep -E 'PASS|FAIL|passed|Traceback'
python3 "$HERE/drive.py" restore "$PORT" 2>&1 | grep -E 'PASS|FAIL|passed|Traceback'
