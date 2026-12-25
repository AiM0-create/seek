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
# The feature phases run on X11 (XWayland): screenshots can fall back to
# `import`. Frame and launch timing run on native Wayland, as Seek does on a
# GNOME session.
if [ -z "${WAYLAND_DISPLAY:-}" ]; then
  echo "FAIL frame and launch timing need a Wayland session (WAYLAND_DISPLAY is unset)"
  exit 1
fi
unset GDK_BACKEND SEEK_REDUCE_MOTION SEEK_LIGHT_MOTION SEEK_LAUNCH_PROBE

# A free 4-digit port: the GTK 3 session's state blobs carry the port in place.
PORT=$(python3 -c '
import socket
for port in [8765, *range(8700, 9000)]:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
    except OSError:
        continue
    print(port)
    break')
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

phase() {  # phase NAME TIMEOUT BACKEND -- runs drive.py NAME on $PROFILE
  local name=$1 limit=$2 backend=$3
  echo "== $name ($backend)"
  GDK_BACKEND="$backend" SEEK_PROFILE="$PROFILE" timeout "$limit" python3 "$HERE/drive.py" "$name" "$PORT" \
    2> "$LOG/$name.err" | tee "$LOG/$name.out" | grep -vE '^SHOT '
  local code=${PIPESTATUS[0]}  # drive.py's own exit code, not the pipe's last command
  grep -q ' passed$' "$LOG/$name.out" || echo "FAIL $name phase did not finish" | tee -a "$LOG/$name.out"
  # A failed check exits 1 (and is listed already); anything else is a crash,
  # a kill or the timeout, even after the summary was printed.
  if [ "$code" -ne 0 ] && [ "$code" -ne 1 ]; then
    echo "FAIL $name phase exited with code $code" | tee -a "$LOG/$name.out"
  elif [ "$code" -eq 1 ] && ! grep -q '^FAIL ' "$LOG/$name.out"; then
    echo "FAIL $name phase exited with code 1 and no failed check" | tee -a "$LOG/$name.out"
  fi
}

echo "== unit"
(cd "$REPO" && GDK_BACKEND=x11 python3 -m unittest discover -s tests/unit -t .) > "$LOG/unit.txt" 2>&1
UNIT=$?
RAN=$(grep -oE '^Ran [0-9]+ tests' "$LOG/unit.txt")
if [ $UNIT -eq 0 ]; then echo "PASS unit tests  [$RAN, OK]"; else
  tail -30 "$LOG/unit.txt"; echo "FAIL unit tests  [$RAN]"; fi | tee "$LOG/unit.out"

if command -v gtk4-broadwayd >/dev/null; then
  python3 "$HERE/pointer.py" 2> "$LOG/pointer.err" | tee "$LOG/pointer.out"; fi

# first: a fresh profile (filter lists from the cache, or downloaded: up to 240 s)
new_profile
phase first 900 x11
if [ ! -d "$CACHE" ] && [ -f "$PROFILE/data/adblock/updated" ]; then
  mkdir -p "$CACHE"
  (cd "$PROFILE/data/adblock" && cp -r lists compiled updated pages "$CACHE"/ 2>/dev/null)
  echo "  (filter lists cached in tests/.cache/)"
fi
# restore: the same profile, relaunched
phase restore 120 x11
# gtk3: a session.json written by the GTK 3 build
new_profile
python3 "$HERE/drive.py" session "$PORT" "$PROFILE/data/session.json"
phase gtk3 120 x11
new_profile
phase pages 120 x11
new_profile
phase field 120 x11
new_profile
phase tabs 120 x11
new_profile
phase touches 60 x11
new_profile
phase dark 90 x11
new_profile
phase passwords 120 x11
new_profile
phase sync 120 x11
new_profile
phase spaces 90 x11
new_profile
phase groups 90 x11
new_profile
phase strip 120 x11
phase marks 90 x11
new_profile
phase models 90 x11
new_profile
phase boards 90 x11
new_profile
phase folders 90 x11
phase glass 60 x11
new_profile
phase weigh 90 x11
new_profile
phase scripts 90 x11
new_profile
phase reader 90 x11
new_profile
phase guard 90 x11
phase asleep 90 x11
new_profile
phase signins 90 x11
phase signins2 90 x11
# memory: at rest, after new filter lists (downloaded), and when it runs short
new_profile
phase memory 240 wayland
new_profile
phase frames 180 wayland
echo "== launch (wayland)"
sleep 3  # let the last phase's web processes go before timing a cold start
GDK_BACKEND=wayland python3 "$HERE/drive.py" launch "$PORT" | tee "$LOG/launch.out"
code=${PIPESTATUS[0]}
if [ "$code" -ne 0 ] && ! grep -q '^FAIL ' "$LOG/launch.out"; then
  echo "FAIL launch phase exited with code $code" | tee -a "$LOG/launch.out"; fi
echo "== stderr"
python3 "$HERE/drive.py" stderr "$LOG"/*.err | tee "$LOG/stderr.out"

PASSED=$(cat "$LOG"/*.out | grep -c '^PASS ')
FAILED=$(cat "$LOG"/*.out | grep -c '^FAIL ')
echo
echo "== $PASSED/$((PASSED + FAILED)) passed  (logs in $LOG)"
[ "$FAILED" -eq 0 ] && [ "$PASSED" -gt 0 ]
