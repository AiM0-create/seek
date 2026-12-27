"""A Rust Seek on a screen of its own nobody sees, and what the tests do with it.

It is built with `cargo build --release --features drive --target-dir target/drive`;
rust/app/src/drive.rs answers. The pointer and the keyboard are the screen's own.
"""
import base64
import contextlib
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SEEK = os.path.join(HERE, "..", "rust", "target", "drive", "release", "seek")
SHOTS = os.path.join(HERE, "shots", "rust")
CACHE = os.path.join(HERE, ".cache", "adblock")
SCREEN = 49
C, S, A = 4, 1, 8  # Ctrl, Shift, Alt
KEYS = {"Return": 0xFF0D, "Escape": 0xFF1B, "BackSpace": 0xFF08, "Tab": 0xFF09, "Down": 0xFF54, "Up": 0xFF52,
        "Left": 0xFF51, "Right": 0xFF53, "Control_L": 0xFFE3, "Delete": 0xFFFF}


KINDS = ("GtkButton", "GtkToggleButton", "GtkMenuButton", "GtkCheckButton", "GtkSwitch")


class Bag(dict):
    __getattr__ = dict.get


class Pointer:
    """The mouse and the keys, as the screen's own viewer sends them."""

    def __init__(self, screen):
        port = 8080 + screen
        self.s = socket.create_connection(("127.0.0.1", port))
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /socket HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Origin: http://127.0.0.1:{port}\r\nSec-WebSocket-Key: {key}\r\n"
                        "Sec-WebSocket-Protocol: broadway\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        threading.Thread(target=self._drain, daemon=True).start()
        self.start, self.at, self.surface = time.monotonic(), (0, 0), 1
        time.sleep(0.3)

    def _drain(self):
        """What the screen shows isn't looked at, but it waits to be told that it came."""
        had = b""
        with contextlib.suppress(OSError):
            while more := self.s.recv(65536):
                had += more
                had = had[had.index(b"\r\n\r\n") + 4:] if had.startswith(b"HTTP") and b"\r\n\r\n" in had else had
                while len(had) > 1 and not had.startswith(b"HTTP"):
                    n, at = had[1] & 127, 2
                    if n > 125:
                        at = 4 if n == 126 else 10
                        n = int.from_bytes(had[2:at], "big")
                    if len(had) < at + n:
                        break
                    self._came(had[at:at + n])
                    had = had[at + n:]

    def _came(self, ops):
        if len(ops) >= 11 and ops[-11] == 16:  # "say when this is on screen", the last of what is sent at once
            self._send(14, *struct.unpack("<HI", ops[-6:]))

    def _send(self, kind, *rest):
        body = struct.pack(">3i" + "i" * len(rest), kind, 0, int((time.monotonic() - self.start) * 1000) + 1, *rest)
        mask = os.urandom(4)
        self.s.sendall(bytes((0x82, 0x80 | len(body))) + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(body)))

    def _mouse(self, kind, state, *more):
        x, y = map(int, self.at)
        self._send(kind, self.surface, self.surface, x, y, x, y, state, *more)

    def move(self, x, y, held=0):
        self.at = (x, y)
        self._mouse(2, held)

    def enter(self):
        self._mouse(0, 0, 0)

    def down(self, button=1):
        self._mouse(3, 0, button)

    def up(self, button=1):
        self._mouse(4, 128 << button, button)

    def key(self, name, mods=0):
        code = KEYS.get(name) or ord(name)
        self._send(7, code, mods)
        self._send(8, code, mods)


