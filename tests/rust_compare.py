"""The two Seeks side by side: how soon a window is there, what Seek itself holds in
memory and how much of the processor it took. Each starts on a copy of the same
profile, on a screen of its own, in turn.

    python3 tests/rust_compare.py [runs] [folder of the Python Seek]"""
import base64
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 5
PYTHON = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else HERE.parents[1] / "linux-python"
SCREEN = 46
KINDS = {"Python": (["python3", "-P", "-m", "seek"], {"PYTHONPATH": str(PYTHON)}), "Rust": ([str(HERE.parent / "rust/target/release/seek")], {})}


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def screen_drawn():
    """An event set once the screen has been given a first picture."""
    port, drawn = 8080 + SCREEN, threading.Event()
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall((f"GET /socket HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nOrigin: http://127.0.0.1:{port}\r\n"
               f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Protocol: broadway\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    s.recv(65536)

    def read():
        n = 0
        while n < 2000 and (more := s.recv(65536)):
            n += len(more)
        drawn.at = time.monotonic()
        drawn.set()

    threading.Thread(target=read, daemon=True).start()
    return drawn


def pss(pid):
    return int(next(x for x in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines() if x.startswith("Pss:")).split()[1]) / 1024


def spent(pid):
    f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


def family(pid):
    all_, more = [], [pid]
    while more:
        p = more.pop()
        all_.append(p)
        more += [int(x) for t in Path(f"/proc/{p}/task").iterdir() for x in (t / "children").read_text().split()]
    return all_


def run(kind, tabs, base):
    words, env = KINDS[kind]
    home = Path(tempfile.mkdtemp(prefix="seek-compare-"))
    for name in ("data", "config"):
        (home / name).mkdir()
    pages = [{"url": f"{base}/article.html?{i}", "title": f"Tab {i}", "pinned": False, "home": None, "state": None} for i in range(tabs)]
    (home / "data/session.json").write_text(json.dumps({"version": 1, "windows": [{"tabs": pages, "active": 0, "sidebar": True, "size": [1280, 820], "folded": False}]}))
    (home / "config/settings.json").write_text(json.dumps({"block_ads": True, "seen_version": "9"}))
    shutil.copytree(HERE / ".cache/adblock", home / "data/adblock")
    f = home / "data/adblock/updated"
    f.write_text(" ".join([str(time.time()), *f.read_text().split()[1:]]))
    screen = subprocess.Popen(["gtk4-broadwayd", "--address", "127.0.0.1", f":{SCREEN}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.6)
    drawn = screen_drawn()
    env = dict(os.environ, GDK_BACKEND="broadway", BROADWAY_DISPLAY=f":{SCREEN}", GTK_A11Y="none", SEEK_PROFILE=str(home), SEEK_NO_WELCOME="1",
               SECRET_BACKEND="file", SECRET_FILE_TEST_PATH=str(home / "keys"), SECRET_FILE_TEST_PASSWORD="test", XDG_CONFIG_HOME=str(home / "xdg"),
               DBUS_SESSION_BUS_ADDRESS="disabled:", **env)
    at = time.monotonic()
    app = subprocess.Popen(words, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ok = drawn.wait(20)
    time.sleep(25)
    said = {"window": drawn.at - at if ok else None, "own": pss(app.pid), "all": sum(pss(p) for p in family(app.pid)), "cpu": spent(app.pid)}
    app.terminate()
    try:
        app.wait(8)
    except subprocess.TimeoutExpired:
        app.kill()
    screen.terminate()
    screen.wait()
    shutil.rmtree(home, ignore_errors=True)
    return said


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(HERE / "site")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    for tabs in (1, 100):
        got = {k: [] for k in KINDS}
        for _ in range(RUNS):
            for kind in KINDS:
                got[kind].append(run(kind, tabs, base))
        print(f"{tabs} tab{'s' * (tabs > 1)}, {RUNS} runs, the middle one:")
        for kind, all_ in got.items():
            m = {k: statistics.median(x[k] for x in all_) for k in all_[0]}
            print(f"  {kind:7} window after {m['window'] * 1000:4.0f} ms · Seek itself {m['own']:4.0f} MB · with its pages {m['all']:4.0f} MB · processor {m['cpu']:.2f} s", flush=True)


main()
