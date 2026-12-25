"""The pointer crossing the tab rows, their icons above all, as fast as it can
come: nothing may be taken out of the window from under it.

usage: pointer.py      on a screen of its own nobody sees (gtk4-broadwayd)
"""
import base64
import collections
import os
import random
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
SCREEN = 47
MOVES = 400


def rows():
    """The column alone, with six tabs, and the pointer's way over it."""
    sys.path.insert(0, os.path.dirname(HERE))
    from seek import column
    from gi.repository import GLib, Gtk

    tabs = [SimpleNamespace(pinned=False, group=None, asleep=False, favicon=None, view=None, pair=None, title=f"Tab {i}",
                            display_title=f"Tab {i}", url=f"https://site{i}.example/", window=None) for i in range(6)]

    class Tab(SimpleNamespace):
        __hash__ = object.__hash__

    tabs = [Tab(**vars(t)) for t in tabs]
    win = Gtk.Window(default_width=600, default_height=700)
    col = column.Column(collections.defaultdict(bool, sidebar_width=232, tabs_side="left"))
    win.set_child(col)
    seen = []
    col._over = lambda tab, was=col._over: (seen.append(tab), was(tab))[1]
    win.present()
    col.set_tabs(tabs, tabs[0])

    def go():
        spots, (dx, dy) = [], win.get_surface_transform()
        for t in tabs:
            row = col._slots[t].row
            for part in (row.icon_slot.get_first_child(), row.title):
                ok, b = part.compute_bounds(win)
                spots.append((int(dx + b.get_x() + b.get_width() / 2), int(dy + b.get_y() + b.get_height() / 2)))
        spots.append((500, 600))
        threading.Thread(target=move, args=(spots, lambda: GLib.idle_add(loop.quit)), daemon=True).start()

    loop = GLib.MainLoop()
    GLib.timeout_add(1500, go)
    loop.run()
    print(f"{len(seen)} crossings", flush=True)
    return 0 if len(seen) > 10 else 1


def move(spots, done):
    s = socket.create_connection(("127.0.0.1", 8080 + SCREEN))
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET /socket HTTP/1.1\r\nHost: 127.0.0.1:{8080 + SCREEN}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Origin: http://127.0.0.1:{8080 + SCREEN}\r\nSec-WebSocket-Key: {key}\r\n"
               "Sec-WebSocket-Protocol: broadway\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
    threading.Thread(target=lambda: all(iter(lambda: s.recv(65536), b"")), daemon=True).start()
    time.sleep(0.5)
    rnd, start = random.Random(1), time.monotonic()

    def send(kind, x, y, *more):
        for surface in (1, 2):
            body = struct.pack(">10i" + "i" * len(more), kind, 0, int((time.monotonic() - start) * 1000) + 1,
                               surface, surface, x, y, x, y, 0, *more)
            mask = os.urandom(4)
            s.sendall(bytes((0x82, 0x80 | len(body))) + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(body)))

    send(0, *spots[-1], 0)
    for _ in range(MOVES):
        send(2, *rnd.choice(spots))
        time.sleep(0.03)
    time.sleep(0.5)
    done()


def main():
    if "rows" in sys.argv:
        sys.exit(rows())
    server = subprocess.Popen(["gtk4-broadwayd", "--address", "127.0.0.1", f":{SCREEN}"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        env = dict(os.environ, GDK_BACKEND="broadway", BROADWAY_DISPLAY=f":{SCREEN}", GTK_A11Y="none",
                   SEEK_PROFILE=tempfile.mkdtemp(), PYTHONFAULTHANDLER="1")
        code = subprocess.run([sys.executable, __file__, "rows"], env=env, timeout=120).returncode
    finally:
        server.terminate()
    print("PASS the pointer over the tabs" if code == 0 else f"FAIL the pointer over the tabs  [exit {code}]")
    return 1 if code else 0


if __name__ == "__main__":
    sys.exit(main())