class Seek:
    def __init__(self, profile=None, env=None, files=None, lists=False, screen=SCREEN):
        self.profile = profile or tempfile.mkdtemp(prefix="seek-rust-")
        self.data, self.config = os.path.join(self.profile, "data"), os.path.join(self.profile, "config")
        os.makedirs(self.data, exist_ok=True)
        os.makedirs(self.config, exist_ok=True)
        for name, value in (files or {}).items():
            with open(os.path.join(self.profile, name), "w") as f:
                json.dump(value, f)
        if lists and os.path.isdir(CACHE) and not os.path.isdir(f"{self.data}/adblock"):
            shutil.copytree(CACHE, f"{self.data}/adblock")
            with open(f"{self.data}/adblock/updated", "r+") as f:  # just fetched: they stay as they are
                rest = f.read().split()[1:]
                f.seek(0)
                f.write(" ".join([str(time.time()), *rest]))
        self.screen, self.env = screen, env or {}
        self.log = open(os.path.join(self.profile, "err.log"), "a+")
        self.display = subprocess.Popen(["gtk4-broadwayd", "--address", "127.0.0.1", f":{screen}"],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.6)
        self.start()

    def start(self, *words):
        door = os.path.join(self.data, "drive.sock")
        with contextlib.suppress(OSError):
            os.unlink(door)
        env = dict(os.environ, GDK_BACKEND="broadway", BROADWAY_DISPLAY=f":{self.screen}", GTK_A11Y="none", SEEK_PROFILE=self.profile,
                   SEEK_NO_WELCOME="1", RUST_BACKTRACE="1", G_DEBUG="", SECRET_BACKEND="file",
                   SECRET_FILE_TEST_PATH=os.path.join(self.profile, "test.keyring"), SECRET_FILE_TEST_PASSWORD="test",
                   XDG_CONFIG_HOME=os.path.join(self.profile, "xdg"))
        env.update(self.env)
        self.app = subprocess.Popen([SEEK, *words], env=env, stdout=self.log, stderr=self.log)
        self.meet()

    def meet(self):
        door = os.path.join(self.data, "drive.sock")
        for _ in range(150):
            time.sleep(0.1)
            with contextlib.suppress(OSError):
                self.s = socket.socket(socket.AF_UNIX)
                self.s.connect(door)
                break
        self.f = self.s.makefile("rw")
        self.until(lambda: self.state().windows, 10)
        time.sleep(0.7)
        self.pointer = Pointer(self.screen)

    # -- asking ------------------------------------------------------------------

    def ask(self, do, **more):
        self.f.write(json.dumps({"do": do, **more}) + "\n")
        self.f.flush()
        line = self.f.readline()
        if not line:
            raise RuntimeError(f"Seek is gone (code {self.app.poll()}) at {do} {more}")
        said = json.loads(line, object_hook=Bag)
        if isinstance(said, dict) and "error" in said:
            raise RuntimeError(said["error"])
        return said

    def state(self):
        return self.ask("state")

    def win(self, n=0):
        return self.state().windows[n]

    def tab(self, which=None):
        """This tab, or the active one; None once closed."""
        for w in self.state().windows:
            for t in [*w.tabs, *([w.peek] if w.peek else [])]:
                if t.id == (w.active if which is None else which):
                    return t
        return None

    def tabs(self, n=0):
        return self.win(n).tabs

    def tree(self, of=None, win=0):
        return self.ask("tree", win=win, **({"id": of.id if isinstance(of, dict) else of} if of else {}))

    def find(self, text=None, css=None, type=None, tip=None, of=None, shown=True, win=0):  # noqa: A002
        """Everything like that, in the order it is in."""
        def like(x):
            return ((text is None or x.text == text) and (css is None or css in x.css) and (type is None or x.type == type)
                    and (tip is None or (x.tip or "").startswith(tip)) and (not shown or x.shown))
        return [x for x in self.tree(of, win) if like(x)]

    def one(self, *a, **k):
        all_ = self.find(*a, **k)
        if not all_:
            raise LookupError(f"nothing like {a} {k}")
        return all_[0]

    def texts(self, of=None, win=0):
        return [x.text for x in self.tree(of, win) if x.shown and x.text and x.type in ("GtkLabel", "GtkInscription")]

    def says(self, part, of=None, win=0):
        return any(part in t for t in self.texts(of, win))

    # -- doing ---------------------------------------------------------------------

    def press(self, what, n=1, button=1, win=0):
        """A widget, or the button that says so."""
        if isinstance(what, str):
            name = what
            what = self.until(lambda: self._button(name, win), 2)
            if not what:
                raise LookupError(f"no {name!r} to press; there is {self.texts(win=win)[-30:]}")
        self.ask("press", id=what.id, n=n, button=button)
        return what

    def _button(self, name, win):
        order = self.tree(win=win)
        said = [x for x in order if x.shown and name in (x.text, x.tip)]
        for x in reversed(said) if self.win(win).dialog else said:
            while x.type not in KINDS and x.up is not None:
                x = order[x.up]
            if x.type in KINDS:
                return x
        return said[0] if said else None

    def text(self, widget, value):
        self.ask("text", id=widget.id, value=value)

    def type(self, text):
        for c in text:
            self.pointer.key(c)
            time.sleep(0.02)

    def key(self, name, mods=0, win=0):
        return self.ask("key", key=name, mods=mods, win=win)

    def open(self, url, select=True, wait=True, win=0):
        t = self.ask("open", url=url, select=select, win=win)
        if wait:
            self.loaded(t)
        return t

    def page(self, name, win=0):
        self.ask("page", name=name, win=win)
        time.sleep(0.5)
        return self.tab(self.win(win).active)

    def js(self, tab, code, body=False, world=None):
        return self.ask("js", tab=tab, code=code, body=body, **({"world": world} if world else {})).value

    def set(self, key, value):
        self.ask("set", key=key, value=value)

    def snap(self, name, of=None, win=0):
        os.makedirs(SHOTS, exist_ok=True)
        return self.ask("snap", path=os.path.join(SHOTS, name + ".png"), win=win, **({"id": of.id} if of else {}))

    def centre(self, x):
        """Where a widget of the first window is on the screen."""
        b = self.ask("tree", id=x.id)[0].box if isinstance(x, dict) else x
        return b[0] + b[2] / 2, b[1] + b[3] / 2

    def move(self, x, y, held=0):
        """The pointer, in the first window's own measure."""
        dx, dy = self.win().shift
        self.pointer.move(x + dx, y + dy, held)

    def click(self, x, button=1):
        self.move(*self.centre(x))
        time.sleep(0.05)
        self.pointer.down(button)  # held any longer, this screen takes the click back (Python's Seek too)
        self.pointer.up(button)
        time.sleep(0.15)

    def drag(self, x, to, steps=12, hold=0.0):
        a, b = self.centre(x), to if isinstance(to, tuple) else self.centre(to)
        dx, dy = self.win().shift
        a, b = (a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy)
        self.pointer.move(*a)
        time.sleep(0.05)
        self.pointer.down()
        for i in range(1, steps + 1):
            self.pointer.move(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps, 256)
            time.sleep(0.03)
        time.sleep(hold)
        self.pointer.up()
        time.sleep(0.3)

    # -- waiting -------------------------------------------------------------------

    def until(self, what, seconds=10):
        end = time.monotonic() + seconds
        while True:
            try:
                said = what()
            except (LookupError, AttributeError, TypeError, StopIteration):
                said = None
            if said or time.monotonic() > end:
                return said
            time.sleep(0.1)

    def loaded(self, tab, part="", seconds=15):
        def there():
            t = self.tab(tab)
            return t and not t.loading and not t.asleep and part in t.url
        time.sleep(0.15)
        return self.until(there, seconds)

    # -- its files -------------------------------------------------------------------

    def file(self, name):
        """What it last wrote there."""
        with contextlib.suppress(OSError, ValueError):
            with open(os.path.join(self.profile, name)) as f:
                return json.load(f)
        return None

    def quit(self):
        with contextlib.suppress(Exception):
            self.f.write('{"do": "quit"}\n')
            self.f.flush()
        try:
            code = self.app.wait(15)
        except subprocess.TimeoutExpired:
            self.app.kill()
            code = "didn't quit"
        return code

    def end(self):
        code = self.quit()
        self.display.terminate()
        self.display.wait()
        self.log.seek(0)
        said = self.log.read()
        self.log.close()
        return code, said
