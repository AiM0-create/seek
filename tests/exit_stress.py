"""Exit stress check: a Seek process that exits early exits cleanly.

seek/early.py starts a Vulkan warm-up thread; a process may exit while it
runs. Each run has a 20 s timeout (HANG); any exit code but 0, or a glibc
message on stderr, is a failure. Native Wayland; needs the test site served
for forward.

usage: exit_stress.py bare|real N      -- start the thread, exit at once / after importing seek.app
       exit_stress.py forward N PORT   -- second seek-browser forwarding a link to a running Seek
"""
import os, re, subprocess, sys, tempfile, time, statistics
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLIBC = re.compile(r"double free|free\(\)|corrupt|malloc|Aborted|Segmentation|core dumped", re.I)
mode, n = sys.argv[1], int(sys.argv[2])
env = dict(os.environ, GDK_BACKEND="wayland")
if not env.get("GI_TYPELIB_PATH") and os.path.isdir(REPO + "/.dev-typelibs"):
    env["GI_TYPELIB_PATH"] = REPO + "/.dev-typelibs"
codes, times, bad = [], [], []
code = {
    "bare": "import sys; sys.path.insert(0, %r); from seek import early; early.start()" % REPO,
    "real": "import sys; sys.path.insert(0, %r); from seek import early; early.start(); import seek.app" % REPO,
}

def run(cmd, env, timeout=20):
    t = time.monotonic()
    try:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout, cwd="/")
        rc, err = p.returncode, p.stderr
    except subprocess.TimeoutExpired as e:
        rc, err = "HANG", (e.stderr or b"").decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
    return rc, time.monotonic() - t, err

if mode in ("bare", "real"):
    for i in range(n):
        env["SEEK_PROFILE"] = tempfile.mkdtemp()
        rc, dt, err = run([sys.executable, "-c", code[mode]], env)
        codes.append(rc); times.append(dt)
        if GLIBC.search(err): bad.append((i, err.strip()[-200:]))
else:
    port = sys.argv[3]
    prof = tempfile.mkdtemp()
    penv = dict(env, SEEK_PROFILE=prof, SEEK_OPEN_PROBE="1",
                PYTHONPATH=os.path.join(REPO, "tests", "launch"))
    primary = subprocess.Popen([REPO + "/seek-browser"], env=penv, cwd="/", stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
    time.sleep(3)
    import fcntl
    fcntl.fcntl(primary.stdout, fcntl.F_SETFL, os.O_NONBLOCK)
    after = []
    for i in range(n):
        senv = dict(env, SEEK_PROFILE=prof)
        rc, dt, err = run([REPO + "/seek-browser", f"http://127.0.0.1:{port}/page2.html?fwd{i}"], senv)
        end = time.monotonic()
        time.sleep(0.3)
        opened = None
        try:
            for line in (primary.stdout.read() or "").splitlines():
                if line.startswith("SEEK_OPENED "):
                    opened = float(line.split()[1])
        except (TypeError, OSError):
            pass
        codes.append(rc); times.append(dt)
        after.append(None if opened is None else end - opened)
        if GLIBC.search(err): bad.append((i, err.strip()[-200:]))
    primary.terminate()
    try: primary.wait(10)
    except subprocess.TimeoutExpired: primary.kill()
    print("  exit after the forward reached Seek (s):", [None if a is None else round(a, 3) for a in after])
print(f"{mode}: {n} runs; exit codes {codes}")
print(f"  wall time per run (s): min {min(times):.3f}, median {statistics.median(times):.3f}, max {max(times):.3f}")
print(f"  glibc/crash messages: {bad or 'none'}")
ok = all(c == 0 for c in codes) and not bad
print("  RESULT", "OK" if ok else "BAD")
sys.exit(0 if ok else 1)
