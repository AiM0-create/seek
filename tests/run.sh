#!/usr/bin/env bash
# The whole suite: unit tests, then a real Seek window driven through every
# feature (first run, a relaunch, a GTK 3 session), frame timing, launch time
# and the GUI runs' stderr. Uses throwaway profiles, never yours. Opens windows
# on your screen for a few minutes (X11/XWayland).
#
# The first run downloads Brave's filter lists (about 2 minutes); they are
# kept in tests/.cache/ and copied into each throwaway profile after that.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
if [ -z "${GI_TYPELIB_PATH:-}" ] && [ -d "$REPO/.dev-typelibs" ]; then
  export GI_TYPELIB_PATH="$REPO/.dev-typelibs"
fi
export GDK_BACKEND=x11
unset SEEK_REDUCE_MOTION SEEK_LIGHT_MOTION SEEK_LAUNCH_PROBE

PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
LOG="$(mktemp -d -t seek-tests-XXXX)"
export SEEK_TEST_LOG="$LOG"
CACHE="$HERE/.cache/adblock"
PROFILES=()
python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$HERE/site" >/dev/null 2>&1 &
SERVER=$!
cleanup() { kill "$SERVER" 2>/dev/null; for p in "${PROFILES[@]}"; do rm -rf "$p"; done; }
trap cleanup EXIT
sleep 0.5

new_profile() {  # a throwaway profile, with the cached filter lists if there are any
  local p
  p="$(mktemp -d -t seek-profile-XXXX)"
  mkdir -p "$p/data"
  [ -d "$CACHE" ] && cp -r "$CACHE" "$p/data/adblock"
  PROFILES+=("$p")
  PROFILE="$p"
}

phase() {  # phase NAME TIMEOUT -- runs drive.py NAME on $PROFILE
  local name=$1 limit=$2
  echo "== $name"
  SEEK_PROFILE="$PROFILE" timeout "$limit" python3 "$HERE/drive.py" "$name" "$PORT" \
    2> "$LOG/$name.err" | tee "$LOG/$name.out" | grep -vE '^SHOT '
  grep -q ' passed$' "$LOG/$name.out" || echo "FAIL $name phase did not finish" | tee -a "$LOG/$name.out"
}

echo "== unit"
(cd "$REPO" && python3 -m unittest discover -s tests/unit -t .) > "$LOG/unit.txt" 2>&1
UNIT=$?
RAN=$(grep -oE '^Ran [0-9]+ tests' "$LOG/unit.txt")
if [ $UNIT -eq 0 ]; then echo "PASS unit tests  [$RAN, OK]"; else
  tail -30 "$LOG/unit.txt"; echo "FAIL unit tests  [$RAN]"; fi | tee "$LOG/unit.out"

# first: a fresh profile (filter lists from the cache, or downloaded: up to 240 s)
new_profile
phase first 900
if [ ! -d "$CACHE" ] && [ -f "$PROFILE/data/adblock/updated" ]; then
  mkdir -p "$CACHE"
  (cd "$PROFILE/data/adblock" && cp -r lists compiled updated rules-*.json "$CACHE"/ 2>/dev/null)
  echo "  (filter lists cached in tests/.cache/)"
fi
# restore: the same profile, relaunched
phase restore 120
# gtk3: a session.json written by the GTK 3 build
new_profile
sed "s/127\.0\.0\.1:8765/127.0.0.1:$PORT/g" "$HERE/site/gtk3-session.json" > "$PROFILE/data/session.json"
phase gtk3 120
new_profile
phase frames 180
echo "== launch"
sleep 3  # let the last phase's web processes go before timing a cold start
python3 "$HERE/drive.py" launch "$PORT" | tee "$LOG/launch.out"
echo "== stderr"
python3 "$HERE/drive.py" stderr "$LOG"/*.err | tee "$LOG/stderr.out"

PASSED=$(cat "$LOG"/*.out | grep -c '^PASS ')
FAILED=$(cat "$LOG"/*.out | grep -c '^FAIL ')
echo
echo "== $PASSED/$((PASSED + FAILED)) passed  (logs in $LOG)"
[ "$FAILED" -eq 0 ] && [ "$PASSED" -gt 0 ]
