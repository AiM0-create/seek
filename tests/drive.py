"""Drives a real Seek window through its features and checks each one.

usage: drive.py PHASE PORT
  first    every feature, from a fresh profile, then the layout, motion and lifecycle checks
  lifecycle  just the lifecycle checks (views freed, Peek on top, floating video, dialogs)
  layout   just the layout and motion checks (they need the window uncovered)
  sitecard just the site card's checks (first runs them too)
  restore  a relaunch on the same profile: the session came back
  gtk3     a profile holding a session.json written by the GTK 3 build
  field    the field, the bar above the page, bookmarks, import and the welcome
  tabs     Ctrl+Tab, side by side, the little window, previews, the player, tabs that close
  touches  a waking tab's picture, the link's address, clean links, the news
  dark     light pages darkened, dark ones left alone, a site switched by hand
  passwords  accounts offered, filled, kept and listed, with made-up ones
  spaces   rows of tabs with sign-ins of their own, switched, moved, kept and deleted
  groups   tabs under a heading that folds, and pins in folders
  signins  session cookies written down, then (signins2, the same profile) brought back
  reader   which part of a page is the article, and how it is set
  guard    pages that pass for another site, or reach out of the browser
  pages    Seek's own pages: history, downloads and settings
  memory   memory at rest, after new filter lists, and when it runs short
  frames   frame gaps during selection glides and fold slides
  launch   time from process start to the window's map, through ./seek-browser
           (the GTK 3 session, then a session of 100 tabs)
usage: drive.py stderr FILE...   scans the GUI runs' stderr for GTK/GLib warnings

The GUI phases need SEEK_PROFILE set to a throwaway folder (tests/run.sh
makes one per phase). Screenshots go to tests/shots/.
"""
import base64
import gc
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import traceback
import warnings
import weakref

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SHOTS = os.path.join(HERE, "shots")
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def info(text):
    print("  " + text, flush=True)


def summary():
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} passed", flush=True)
    return 1 if bad or not results else 0


# -- stderr hygiene (no GTK needed) ------------------------------------------------

BAD = re.compile(r"\b(Gtk|Gdk|Gsk|Adw|GLib|GLib-GIO|GLib-GObject|Pango|GdkPixbuf)-(CRITICAL|WARNING)\b")
# glibc and the kernel on a process that crashed or aborted, at exit or before.
CRASH = re.compile(r"corrupted|double free|free\(\): invalid|malloc\(\)|Aborted|Segmentation fault|core dumped")
IGNORED = re.compile(
    r"gst-plugins|GStreamer|gstreamer|WebVTT encoder|missing plugin|plugin.*(not|isn't) (installed|available)",
    re.I)
# Printed by a sandboxed WebKit web process itself (pid 2 inside its
# bubblewrap sandbox), not by Seek: an idle web process that outlives the
# app's quit finds its D-Bus proxy gone before it can give its bus name back.
SANDBOX_EXIT = re.compile(
    r"^\((?:process|WebKitWebProcess):\d+\): GLib-GIO-WARNING \*\*: [\d:.]+: Error releasing name "
    r"[\w.]+\.Sandboxed\.WebProcess-[0-9a-f-]+: The connection is closed$")


def stderr_phase(files):
    bad, ignored, other = [], [], []
    for path in files:
        name = os.path.basename(path)
        try:
            lines = open(path, errors="replace").read().splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip():
                continue
            if SANDBOX_EXIT.match(line.strip()):
                ignored.append(f"{name}: {line.strip()}")
            elif BAD.search(line) or CRASH.search(line) or line.startswith("Traceback"):
                bad.append(f"{name}: {line.strip()}")
            elif IGNORED.search(line):
                ignored.append(f"{name}: {line.strip()}")
            else:
                other.append(f"{name}: {line.strip()}")
    for line in ignored:
        info("ignored: " + line)
    for line in other:
        info("other: " + line)
    for line in bad:
        info("bad: " + line)
    check("stderr_clean", not bad,
          f"{len(bad)} GTK/GLib warnings or crash lines, {len(ignored)} ignored (plugin notices, sandboxed web process exits), "
          f"{len(other)} other lines, in {len(files)} files")
    return summary()


# -- launch timing (spawns ./seek-browser; no GTK in this process) ----------------

LAUNCH_RUNS = 3
LAUNCH_LIMIT = 0.70
RESTORE_TABS = 100
RESTORE_LIMIT = 0.90


def write_session(port, dest):
    """tests/site/gtk3-session.json for a server on `port`. The GTK 3 state
    blobs name 127.0.0.1:8765 too; a port of the same length is put in them
    byte for byte, which keeps them valid."""
    port = str(port)
    if len(port) != 4:
        raise SystemExit(f"the session fixture needs a 4-digit port, not {port}")
    d = json.load(open(os.path.join(HERE, "site", "gtk3-session.json")))
    old, new = b"127.0.0.1:8765", f"127.0.0.1:{port}".encode()
    for wd in d["windows"]:
        for t in wd["tabs"]:
            for k in ("url", "home"):
                if t.get(k):
                    t[k] = t[k].replace(old.decode(), new.decode())
            if t.get("state"):
                t["state"] = base64.b64encode(base64.b64decode(t["state"]).replace(old, new)).decode()
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w") as f:
        json.dump(d, f)


def new_profile(port, session=False):
    """A throwaway profile with the cached filter lists, and the GTK 3 session if asked."""
    p = tempfile.mkdtemp(prefix="seek-test-")
    os.makedirs(os.path.join(p, "data"))
    cache = os.path.join(HERE, ".cache", "adblock")
    if os.path.isdir(cache):
        shutil.copytree(cache, os.path.join(p, "data", "adblock"))
    if session:
        write_session(port, os.path.join(p, "data", "session.json"))
    return p


def _time_launches(port, make_profile, runs, label):
    """Seconds from spawning ./seek-browser to its first window's map, per run."""
    logdir = os.environ.get("SEEK_TEST_LOG") or tempfile.mkdtemp()
    times = []
    for i in range(1, runs + 1):
        prof = make_profile()
        env = dict(os.environ, SEEK_PROFILE=prof, SEEK_LAUNCH_PROBE="1", GDK_BACKEND=BACKEND,
                   PYTHONPATH=os.path.join(HERE, "launch") + (
                       ":" + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
        err = open(os.path.join(logdir, f"{label}-{i}.err"), "w")
        t0 = time.monotonic()
        p = subprocess.Popen([os.path.join(REPO, "seek-browser")], env=env, cwd="/",
                             stdout=subprocess.PIPE, stderr=err, text=True)
        mapped = None
        try:
            out, _ = p.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()
            out, _ = p.communicate()
        err.close()
        for line in out.splitlines():
            if line.startswith("SEEK_MAPPED "):
                mapped = float(line.split()[1])
        shutil.rmtree(prof, ignore_errors=True)
        if mapped is None:
            info(f"{label} run {i}: no map seen (exit {p.returncode})")
            continue
        if p.returncode != 0:
            info(f"{label} run {i}: exited with code {p.returncode}")
            continue
        times.append(mapped - t0)
        info(f"{label} run {i}: {mapped - t0:.3f} s to map")
    return times


def many_tabs_profile(port, n=RESTORE_TABS):
    """A throwaway profile whose session has n local tabs, the first in front."""
    p = new_profile(port)
    tabs = [{"url": f"http://127.0.0.1:{port}/page2.html?r{i}", "title": f"Tab {i}", "pinned": False,
             "home": None, "state": None} for i in range(n)]
    with open(os.path.join(p, "data", "session.json"), "w") as f:
        json.dump({"version": 1, "windows": [{"tabs": tabs, "active": 0, "sidebar": True,
                                              "size": [1280, 820], "folded": False}]}, f)
    return p


def launch_phase(port):
    """Time from spawning ./seek-browser to its first window's map signal.

    The app is the real one, started the real way. tests/launch/ goes on
    PYTHONPATH; its sitecustomize, asked by SEEK_LAUNCH_PROBE, prints the
    monotonic time at the window's map and quits the app 1.5 s later."""
    info(f"backend {BACKEND}; front tab restored from the GTK 3 session (local pages)")
    times = _time_launches(port, lambda: new_profile(port, session=True), LAUNCH_RUNS, "launch")
    med = statistics.median(times) if times else float("inf")
    check("launch_time", len(times) == LAUNCH_RUNS and med <= LAUNCH_LIMIT,
          f"median {med:.3f} s of {[round(t, 3) for t in times]}, limit {LAUNCH_LIMIT} s")
    print(f"launch: median {med:.3f} s", flush=True)

    info(f"a session of {RESTORE_TABS} local tabs, the first in front")
    time.sleep(3)  # as before the first series: the last run's web processes go first
    times = _time_launches(port, lambda: many_tabs_profile(port), LAUNCH_RUNS, "restore100")
    med = statistics.median(times) if times else float("inf")
    check("restore_100_tabs", len(times) == LAUNCH_RUNS and med <= RESTORE_LIMIT,
          f"median {med:.3f} s of {[round(t, 3) for t in times]}, limit {RESTORE_LIMIT} s")
    print(f"restore 100 tabs: median {med:.3f} s", flush=True)
    return summary()


BACKEND = os.environ.get("GDK_BACKEND", "")

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "session":
    write_session(sys.argv[2], sys.argv[3])
    sys.exit(0)
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "stderr":
    sys.exit(stderr_phase(sys.argv[2:]))
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "launch":
    sys.exit(launch_phase(sys.argv[2]))

# -- the GUI phases ---------------------------------------------------------------

sys.path.insert(0, REPO)
# Never the desktop's keyring: a file beside the throwaway profile.
os.environ["SECRET_BACKEND"] = "file"
os.environ["SECRET_FILE_TEST_PATH"] = os.path.join(os.environ.get("SEEK_PROFILE") or tempfile.mkdtemp(), "test.keyring")
os.environ["SECRET_FILE_TEST_PASSWORD"] = "test"
os.environ.setdefault("SEEK_NO_WELCOME", "1")  # a fresh profile opens on the field
from seek import early  # noqa: E402  -- what `python3 -m seek` does first

early.start()
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
from gi.repository import Gio, Adw, Gdk, GLib, Graphene, Gsk, Gtk, WebKit  # noqa: E402

from seek import app as A  # noqa: E402
from seek import column as COL  # noqa: E402
from seek import motion, permissions, storage  # noqa: E402
from seek.web import WORLD  # noqa: E402

sys.path.insert(0, HERE)
from frames import FrameLog, p95  # noqa: E402

PHASE, PORT = sys.argv[1], sys.argv[2]
BASE = f"http://127.0.0.1:{PORT}"
os.makedirs(SHOTS, exist_ok=True)
C, S = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK
FRAME_LIMIT = 20.0
MIN_GAPS = 15       # per glide, and per fold cycle (out and in)
MIN_OUT_GAPS = 6    # per slide out


# -- helpers ------------------------------------------------------------------------

def key(w, keyval, mods=0):
    """A key press, through the window's own key controller's handler."""
    return w._on_key(None, keyval, 0, mods)


def bounds(widget, of):
    ok, r = widget.compute_bounds(of)
    return (r.get_x(), r.get_y(), r.get_width(), r.get_height()) if ok else None


def render(widget):
    """The widget as GTK draws it now, as a Gdk.Texture."""
    paint = Gtk.WidgetPaintable.new(widget)
    snap = Gtk.Snapshot()
    paint.snapshot(snap, widget.get_width(), widget.get_height())
    node = snap.to_node()
    if node is None:
        return None
    if os.environ.get("GDK_BACKEND") == "broadway":  # its own renderer makes no pictures
        cairo = Gsk.CairoRenderer()
        cairo.realize(None)
        texture = cairo.render_texture(node, None)
        cairo.unrealize()
        return texture
    return widget.get_root().get_renderer().render_texture(node, None)


def picture(widget, name):
    """What it looks like, to look at later. Mid-layout there may be nothing to draw: no picture then."""
    texture = render(widget)
    if texture is not None:
        texture.save_to_png(os.path.join(SHOTS, name))


def shot(win, name):
    """A screenshot of a window: GTK's own rendering, else an X copy."""
    path = os.path.join(SHOTS, name + ".png")
    try:
        tex = render(win)
        if tex is not None and tex.save_to_png(path):
            print("SHOT " + path, flush=True)
            return path
    except Exception as e:  # noqa: BLE001
        info(f"GSK screenshot of {name} failed: {e}; using import")
    if os.environ.get("GDK_BACKEND") == "broadway":  # nothing to copy it from
        return path
    info(f"{name}: no GSK rendering; copied from X with import")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # GdkX11 is deprecated in 4.18+
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11  # only under x11, only here
        xid = GdkX11.X11Surface.get_xid(win.get_surface())
    subprocess.run(["import", "-window", str(xid), path], check=False, stderr=subprocess.DEVNULL)
    print("SHOT " + path, flush=True)
    return path


class Pixels:
    def __init__(self, tex):
        d = Gdk.TextureDownloader.new(tex)
        d.set_format(Gdk.MemoryFormat.R8G8B8A8)
        data, self.stride = d.download_bytes()
        self.data = data.get_data()
        self.w, self.h = tex.get_width(), tex.get_height()

    def at(self, x, y):
        i = y * self.stride + x * 4
        return tuple(self.data[i:i + 4])


def loaded(tab, url_part=None):
    return lambda: tab.view and not tab.view.is_loading() and (url_part is None or url_part in (tab.url or ""))


def animating(widget, name):
    return name in widget.__dict__.get("_seek_animations", {})


def walk(widget):
    yield widget
    c = widget.get_first_child()
    while c is not None:
        yield from walk(c)
        c = c.get_next_sibling()


def lists_of(col):
    return col.rows.get_parent()  # the overlay holding the highlight's track and the rows


def row_y(col, tab):
    return bounds(col._slots[tab], lists_of(col))[1]


def highlight_y(col):
    return bounds(col.highlight, lists_of(col))[1]


class StandInGesture:
    """Stands in for a gesture's event state where no real pointer can be used."""

    def __init__(self, start=(0.0, 0.0), button=1):
        self.start, self.button = start, button

    def get_start_point(self):
        return True, self.start[0], self.start[1]

    def get_current_button(self):
        return self.button

    def set_state(self, _state):
        return True


def controller(widget, kind):
    model = widget.observe_controllers()
    for i in range(model.get_n_items()):
        c = model.get_item(i)
        if isinstance(c, kind):
            return c
    return None


class Runner:
    def __init__(self, app, gen):
        self.app, self.gen = app, gen
        GLib.timeout_add(800, self.step, None)

    def step(self, value):
        try:
            req = self.gen.send(value)
        except StopIteration:
            self.finish()
            return False
        except Exception:
            traceback.print_exc()
            check("harness crashed", False)
            self.finish()
            return False
        kind = req[0]
        if kind == "wait":
            GLib.timeout_add(req[1], self.step, None)
        elif kind == "until":
            pred, timeout, start = req[1], req[2], time.time()
            every = req[3] if len(req) > 3 else 150

            def poll():
                try:
                    ok = pred()
                except Exception:  # noqa: BLE001
                    ok = False
                if ok or time.time() - start > timeout:
                    self.step(bool(ok))
                    return False
                return True

            GLib.timeout_add(every, poll)
        elif kind == "sample":
            # ("sample", fn, every_ms, stop_pred, timeout_s) -> (samples, stopped)
            fn, every, stop, timeout = req[1], req[2], req[3], req[4]
            samples, start = [fn()], time.time()

            def tick():
                samples.append(fn())
                done = stop()
                if done or time.time() - start > timeout:
                    self.step((samples, bool(done)))
                    return False
                return True

            GLib.timeout_add(every, tick)
        elif kind == "js":
            tab, code, world = req[1], req[2], req[3] if len(req) > 3 else None

            def done(v, res):
                try:
                    val = v.evaluate_javascript_finish(res).to_json(0)
                except Exception as e:  # noqa: BLE001
                    val = f"ERROR {e}"
                GLib.idle_add(self.step, val)

            tab.view.evaluate_javascript(code, -1, world, None, None, done)
        return False

    def finish(self):
        self.app.code = summary()
        GLib.timeout_add(300, lambda: (self.app.quit_all(), False)[1])


# -- first: every feature ---------------------------------------------------------

def first(app):
    w = app.windows[0]
    check("fresh start opens the field", w.field.get_visible())
    yield ("wait", 400)
    shot(w, "01-field")
    # Type an address the way a person does.
    w.field.entry.set_text(f"127.0.0.1:{PORT}/article.html")
    w.field.entry.emit("activate")
    tab = w.active
    ok = yield ("until", loaded(tab, "article.html"), 15)
    check("typed address loads the page", ok, tab.url)
    yield ("until", lambda: tab.title, 3)  # it can come a moment after the load ends
    check("tab title from page", tab.title == "The Quiet Article", tab.title)
    check("address got https? no: local gets http", tab.url.startswith("http://127.0.0.1"), tab.url)

    ok = yield ("until", lambda: app.shield.status.startswith("On"), 240)
    check("Brave filter lists downloaded and compiled", ok, app.shield.status)
    tab.view.reload()
    yield ("until", loaded(tab), 10)
    yield ("wait", 500)
    ad = yield ("js", tab, "String(window.adLoaded)")
    check("ad script blocked by network rule", ad == '"undefined"', ad)
    cos = yield ("js", tab, "getComputedStyle(document.querySelector('.adsbygoogle-box')).display")
    check("ad element hidden by cosmetic rule", cos == '"none"', cos)
    ck = yield ("js", tab, "getComputedStyle(document.querySelector('.cc-window')).display")
    check("cookie notice hidden by cookie list", ck == '"none"', ck)
    shot(w, "02-article-blocked")

    # Shield off for this site, then on again.
    w.set_blocking("127.0.0.1", False)
    yield ("wait", 300)
    yield ("until", loaded(tab), 10)
    yield ("wait", 600)
    ad = yield ("js", tab, "String(window.adLoaded)")
    check("turning blocking off for the site lets the ad load", ad == '"true"', ad)
    w.set_blocking("127.0.0.1", True)
    yield ("wait", 300)
    yield ("until", loaded(tab), 10)
    yield ("wait", 600)
    ad = yield ("js", tab, "String(window.adLoaded)")
    check("turning it back on blocks it again", ad == '"undefined"', ad)

    # Hide an element with the picker, the way a click would: a click in the
    # aside. (The cookie banner the GTK 3 harness clicked is already hidden by
    # the cookie list, so its click landed on whatever was at the top left.)
    # The element under the click must be showing before the pick; the
    # selector the picker stores must find that very element.
    before = list(app.hidden.get("127.0.0.1", []))
    key(w, Gdk.KEY_h, C | S)
    yield ("wait", 300)
    shown = yield ("js", tab, """
      const el = document.querySelector('aside'); const r = el.getBoundingClientRect();
      const x = r.left + 30, y = r.top + 10;
      const target = document.elementFromPoint(x, y);
      window.__seekPicked = target;
      const shown = !!target && getComputedStyle(target).display !== 'none' && r.width > 0 && el.contains(target);
      dispatchEvent(new MouseEvent('mousemove', {clientX:x, clientY:y, bubbles:true}));
      target.dispatchEvent(new MouseEvent('click', {clientX:x, clientY:y, bubbles:true, cancelable:true}));
      dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}));
      String(shown) + ' ' + target.tagName""", WORLD)
    yield ("wait", 500)
    added = [x for x in app.hidden.get("127.0.0.1", []) if x not in before]
    sel = json.dumps(added[0] if added else "")
    same = yield ("js", tab, f"String(!!{sel} && document.querySelector({sel}) === window.__seekPicked)", WORLD)
    check("picked element remembered for the site",
          shown.startswith('"true') and len(added) == 1 and same == '"true"',
          f"showing before the pick: {shown}; stored {added}; selector finds the clicked element: {same}")
    tab.view.reload()
    yield ("until", loaded(tab), 10)
    yield ("wait", 400)
    d = yield ("js", tab, f"(el => el ? getComputedStyle(el).display : 'missing')(document.querySelector({sel}))")
    check("hidden element stays hidden after reload", d == '"none"', d)

    # Reading mode.
    key(w, Gdk.KEY_r, C | S)
    yield ("wait", 700)
    r = yield ("js", tab, "JSON.stringify([!!document.querySelector('main h1'), document.querySelectorAll('nav,aside,#cookie-banner').length, (document.querySelector('main')||{}).innerText?.length||0])")
    check("reading mode shows just the article", tab.reading and r.startswith('"[true,0,'), r)
    shot(w, "03-reader")
    key(w, Gdk.KEY_r, C | S)
    yield ("wait", 300)
    yield ("until", loaded(tab), 10)
    check("reading mode toggles off", not tab.reading)

    # Ctrl+click a link opens a background tab after this one.
    w.open_tab(f"{BASE}/page2.html", after=tab, select=False)
    check("background tab opened, current kept", len(w.tabs) == 2 and w.active is tab)
    t2 = w.tabs[1]
    yield ("until", loaded(t2), 10)
    check("background tab loaded", t2.title == "Second Page", t2.title)

    # Field: history completion and tab switching.
    w.field.open("new")
    w.field.entry.set_text("127.0.0.1")
    yield ("wait", 200)
    rows = [(r.kind, str(r.target)[:60]) for r in w.field._rows()]
    check("field suggests open tabs and history", any(k == "tab" for k, _ in rows) and any(k in ("history", "go") for k, _ in rows), str(rows[:5]))
    shot(w, "04-suggestions")
    w.field.close()
    w.field.open("tabs")
    w.field.entry.set_text("second")
    yield ("wait", 200)
    row = w.field.list.get_row_at_index(0)
    check("Ctrl+K finds the tab by name", row is not None and row.target is t2)
    w.field._activate(row)
    check("picking it switches to it", w.active is t2)

    # Keys: cycle, close, reopen.
    key(w, Gdk.KEY_Page_Down, C)
    check("Ctrl+PageDown cycles", w.active is tab)
    key(w, Gdk.KEY_w, C)
    check("Ctrl+W closes", len(w.tabs) == 1 and w.active is t2)
    key(w, Gdk.KEY_T, C | S)
    check("Ctrl+Shift+T reopens", len(w.tabs) == 2 and "article" in w.active.url, w.active.url)
    tab = w.active
    yield ("until", loaded(tab), 10)

    # Sleep and wake keep history and scroll.
    yield ("js", tab, "scrollTo(0, 700); 1")
    tab.view.load_uri(f"{BASE}/page2.html")
    yield ("until", loaded(tab, "page2"), 10)
    tab.view.go_back()
    yield ("until", loaded(tab, "article"), 10)
    yield ("js", tab, "scrollTo(0, 900); 1")
    w.select(t2)
    tab.sleep()
    yield ("until", lambda: tab.view is None, 5)
    check("background tab sleeps", tab.view is None)
    w.select(tab)
    yield ("until", loaded(tab), 10)
    yield ("wait", 700)
    y = yield ("js", tab, "String(scrollY)")
    check("woken tab comes back at its scroll position", y.strip('"') == "900", y)
    fwd = tab.view.can_go_forward()
    check("woken tab keeps its back/forward history", fwd)

    # Pin.
    key(w, Gdk.KEY_d, C)
    check("Ctrl+D pins", tab.pinned and w.tabs[0] is tab)

    # Floating video.
    vt = w.open_tab(f"{BASE}/video.html", select=True)
    yield ("until", loaded(vt), 10)
    yield ("wait", 1500)
    key(w, Gdk.KEY_p, C | S)
    yield ("wait", 800)
    check("video floats into its own window", app.float_window is not None and vt.floating)
    if app.float_window:
        shot(app.float_window, "05-float")
        playing = yield ("js", vt, "String(!document.getElementById('v').paused)")
        check("video keeps playing while floating", playing == '"true"', playing)
    shot(w, "06-floating-placeholder")
    key(w, Gdk.KEY_p, C | S)
    yield ("wait", 500)
    check("video returns to its tab", app.float_window is None and not vt.floating and vt.view.get_parent() is vt.page)

    # Zoom, find.
    key(w, Gdk.KEY_equal, C)
    check("Ctrl+= zooms", abs(vt.view.get_zoom_level() - 1.1) < 0.01, str(vt.view.get_zoom_level()))
    key(w, Gdk.KEY_0, C)
    w.select(t2)
    key(w, Gdk.KEY_f, C)
    w.find_bar.entry.set_text("again")
    yield ("wait", 600)
    check("find on page counts matches", "1 match" in w.find_bar.count.get_label(), w.find_bar.count.get_label())
    w.find_bar.close()

    # The new layout and motion checks, in a second ordinary window.
    yield from layout_and_motion(app)
    yield from lifecycle(app)
    yield from site_card(app)

    # Private window keeps nothing.
    pw = app.new_window(private=True)
    check("private window uses an ephemeral store", pw.profile.session.is_ephemeral())
    pw.field.entry.set_text(f"{BASE}/page2.html?private")
    pw.field.entry.emit("activate")
    yield ("until", loaded(pw.active), 10)
    shot(pw, "07-private")
    pw.close()
    yield ("wait", 300)
    w.select(w.tabs[1])
    yield ("wait", 300)
    shot(w, "08-final")
    w.fold(True)  # left folded: the relaunch (restore phase) must find it so
    yield ("wait", 300)
    app.save_session()
    sess = json.load(open(storage.SESSION_FILE))
    urls = [t["url"] for t in sess["windows"][0]["tabs"]]
    check("session saved without the private window", len(sess["windows"]) == 1 and not any("private" in u for u in urls), str(urls))


def layout_and_motion(app):
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    w = app.new_window()
    w.set_default_size(1280, 820)
    col = w.column
    a = w.open_tab(f"{BASE}/article.html", select=True)
    b = w.open_tab(f"{BASE}/page2.html", select=False)
    pin = w.open_tab(f"{BASE}/page2.html?pin", select=False, pinned=True)
    yield ("until", lambda: loaded(a)() and loaded(b)() and loaded(pin)(), 15)
    yield ("wait", 800)
    root = w.get_content()

    # -- the layout
    bars = [type(x).__name__ for x in walk(w) if isinstance(x, (Gtk.HeaderBar, Adw.HeaderBar))]
    tb = w.get_titlebar()
    check("no_header_bar", not bars,
          f"header bars in the tree: {bars}; titlebar {type(tb).__name__ if tb else None}, "
          f"visible={tb.get_visible() if tb else None}")

    cb, kb = bounds(col.controls, w), bounds(col, w)
    inside = bool(cb and kb and cb[2] > 0 and cb[0] >= kb[0] and cb[1] >= kb[1]
                  and cb[0] + cb[2] <= kb[0] + kb[2] and cb[1] + cb[3] <= kb[1] + kb[3])
    check("controls_in_column", inside, f"controls {cb} in column {kb}")

    W, H = root.get_width(), root.get_height()
    kb = bounds(col, root)
    x, y, cw, ch = bounds(w.card, root)
    gaps = dict(start=round(x - (kb[0] + kb[2])), top=round(y), end=round(W - (x + cw)), bottom=round(H - (y + ch)))
    # The radius, from GTK's own rendering: walk in along the card's diagonal
    # from its corner to the first pixel of the (white) page. Outside a corner
    # rounded at r there is nothing drawn; for r = 10 with the 1 px border the
    # page starts at the 4th pixel in (r 9.6–12.5 give 4; 8–9.5 give 3).
    px = Pixels(render(root))
    cx, cy = int(round(x)), int(round(y))
    corner = px.at(cx + 1, cy + 1)
    first_page = next((i for i in range(16) if px.at(cx + i, cy + i)[3] == 255
                       and min(px.at(cx + i, cy + i)[:3]) >= 250), None)
    check("card_gap_radius",
          all(v == 8 for v in gaps.values()) and w.card.has_css_class("card")
          and corner[3] < 128 and first_page == 4,
          f"gaps {gaps}; class card={w.card.has_css_class('card')}; corner pixel {corner}; "
          f"page starts {first_page} px in along the diagonal (r≈10 gives 4)")

    slot = col._slots[b]
    pb = col._pins.get(pin)
    sizes = dict(column=col.get_width(), row=slot.row.get_height(),
                 pin=(pb.get_width(), pb.get_height()) if pb else None)
    check("column_sizes", sizes == dict(column=232, row=28, pin=(30, 30)), str(sizes))
    shot(w, "10-light")
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    yield ("wait", 700)
    shot(w, "11-dark")
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    yield ("wait", 300)

    # -- the width handle (a stand-in drag: no real pointer)
    got = []
    for to in (100, 600):
        g = StandInGesture(start=(2.0, 200.0))
        col._on_grip_begin(g, 2.0, 200.0)
        col._on_grip_update(g, float(to - 232), 0.0)
        col._on_grip_end(g, float(to - 232), 0.0)
        yield ("wait", 200)
        got.append((col.width, col.get_width()))
        col.set_width(232)
        app.settings["sidebar_width"] = 232
        yield ("wait", 200)
    check("width_drag_limits", got == [(176, 176), (440, 440)],
          f"drag to 100 -> {got[0]}, drag to 600 -> {got[1]} (width, allocated)")

    # -- the highlight glides
    more = [w.open_tab(f"{BASE}/page2.html?row{i}", select=False, lazy=True) for i in range(10)]
    yield ("wait", 800)
    w.select(b)
    yield ("wait", 700)
    far = more[-1]
    w.select(far)
    start, target = col.highlight.get_margin_top(), col._highlight_to
    yield ("wait", 600)
    end, ry = col.highlight.get_margin_top(), row_y(col, far)
    check("highlight_glides", start != target and end == target and abs(highlight_y(col) - ry) < 0.5,
          f"right after select {start}, target {target}; after 600 ms {end}; row y {ry}")

    # -- a row gives under a press (gesture signals, with a stand-in button)
    slot = col._slots[b]
    sbin = slot.child
    click = controller(sbin, Gtk.GestureClick)
    click.get_current_button = lambda: 1
    click.emit("pressed", 1, 20.0, 14.0)
    yield ("wait", 120)
    during = sbin.props.scale
    click.emit("released", 1, 20.0, 14.0)
    yield ("wait", 400)
    after = sbin.props.scale
    del click.get_current_button
    check("press_gives", during < 1.0 and abs(after - 1.0) < 1e-3, f"during {during:.4f}, after release +400 ms {after:.4f}")
    w.select(a)
    yield ("wait", 700)

    # -- fold: Ctrl+S, then the edge (motion-controller signals)
    key(w, Gdk.KEY_s, C)
    yield ("wait", 1500)  # the card's new size reaches WebKit
    in_box = col.get_parent() is w.box
    shot(w, "12-folded")
    w._edge.emit("motion", 1.0, 300.0)
    yield ("wait", 300)
    out_at = (col.props.offset, bounds(col, root)[0])
    shot(w, "13-folded-out")
    w._over_column.emit("leave")
    yield ("wait", 800)
    in_at = (col.props.offset, bounds(col, root)[0])
    check("fold_hides_and_edge_reveals",
          w.folded and not in_box and out_at == (0.0, 0.0) and in_at == (-col.width, -col.width),
          f"in box after Ctrl+S: {in_box}; edge x=1, +300 ms: offset/x {out_at}; "
          f"left, +800 ms: {in_at} (width {col.width})")

    w.fullscreen()
    yield ("until", lambda: w.is_fullscreen(), 3)
    yield ("wait", 800)
    w._edge.emit("motion", 1.0, 300.0)
    yield ("wait", 300)
    fs = (w.is_fullscreen(), col.props.offset)
    check("fold_ignores_edge_in_fullscreen", fs == (True, -col.width), f"full screen, offset after edge +300 ms: {fs}")
    w.unfullscreen()
    yield ("until", lambda: not w.is_fullscreen(), 3)
    yield ("wait", 500)
    key(w, Gdk.KEY_s, C)
    yield ("wait", 800)

    # -- the field settles in
    w.field.open("new")
    o0 = w.field._bin.get_opacity()
    yield ("wait", 500)
    o1 = w.field._bin.get_opacity()
    shot(w, "14-field")
    check("field_settles_in", o0 < 1.0 and abs(o1 - 1.0) < 1e-6, f"right after open {o0:.3f}, +500 ms {o1:.3f}")
    w.field.close()
    yield ("wait", 300)

    # -- Peek. A Shift+click reaches the window as w.peek(uri, tab) from the
    # view's decide-policy; a click made by script carries no modifiers there
    # (WebKit takes them from real input), so the harness calls w.peek itself.
    peek = w.peek_panel
    how = "w.peek(), as decide-policy calls it for a Shift+click"
    w.peek(f"{BASE}/page2.html", a)
    ok = yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "page2")(), 10)
    yield ("wait", 500)
    pb_, card_b = bounds(peek.panel, root), bounds(w.card, root)
    over = bool(pb_ and pb_[0] > card_b[0] and pb_[1] > card_b[1]
                and pb_[0] + pb_[2] < card_b[0] + card_b[2] and pb_[1] + pb_[3] < card_b[1] + card_b[3])
    check("peek_opens_over_page", peek.is_open() and ok and over and w.active is a and peek.tab not in w.tabs
          and "article" in a.url, f"via {how}; panel {pb_} in card {card_b}; active still {a.title!r}")
    shot(w, "15-peek")
    n = len(w.tabs)
    key(w, Gdk.KEY_Escape)
    yield ("wait", 200)
    check("peek_escape_closes", not peek.is_open() and peek.tab is None and len(w.tabs) == n,
          f"open {peek.is_open()}, tabs {n} -> {len(w.tabs)}")

    w.peek(f"{BASE}/page2.html?kept", a)
    yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "kept")(), 10)
    ptab = peek.tab
    yield ("js", ptab, "window.__kept = 42; 1")
    view, loads = ptab.view, []
    view.connect("load-changed", lambda *_: loads.append(1))
    keep = next(x for x in walk(peek) if isinstance(x, Gtk.Button) and x.has_css_class("peek-keep"))
    keep.emit("clicked")
    yield ("wait", 400)
    mark = yield ("js", ptab, "String(window.__kept)")
    check("peek_keep_becomes_tab_without_reload",
          ptab in w.tabs and w.active is ptab and ptab.view is view and mark == '"42"' and not loads
          and w.tabs.index(ptab) == w.tabs.index(a) + 1 and not peek.is_open(),
          f"in column at {w.tabs.index(ptab) if ptab in w.tabs else None} (after {w.tabs.index(a)}), "
          f"same view {ptab.view is view}, page mark {mark}, loads since {len(loads)}")
    w.select(a)
    yield ("wait", 300)

    w.peek(f"{BASE}/popup.html", a)
    yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "popup")(), 10)
    before = list(w.tabs)
    yield ("js", peek.tab, "document.getElementById('pop').click(); 1")
    new = lambda: [t for t in w.tabs if t not in before]  # noqa: E731
    yield ("until", lambda: new() and loaded(new()[0], "page2")(), 10)
    got = new()
    yield ("wait", 100)
    # In front, and nothing over it: the Peek went (a target=_blank link has no opener).
    check("peek_popup_becomes_tab", len(got) == 1 and "page2" in got[0].url and got[0].title == "Second Page"
          and w.active is got[0] and not peek.is_open() and peek.tab is None,
          f"new tabs {[(t.url, t.title) for t in got]}; in front {bool(got) and w.active is got[0]}; "
          f"Peek still open over it {peek.is_open()}")
    if peek.is_open():
        peek.close()
    yield ("wait", 300)

    # -- the load queue: 12 background tabs at once
    q = app.load_queue
    kept, app.settings["pages_recent_mb"] = app.settings["pages_recent_mb"], 0  # or most would wait for room (asleep)
    bg = [w.open_tab(f"{BASE}/article.html?bg{i}", select=False) for i in range(12)]
    samples, done = yield ("sample", lambda: len(q.running), 50,
                           lambda: all(loaded(t)() and t.title for t in bg), 40)
    # At least two at once, or the cap was never in play.
    check("load_queue_caps_at_six", done and 2 <= max(samples) <= 6,
          f"{len(samples)} samples every 50 ms, most running at once {max(samples)}, all loaded {done}")
    app.settings["pages_recent_mb"] = kept

    # -- Reduce animation: the highlight is where it's going at once
    w.select(b)
    yield ("wait", 700)
    os.environ["SEEK_REDUCE_MOTION"] = "1"
    try:
        w.select(far)
        at, target = col.highlight.get_margin_top(), col._highlight_to
    finally:
        del os.environ["SEEK_REDUCE_MOTION"]
    yield ("wait", 100)
    check("reduced_motion_instant", at == target and abs(highlight_y(col) - row_y(col, far)) < 0.5,
          f"right after select {at}, target {target}, row y {row_y(col, far)}")

    # -- many tabs: the highlight follows a row scrolled into view
    many = [w.open_tab(f"{BASE}/page2.html?many{i}", select=False, lazy=True) for i in range(60)]
    yield ("wait", 1000)
    last = many[-1]
    w.select(last)
    yield ("wait", 900)
    hy, ry = highlight_y(col), row_y(col, last)
    sb = bounds(col._slots[last], col.scroller)
    visible = sb is not None and sb[1] >= 0 and sb[1] + sb[3] <= col.scroller.get_height()
    check("many_tabs_highlight", abs(hy - ry) <= 1 and visible,
          f"{len(w.tabs)} tabs; highlight y {hy}, row y {ry}; row in viewport {sb} of height {col.scroller.get_height()}")

    style.set_color_scheme(Adw.ColorScheme.DEFAULT)
    w.close()
    yield ("wait", 500)


# -- lifecycle: views freed, Peek on top, floating video, dialogs ----------------

def watch_view(view):
    """Notes when a view is finalized: a GObject weak ref (the C object) and a
    Python weakref (its wrapper). The caller keeps no other reference."""
    box = {"gone": False}
    box["gref"] = view.weak_ref(lambda: box.__setitem__("gone", True))
    box["pyref"] = weakref.ref(view)
    return box


def holders(obj):
    """What still refers to obj, named (for a failed check's detail)."""
    out = []
    for r in gc.get_referrers(obj):
        if type(r).__name__ == "frame":
            continue
        if isinstance(r, dict):
            owners = [type(o).__name__ for o in gc.get_referrers(r) if getattr(o, "__dict__", None) is r]
            keys = [k for k, v in r.items() if v is obj]
            out.append(f"dict of {owners or '?'} key {keys}")
        elif hasattr(r, "__self__"):
            above = [type(x).__name__ for x in gc.get_referrers(r) if type(x).__name__ != "frame"]
            out.append(f"{type(r).__name__} {getattr(r, '__name__', '?')} held by {above}")
        elif type(r).__name__ == "Tab":
            above = [type(x).__name__ + ":" + repr(x)[:260] for x in gc.get_referrers(r) if type(x).__name__ != "frame"]
            above += ["via " + repr(y)[:90] for x in gc.get_referrers(r) if isinstance(x, (list, dict))
                      for y in gc.get_referrers(x) if type(y).__name__ not in ("frame", "list", "dict")][:6]
            out.append(f"Tab {r.url!r} dict-keys {[k for k, v in vars(r).items() if v is obj]} held by {above}")
        elif type(r).__name__ == "cell":
            fns = [x for x in gc.get_referrers(r) if type(x).__name__ == "tuple"]
            names = [f"{f.__code__.co_filename.rsplit('/', 1)[-1]}:{f.__code__.co_firstlineno}"
                     for t in fns for f in gc.get_referrers(t) if hasattr(f, "__code__")]
            out.append(f"cell in functions at {names}")
        else:
            out.append(type(r).__name__)
    return out


def collected(boxes, timeout=3.0):
    """Main-loop turns and gc.collect() until every watched view is gone."""
    start = time.time()
    while True:
        gc.collect()
        if all(b["gone"] and b["pyref"]() is None for b in boxes) or time.time() - start > timeout:
            break
        yield ("wait", 100)
    return all(b["gone"] and b["pyref"]() is None for b in boxes)


def overlay_children(overlay):
    out, c = [], overlay.get_first_child()
    while c is not None:
        out.append(c)
        c = c.get_next_sibling()
    return out


class LogCount:
    """Counts GTK criticals and warnings while it is on (they go to stderr too)."""

    def __init__(self):
        self.lines, self.ids = [], []

    def on(self):
        flags = GLib.LogLevelFlags.LEVEL_CRITICAL | GLib.LogLevelFlags.LEVEL_WARNING
        for dom in ("Gtk", "Gdk", "GLib-GObject"):
            self.ids.append((dom, GLib.log_set_handler(dom, flags, self._log, None)))

    def _log(self, domain, level, message, _data):
        name = "CRITICAL" if level & GLib.LogLevelFlags.LEVEL_CRITICAL else "WARNING"
        self.lines.append(f"{domain}-{name}: {message}")
        print(f"{domain}-{name} **: {message}", file=sys.stderr, flush=True)  # for stderr_clean too

    def off(self):
        for dom, i in self.ids:
            GLib.log_remove_handler(dom, i)
        self.ids = []


class BlankLinkDecision:
    """Stands in for the WebKit.NavigationPolicyDecision of a link click
    that opens a new window (target=_blank)."""

    def __init__(self, uri, mods, button):
        self.ignored = False
        self._uri, self._mods, self._button = uri, mods, button

    def get_navigation_action(self):
        return self

    def get_request(self):
        return self

    def get_uri(self):
        return self._uri

    def get_http_method(self):
        return "GET"

    def get_modifiers(self):
        return self._mods

    def get_mouse_button(self):
        return self._button

    def get_navigation_type(self):
        return WebKit.NavigationType.LINK_CLICKED

    def ignore(self):
        self.ignored = True


def web_pids():
    """This process's WebKitWebProcess descendants, from /proc."""
    me, parent, pids = os.getpid(), {}, set()
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            stat = open(f"/proc/{p}/stat").read()
            argv0 = open(f"/proc/{p}/cmdline", "rb").read().split(b"\0")[0]
        except OSError:
            continue
        parent[int(p)] = int(stat.rsplit(")", 1)[1].split()[1])
        if argv0.endswith(b"WebKitWebProcess"):
            pids.add(int(p))

    def mine(pid):
        while pid > 1:
            if pid == me:
                return True
            pid = parent.get(pid, 0)
        return False

    return {p for p in pids if mine(p)}


def rss_mb(pid):
    try:
        for line in open(f"/proc/{pid}/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 0


def shared_pair(w, to="page2.html", tag=""):
    """A real opener and popup: a tab clicks a target=_blank link and WebKit
    opens the popup in the opener's web process. Returns (opener, popup)."""
    op = w.open_tab(f"{BASE}/opener.html?to={to}&{tag}", select=True)
    yield ("until", loaded(op, "opener"), 10)
    before = list(w.tabs)
    yield ("js", op, "document.getElementById('link').click(); 1")
    new = lambda: [t for t in w.tabs if t not in before]  # noqa: E731
    yield ("until", lambda: new() and loaded(new()[0], to.split("?")[0])(), 10)
    got = new()
    return op, (got[0] if got else None)


def lifecycle(app):
    w = app.new_window()
    w.field.close()
    peek = w.peek_panel
    a = w.open_tab(f"{BASE}/tick.html?listen", select=True)
    yield ("until", lambda: loaded(a)() and a.title == "listening", 10)

    # -- views_are_freed: closed with Ctrl+W, slept, a discarded Peek
    t1 = w.open_tab(f"{BASE}/page2.html?free1", select=True)
    yield ("until", loaded(t1), 10)
    closed = watch_view(t1.view)
    key(w, Gdk.KEY_w, C)
    t2 = w.open_tab(f"{BASE}/page2.html?free2", select=False)
    yield ("until", loaded(t2), 10)
    t2.view.load_uri(f"{BASE}/page2.html?free2b")
    yield ("until", loaded(t2, "free2b"), 10)
    slept = watch_view(t2.view)
    t2.sleep()
    yield ("until", lambda: t2.view is None, 5)
    w.peek(f"{BASE}/page2.html?free3", a)
    yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "free3")(), 10)
    peeked = watch_view(peek.tab.view)
    key(w, Gdk.KEY_Escape)
    ok = yield from collected([closed, slept, peeked])
    states = {k: (b["gone"], b["pyref"]() is None) for k, b in
              (("closed", closed), ("slept", slept), ("peek", peeked))}
    w.select(t2)  # wake: the slept tab comes back from its saved state
    yield ("until", loaded(t2, "free2b"), 10)
    woke = bool(t2.view and t2.view.can_go_back() and "free2b" in t2.url)
    check("views_are_freed", ok and woke and t1 not in w.tabs and not peek.is_open(),
          f"finalized / wrapper gone: {states}; slept tab wakes at {t2.url} with back history {woke}")

    # -- closed_page_stops: a page ticking every 50 ms, then Ctrl+W; once
    # on its own, once as a popup sharing its opener's web process (which
    # is not ended on close: only freeing the view can stop that page)
    def ticks_after_close(tab):
        titles = []
        tab.view.connect("notify::title", lambda *_: titles.append(1))
        box = watch_view(tab.view)
        yield ("wait", 600)
        heard = yield ("js", a, "String(window.__ticks)")
        key(w, Gdk.KEY_w, C)
        gc.collect()
        n0 = len(titles)
        # A tick posted just before the close may still be on its way to the
        # listener: the 2 s counted start once that has landed.
        yield ("wait", 300)
        start = yield ("js", a, "String(window.__ticks)")
        for _ in range(20):
            gc.collect()
            yield ("wait", 100)
        end = yield ("js", a, "String(window.__ticks)")
        try:
            heard, start, end = int(heard.strip('"')), int(start.strip('"')), int(end.strip('"'))
        except ValueError:
            heard = start = end = None
        ok = bool(heard and heard > 3 and start == end and len(titles) == n0 and tab not in w.tabs
                  and box["gone"])
        return ok, (f"ticks heard before the close {heard}; over the 2 s after it "
                    f"{None if end is None else end - start}; title changes after it {len(titles) - n0}; "
                    f"view disposed (GObject weak ref) {box['gone']}")

    t3 = w.open_tab(f"{BASE}/tick.html", select=True)
    yield ("until", lambda: loaded(t3)() and t3.title.startswith("tick "), 10)
    alone, alone_detail = yield from ticks_after_close(t3)
    op, pp = yield from shared_pair(w, "tick.html", "ticks")
    yield ("until", lambda: pp is not None and pp.title.startswith("tick "), 10)
    shared = bool(pp and (op.kin is not None) and (pp.kin is not None))
    if pp is not None:
        popup, popup_detail = yield from ticks_after_close(pp)
    else:
        popup, popup_detail = False, "no popup opened"
    check("closed_page_stops", alone and shared and popup and op in w.tabs,
          f"alone: {alone_detail}. Popup sharing its opener's process ({shared}): {popup_detail}; "
          f"opener kept {op in w.tabs}")

    # -- the field, toast and find bar stack above a Peek; keys act on the Peek
    order = overlay_children(w.card)
    above = all(order.index(x) > order.index(peek) for x in (w.field, w.toast_box, w.find_bar))
    w.peek(f"{BASE}/page2.html?stack", a)
    yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "stack")(), 10)
    key(w, Gdk.KEY_l, C)
    yield ("wait", 500)
    fb = bounds(w.field, w.card)
    hit = w.card.pick(fb[0] + fb[2] / 2, fb[1] + 20, Gtk.PickFlags.DEFAULT) if fb else None
    on_top = hit is not None and (hit is w.field or hit.is_ancestor(w.field))
    both = w.field.get_visible() and peek.is_open()
    key(w, Gdk.KEY_Escape)  # Escape belongs to the field here, not to the Peek
    esc_kept = peek.is_open()
    w.field.close()
    shot(w, "17-peek-field")
    key(w, Gdk.KEY_t, C)
    yield ("wait", 300)
    n = len(w.tabs)
    w.field.entry.set_text(f"{BASE}/page2.html?fromfield")
    w.field.entry.emit("activate")
    yield ("until", lambda: loaded(w.active, "fromfield")(), 10)
    went = "fromfield" in w.active.url and len(w.tabs) == n + 1 and not peek.is_open()
    check("field_above_peek", above and on_top and both and esc_kept and went,
          f"stacked above the Peek (field, toast, find bar): {above}; field and Peek shown together {both}; "
          f"pick at the field finds {type(hit).__name__ if hit else None} in it: {on_top}; "
          f"Escape kept the Peek {esc_kept}; going from the field closed it and opened {w.active.url}")

    w.select(a)
    w.peek(f"{BASE}/page2.html?find", a)
    yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "find")(), 10)
    key(w, Gdk.KEY_f, C)
    w.find_bar.entry.set_text("again")
    yield ("until", lambda: "match" in w.find_bar.count.get_label(), 5)
    fc = peek.tab.view.get_find_controller()
    in_peek = fc.get_search_text() == "again" and "1 match" in w.find_bar.count.get_label()
    active_fc = a.view.get_find_controller().get_search_text()
    w.find_bar.close()
    check("find_in_peek", in_peek and not active_fc,
          f"Peek's page searched for {fc.get_search_text()!r} ({w.find_bar.count.get_label()!r}); "
          f"the page under it for {active_fc!r}")
    del fc

    n, act = len(w.tabs), w.active
    key(w, Gdk.KEY_w, C)
    check("ctrl_w_closes_peek", not peek.is_open() and len(w.tabs) == n and w.active is act and act in w.tabs,
          f"Peek open {peek.is_open()}; tabs {n} -> {len(w.tabs)}; front tab kept {w.active is act}")

    # -- a target=_blank link: Shift+click peeks, Ctrl+click opens behind.
    # WebKit takes a click's modifiers from real input only (a script's
    # MouseEvent with shiftKey arrives with none), so the harness hands the
    # tab's decide-policy handler the decision WebKit would: a new-window
    # action from a link click, with the modifiers held.
    pt = w.open_tab(f"{BASE}/popup.html", select=True)
    yield ("until", loaded(pt, "popup"), 10)
    link = f"{BASE}/page2.html?blank"

    def decide(mods, button=1):
        d = BlankLinkDecision(link, mods, button)
        took = pt._on_decide_policy(pt.view, d, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION)
        return took, d.ignored

    n = len(w.tabs)
    shift = decide(S)
    yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "blank")(), 10)
    shift_ok = shift == (True, True) and peek.is_open() and len(w.tabs) == n and w.active is pt
    peek.close()
    ctrl = decide(C)
    behind = [t for t in w.tabs if getattr(t, "opener", None) is pt and "blank" in t.url]
    ctrl_ok = ctrl == (True, True) and len(w.tabs) == n + 1 and w.active is pt and len(behind) == 1
    middle = decide(0, button=2)
    middle_ok = middle == (True, True) and len(w.tabs) == n + 2 and w.active is pt
    front = decide(C | S)
    front_ok = front == (True, True) and len(w.tabs) == n + 3 and w.active is not pt and "blank" in w.active.url
    w.select(pt)
    plain = decide(0)
    plain_ok = plain == (False, False) and len(w.tabs) == n + 3  # WebKit goes on to "create": a popup
    check("blank_link_modifiers", shift_ok and ctrl_ok and middle_ok and front_ok and plain_ok and not peek.is_open(),
          f"new-window link click: Shift peeks {shift_ok}; Ctrl opens behind {ctrl_ok}; middle opens behind "
          f"{middle_ok}; Ctrl+Shift opens in front {front_ok}; plain left to WebKit {plain_ok}")

    # -- window.open() from a Peek: the Peek is kept as a tab, so the popup keeps its opener
    ws = app.web_settings
    ws.set_javascript_can_open_windows_automatically(True)  # a script's click is no user gesture
    try:
        w.peek(f"{BASE}/popup.html?opener", pt)
        yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "popup")(), 10)
        ptab = peek.tab
        before = list(w.tabs)
        yield ("js", ptab, "document.getElementById('open').click(); 1")
        new = lambda: [t for t in w.tabs if t not in before and t is not ptab]  # noqa: E731
        yield ("until", lambda: new() and loaded(new()[0], "opener")(), 10)
        got = new()
        opener = (yield ("js", got[0], "String(!!window.opener)")) if got else None
    finally:
        ws.set_javascript_can_open_windows_automatically(False)
    check("peek_opener_popup_keeps_opener",
          len(got) == 1 and w.active is got[0] and ptab in w.tabs and not peek.is_open() and opener == '"true"',
          f"popup {[t.url for t in got]} in front {bool(got) and w.active is got[0]}; Peek kept as a tab "
          f"{ptab in w.tabs}; Peek open {peek.is_open()}; window.opener {opener}")

    # -- Escape as a page starts: it stops, says so, and comes when it is tried again
    st = w.open_tab(f"{BASE}/page2.html?stopped", select=True)
    yield ("wait", 30)
    st.loading = True
    key(w, Gdk.KEY_Escape)
    said = yield ("until", lambda: st.title == "Stopped" and not st.view.is_loading(), 5)
    st.view.reload()
    came = yield ("until", lambda: st.title == "Second Page", 8)
    check("escape_as_a_page_starts", said and came, f"said so {said}; came when reloaded {came}: {st.title!r}")
    w.close_tab(st)

    # -- floating video: Ctrl+W on a floating pin, and a blocking toggle
    logs = LogCount()
    logs.on()
    try:
        vt = w.open_tab(f"{BASE}/video.html?pin", select=True, pinned=True)
        yield ("until", loaded(vt), 10)
        yield ("wait", 1500)
        w.present()
        app._float(vt) if vt.view is not None else None
        yield ("wait", 500)
        was = app.float_window is not None and vt.floating
        key(w, Gdk.KEY_w, C)
        yield ("wait", 500)
        check("ctrl_w_floating_pin",
              was and app.float_window is None and app.floating_tab is None and not vt.floating
              and vt in w.tabs and vt.view is None and not logs.lines,
              f"floated {was}; after Ctrl+W: float window {app.float_window}, tab floating {vt.floating}, "
              f"pin kept {vt in w.tabs}, view {vt.view}; GTK criticals {logs.lines}")

        vt2 = w.open_tab(f"{BASE}/video.html?block", select=True)
        yield ("until", loaded(vt2), 10)
        yield ("wait", 1500)
        app._float(vt2)
        yield ("wait", 500)
        was = app.float_window is not None and vt2.floating
        w.set_blocking("127.0.0.1", False)
        yield ("wait", 300)
        yield ("until", loaded(vt2), 10)
        ok = (app.float_window is None and app.floating_tab is None and not vt2.floating
              and vt2.view is not None and vt2.view.get_parent() is vt2.page)
        w.set_blocking("127.0.0.1", True)
        yield ("until", loaded(vt2), 10)
        check("set_blocking_floating", was and ok and not logs.lines,
              f"floated {was}; after the toggle: float window {app.float_window}, tab floating {vt2.floating}, "
              f"view back in its tab {ok}; GTK criticals {logs.lines}")
    finally:
        logs.off()

    # -- a permission dialog goes with its tab, answered once
    gt = w.open_tab(f"{BASE}/page2.html?geo", select=True)
    yield ("until", loaded(gt), 10)
    answers = []
    orig = permissions.asked

    def spy(tab, request):
        for name in ("allow", "deny"):
            real = getattr(request, name)
            setattr(request, name, lambda real=real, name=name: (answers.append(name), real())[1])
        return orig(tab, request)

    permissions.asked = spy
    try:
        yield ("js", gt, "navigator.geolocation.getCurrentPosition(() => {}, () => {}); 1")
        asked = yield ("until", lambda: w.get_visible_dialog() is not None, 5)
        key(w, Gdk.KEY_w, C)  # shortcuts wait for the dialog...
        waited = gt in w.tabs and w.get_visible_dialog() is not None
        w.close_tab(gt)  # ...but the page can close itself (window.close)
        yield ("wait", 600)
        gone = w.get_visible_dialog() is None
    finally:
        permissions.asked = orig
    check("permission_dialog_goes_with_tab", asked and waited and gone and answers == ["deny"],
          f"asked {asked}; Ctrl+W ignored under the dialog {waited}; dialog gone with the tab {gone}; "
          f"answers {answers}")

    # -- peek_keys_act_on_peek: page shortcuts go to the Peek's page, not the tab under it
    w.select(a)
    w.peek(f"{BASE}/page2.html?pk1", a)
    yield ("until", lambda: peek.tab is not None and loaded(peek.tab, "pk1")(), 10)
    pv, av = peek.tab.view, a.view
    pv.load_uri(f"{BASE}/page2.html?pk2")
    yield ("until", loaded(peek.tab, "pk2"), 10)
    calls = []
    for tag, v in (("peek", pv), ("under", av)):
        for name in ("reload", "go_back", "go_forward"):
            real = getattr(v, name)
            setattr(v, name, lambda real=real, tag=tag, name=name: (calls.append((tag, name)), real())[1])
    a_url, a_zoom, p_zoom = a.url, av.get_zoom_level(), pv.get_zoom_level()
    for kv, mods in ((Gdk.KEY_r, C), (Gdk.KEY_bracketleft, C), (Gdk.KEY_bracketright, C),
                     (Gdk.KEY_Left, Gdk.ModifierType.ALT_MASK), (Gdk.KEY_Right, Gdk.ModifierType.ALT_MASK),
                     (Gdk.KEY_F5, 0)):
        key(w, kv, mods)
    key(w, Gdk.KEY_equal, C)
    zoomed = (round(pv.get_zoom_level(), 2), round(av.get_zoom_level(), 2))
    key(w, Gdk.KEY_0, C)
    key(w, Gdk.KEY_minus, C)
    key(w, Gdk.KEY_0, C)
    reset = pv.get_zoom_level() == p_zoom == 1.0 and av.get_zoom_level() == a_zoom
    key(w, Gdk.KEY_h, C | S)
    hiding = w.app.picking is peek.tab
    w.app.picking = None
    peeked_url = peek.tab.url
    key(w, Gdk.KEY_c, C | S)
    clip = w.get_display().get_clipboard()
    copied = []
    clip.read_text_async(None, lambda c, r: copied.append(c.read_text_finish(r)))
    yield ("until", lambda: bool(copied), 3)
    reader_ran = []
    peek.tab.run = lambda script, cb=None: (reader_ran.append(script), None)[1]
    a.run = lambda script, cb=None: (reader_ran.append("UNDER " + script), None)[1]
    key(w, Gdk.KEY_r, C | S)
    del peek.tab.run, a.run
    peek.close()
    for v in (pv, av):
        for name in ("reload", "go_back", "go_forward"):
            if name in v.__dict__:
                del v.__dict__[name]
    want = [("peek", "reload"), ("peek", "go_back"), ("peek", "go_forward"), ("peek", "go_back"),
            ("peek", "go_forward"), ("peek", "reload")]
    check("peek_keys_act_on_peek",
          calls == want and zoomed == (1.1, 1.0) and reset and a.url == a_url and hiding
          and copied == [peeked_url] and len(reader_ran) == 1 and reader_ran[0].startswith("// Reading mode"),
          f"reload/back/forward/F5 went to {calls}; zoom (Peek, under) {zoomed}, reset {reset}; "
          f"Ctrl+Shift+H picked in the Peek {hiding}; Ctrl+Shift+C copied {copied} (Peek {peeked_url}); "
          f"reader ran {[r[:20] for r in reader_ran]}; tab under still at {a.url == a_url}")

    # -- tls_dialog_closes_with_tab: the "isn't proving who it is" dialog goes with its tab
    tt = w.open_tab(f"{BASE}/page2.html?tls", select=True)
    yield ("until", loaded(tt), 10)
    handled = tt._on_tls_error(tt.view, "https://bad.example:8443/x", None, 0)  # a stand-in certificate error
    yield ("until", lambda: w.get_visible_dialog() is not None, 5)
    shown = w.get_visible_dialog() is not None
    held = len(tt.dialogs) == 1
    w.close_tab(tt)
    yield ("wait", 600)
    gone = w.get_visible_dialog() is None
    check("tls_dialog_closes_with_tab", handled and shown and held and gone and not tt.dialogs,
          f"handled {handled}; dialog shown {shown}; registered on the tab {held}; "
          f"gone when the tab closed {gone}")

    # -- no blue: the accent in the column's popovers and the find bar is grey
    probe = Gtk.CssProvider()
    probe.load_from_string(".seek-probe-fg { color: var(--accent-color); } "
                           ".seek-probe-bg { color: var(--accent-bg-color); }")
    Gtk.StyleContext.add_provider_for_display(w.get_display(), probe, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    got = {}
    try:
        for scheme in (Adw.ColorScheme.FORCE_LIGHT, Adw.ColorScheme.FORCE_DARK):
            Adw.StyleManager.get_default().set_color_scheme(scheme)
            yield ("wait", 300)
            for where, parent in (("popover", w.main_pop), ("find bar", w.find_bar)):
                for cls in ("seek-probe-fg", "seek-probe-bg"):
                    lab = Gtk.Label(label="x")
                    lab.add_css_class(cls)
                    if parent is w.main_pop:
                        old = parent.get_child()
                        parent.set_child(lab)
                    else:
                        parent.append(lab)
                    c = lab.get_color()
                    got[(scheme.value_nick, where, cls[11:])] = tuple(round(v * 255) for v in (c.red, c.green, c.blue))
                    if parent is w.main_pop:
                        parent.set_child(old)
                    else:
                        parent.remove(lab)
    finally:
        Gtk.StyleContext.remove_provider_for_display(w.get_display(), probe)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.DEFAULT)
    grey = all(max(rgb) - min(rgb) <= 2 for rgb in got.values())
    check("accent_is_grey", grey and len(got) == 8, str(got))

    # -- loads put off until the rules are in don't come back for closed tabs
    sh = app.shield
    sh.ready = False  # as at launch, before the rules have loaded
    try:
        opened = w.open_tab(f"{BASE}/page2.html?deferred1", select=False)  # load waits
        slept_one = w.open_tab(f"{BASE}/page2.html?deferred2", select=False, lazy=True)
        w.select(slept_one)  # its wake waits
        waiting = len(sh._waiting)
        w.close_tab(opened)
        w.close_tab(slept_one)
    finally:
        sh._set_ready()  # the rules are in: what waited runs now
    yield ("wait", 500)
    check("deferred_skips_closed_tabs", waiting >= 2 and opened.view is None and slept_one.view is None
          and opened not in w.tabs and slept_one not in w.tabs,
          f"{waiting} waiting; views made for the closed tabs: {opened.view}, {slept_one.view}")

    # -- a slept tab, and a rebuilt one, give their web process back at once.
    # The tab's page holds 160 MB, which picks its process out from the
    # others it may come with (WebKit prewarms a spare one now and then).
    ended = {}
    for how in ("sleep", "rebuild"):
        base = web_pids()
        t = w.open_tab(f"{BASE}/heavy.html?{how}", select=False)
        yield ("until", lambda t=t: loaded(t)() and t.title == "Heavy 1", 10)
        yield ("wait", 500)
        rss = {p: rss_mb(p) for p in web_pids() - base}
        theirs = {p for p, mb in rss.items() if mb >= 150}
        unshared = not (t.kin is not None)
        if how == "sleep":
            t.sleep()
            yield ("until", lambda t=t: t.view is None, 5)
        else:
            t.rebuild_view()
        t0 = time.time()
        gone = yield ("until", lambda theirs=theirs: not (web_pids() & theirs), 2, 50)
        ended[how] = (unshared, rss, len(theirs) == 1 and gone, round(time.time() - t0, 3))
        if how == "rebuild":
            yield ("until", loaded(t), 10)
            w.close_tab(t)
    check("sleep_ends_web_process", all(u and ok for u, _r, ok, _t in ended.values()),
          "; ".join(f"{how}: unshared {u}, new web processes (pid: MB) {r}, the 160 MB one gone {ok} after {t} s"
                    for how, (u, r, ok, t) in ended.items()))

    # -- tabs sharing a web process (an opener and its popup) are slept, put
    # down and rebuilt like any other, never closed
    op, pp = yield from shared_pair(w, "page2.html?popup1", "sleep")
    pair = [op, pp] if pp is not None else [op]
    for t, more in zip(pair, ("opener2", "popup2")):  # one more history entry each
        t.view.load_uri(f"{BASE}/page2.html?{more}")
        yield ("until", loaded(t, more), 10)
    precondition = pp is not None and (op.kin is not None) and (pp.kin is not None)
    w.select(a)
    for t in pair:
        t.sleep()
    yield ("until", lambda: all(t.view is None for t in pair), 5)
    yield ("wait", 300)
    kept = all(t in w.tabs for t in pair)
    asleep = all(t.view is None for t in pair)
    woke = []
    for t in pair:
        w.select(t)
        yield ("until", lambda t=t: loaded(t)() and t.view.can_go_back(), 10)
        woke.append(bool(t.view and t.view.can_go_back() and t in w.tabs))
    check("shared_tab_sleeps_not_closes", precondition and kept and asleep and all(woke) and len(woke) == 2,
          f"opener and popup share a process {precondition}; after sleep both in the column {kept}, "
          f"asleep {asleep}; woke with back history {woke} at {[t.url for t in pair]}")

    op, pp = yield from shared_pair(w, "page2.html?popup2", "pin")
    precondition = pp is not None and (op.kin is not None)
    w.toggle_pin(op)
    w.select(op)
    key(w, Gdk.KEY_w, C)  # a pin is put down, not closed
    yield ("wait", 500)
    check("shared_pin_put_down", precondition and op in w.tabs and op.pinned and op.view is None
          and (pp is None or pp in w.tabs),
          f"shares a process {precondition}; after Ctrl+W: in the column {op in w.tabs}, pinned {op.pinned}, "
          f"view {op.view}; its popup kept {pp in w.tabs}")

    op, pp = yield from shared_pair(w, "page2.html?popup3", "block")
    precondition = pp is not None and (op.kin is not None) and (pp.kin is not None)
    on_host = [t for t in w.tabs if t.view is not None and "127.0.0.1" in t.url]
    old_views = {t: weakref.ref(t.view) for t in on_host}  # weak: the check needs them gone
    ended = set()
    for t in on_host:  # noted by id: a strong ref here would keep the view
        t.view.connect("web-process-terminated", lambda v, _r, i=id(t): ended.add(i))
    boxes = [watch_view(t.view) for t in (op, pp) if t is not None and t.view is not None]
    n = len(w.tabs)
    w.set_blocking("127.0.0.1", False)
    yield ("until", lambda: all(loaded(t)() for t in on_host if t in w.tabs), 10)
    yield from collected(boxes, timeout=2.0)
    # No orphan page: each old view of the pair is freed, blanked (cut off
    # from its tab, its page stopped) or had its web process ended.
    leftover = {t: old_views[t]() for t in (op, pp) if t is not None}
    states = {("opener" if t is op else "popup"): ("freed" if v is None else "ended" if id(t) in ended
              else v.get_uri() or "") for t, v in leftover.items()}
    del leftover
    freed = all(x in ("freed", "ended", "about:blank") for x in states.values())
    stayed = op in w.tabs and pp in w.tabs and len(w.tabs) == n
    rebuilt = [t.view is not None and t.view is not old_views[t]() and t.view.get_parent() is t.page for t in on_host]
    w.set_blocking("127.0.0.1", True)
    yield ("until", lambda: all(loaded(t)() for t in on_host if t in w.tabs), 10)
    del old_views
    check("set_blocking_shared_tab", precondition and stayed and freed and all(rebuilt),
          f"shares a process {precondition}; tabs {n} -> {len(w.tabs)}, opener and popup kept {stayed}; "
          f"their old views: {states}; every tab on the host rebuilt {sum(rebuilt)}/{len(rebuilt)}")

    # -- the popup closes: its opener, alone in its process now, is unshared
    op, pp = yield from shared_pair(w, "page2.html?popup5", "lone")
    before = ((op.kin is not None), pp is not None and (pp.kin is not None))
    if pp is not None:
        w.close_tab(pp)
    yield ("wait", 300)
    alive = yield ("js", op, "String(document.title)")
    check("lone_survivor_unshared", before == (True, True) and not (op.kin is not None) and op.kin is None
          and alive == '"Opener"',
          f"shared before {before}; after the popup closed: opener shares {(op.kin is not None)}, "
          f"group {op.kin}, page answers {alive}")

    # -- closing a window with shared tabs: nothing comes back into close_tab,
    # select or a wake, and no view is made after the tabs are let go
    w2 = app.new_window()
    w2.field.close()
    op2, pp2 = yield from shared_pair(w2, "page2.html?popup4", "winclose")
    lazy = w2.open_tab(f"{BASE}/page2.html?lazy", select=False, lazy=True)
    precondition = pp2 is not None and (op2.kin is not None) and (pp2.kin is not None)
    calls = []
    for name in ("close_tab", "select"):
        real = getattr(w2, name)
        setattr(w2, name, lambda *a, real=real, name=name, **k: (calls.append(name), real(*a, **k))[1])
    made = []
    for t in list(w2.tabs):
        real = t.make_view
        t.make_view = lambda *a, real=real, t=t, **k: (made.append(t.url), real(*a, **k))[1]
    sh = app.shield
    sh.ready = False
    try:
        spy_select = w2.__dict__.pop("select")  # the class's own select, to queue the lazy tab's wake
        w2.select(lazy)
        w2.select = spy_select
        calls.clear()
        queued = len(sh._waiting)
        w2.close()
    finally:
        sh._set_ready()
    yield ("wait", 1500)
    views = [t.view for t in (op2, pp2, lazy) if t is not None]
    check("window_close_no_reentry", precondition and queued >= 1 and not calls and not made
          and all(v is None for v in views) and w2 not in app.windows,
          f"shares a process {precondition}; {queued} queued waiting for the rules; calls after close: {calls}; "
          f"views made after: {made}; views left {[v is not None for v in views]}")
    del w2, views

    # -- closed_window_is_freed: a closed window that isn't the last is not kept alive
    fw = app.new_window()
    fw.field.close()
    fref = weakref.ref(fw)
    ftab = fw.open_tab(f"{BASE}/page2.html?freew", select=True)
    yield ("until", loaded(ftab), 10)
    fw.peek(f"{BASE}/page2.html?freewp", ftab)
    yield ("until", lambda: fw.peek_panel.tab is not None and loaded(fw.peek_panel.tab, "freewp")(), 10)
    fw.field.open("go")
    yield ("wait", 300)
    fw.close()
    del fw, ftab
    start = time.time()
    while fref() is not None and time.time() - start < 4:
        gc.collect()
        yield ("wait", 100)
    freed = fref() is None
    check("closed_window_is_freed", freed and w in app.windows,
          f"weakref to the closed window dead {freed}" +
          ("" if freed else f"; still held by {holders(fref())}"))

    w.close()
    yield ("wait", 500)


# -- the site card ------------------------------------------------------------------

def card_shot(w, card, name):
    """The window with the open site card over it, where it is on screen."""
    path = os.path.join(SHOTS, name + ".png")
    snap = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(w).snapshot(snap, w.get_width(), w.get_height())
    surf = card.get_surface()
    wx, wy = w.get_surface_transform()
    cx, cy = card.get_surface_transform()
    snap.save()
    snap.translate(Graphene.Point().init(surf.get_position_x() + cx - wx, surf.get_position_y() + cy - wy))
    Gtk.WidgetPaintable.new(card).snapshot(snap, card.get_width(), card.get_height())
    snap.restore()
    node = snap.to_node()
    tex = w.get_renderer().render_texture(node, Graphene.Rect().init(0, 0, w.get_width(), w.get_height()))
    tex.save_to_png(path)
    print("SHOT " + path, flush=True)
    return path


def menu_labels(model):
    out = []
    for i in range(model.get_n_items()):
        section = model.get_item_link(i, "section")
        for j in range(section.get_n_items() if section is not None else 0):
            v = section.get_item_attribute_value(j, "label", None)
            out.append(v.get_string() if v is not None else None)
    return out


def sitecard_phase(app):
    w = app.windows[0]
    w.field.close()
    yield ("until", lambda: app.shield.status.startswith("On"), 240)
    info(f"filter lists: {app.shield.status}")
    yield from site_card(app)


def layout_phase(app):
    """The layout and motion checks alone, and what else needs its window seen."""
    w = app.windows[0]
    w.field.close()
    vt = w.open_tab(f"{BASE}/video.html", select=True)
    yield ("until", loaded(vt), 15)
    yield ("wait", 1500)
    key(w, Gdk.KEY_p, C | S)
    yield ("until", lambda: app.float_window is not None, 5)
    check("video floats into its own window", app.float_window is not None and vt.floating)
    app.unfloat()
    yield ("wait", 300)
    askew = w.open_tab(f"{BASE}/askew.html", select=True)
    yield ("until", loaded(askew, "Askew"), 15)
    yield ("until", lambda: w.bar.film.get_visible(), 8)
    check("a page with a video has a button to float it", w.bar.film.get_visible())
    w.bar.film.emit("clicked")
    yield ("until", lambda: app.float_window is not None, 5)
    yield ("wait", 1200)
    spot = []
    askew.run("const r = document.querySelector('video').getBoundingClientRect(); [r.x, r.y, r.width - innerWidth, r.height - innerHeight].join()",
              lambda v: spot.append(v.to_string() if v is not None else None))
    yield ("until", lambda: spot, 5)
    check("the floating video fills its window, whatever the site put around it", bool(spot and spot[0]) and all(abs(float(n)) < 1 for n in spot[0].split(",")), str(spot))
    shot(app.float_window, "05-askew")
    check("the button brings it back", w.bar.film.get_visible() and "Back" in w.bar.film.get_tooltip_text())
    w.bar.film.emit("clicked")
    yield ("wait", 300)
    check("the video is home again", app.float_window is None and not askew.floating)
    t = w.open_tab(f"{BASE}/page2.html", select=True)
    yield ("until", loaded(t), 15)
    key(w, Gdk.KEY_f, C)
    w.find_bar.entry.set_text("again")
    yield ("until", lambda: bool(w.find_bar.count.get_label()), 5)
    check("find on page counts matches", "1 match" in w.find_bar.count.get_label(), w.find_bar.count.get_label())
    w.find_bar.close()
    yield from layout_and_motion(app)


def marks_phase(app):
    """The bookmark card, the bar, a folder as a group, all tabs, groups by site."""
    from seek import marks as M
    w = app.windows[0]
    w.field.close()
    marks = app.bookmarks
    t = w.open_tab(f"{BASE}/article.html", select=True)
    yield ("until", lambda: loaded(t)() and t.title, 10)
    news = marks.add_folder("News")

    # -- the card
    key(w, Gdk.KEY_d, C | S)
    yield ("wait", 500)
    pop = w._mark_card
    box = pop.card
    title, url, where, new = box.parts
    node = marks.find(t.url)
    check("Ctrl+Shift+D keeps the page and shows its card", pop.get_mapped() and node in marks.tree
          and title.get_text() == "The Quiet Article" and "Bookmarked" in texts(pop), str(texts(pop)))
    picture(pop, "80-card.png")
    title.set_text("Quiet")
    where.set_selected(1)
    box.save()
    yield ("wait", 400)
    check("its name and folder are kept", node["title"] == "Quiet" and marks.parent(node) is news and w._mark_card is None)
    p2 = w.open_tab(f"{BASE}/page2.html", select=True)
    yield ("until", lambda: loaded(p2)() and p2.title, 10)
    key(w, Gdk.KEY_d, C | S)
    yield ("wait", 400)
    check("the next page goes in the same folder", marks.parent(marks.find(p2.url)) is news)
    box = w._mark_card.card
    box.parts[2].set_selected(2)
    box.parts[3].set_text("Later")
    box.save()
    yield ("wait", 400)
    later = marks.parent(marks.find(p2.url))
    check("or in a new one, made there", later is not None and later["title"] == "Later" and later in marks.tree)
    key(w, Gdk.KEY_d, C | S)
    yield ("wait", 400)
    pop = w._mark_card
    check("a page that is kept shows its card", "In your bookmarks" in texts(pop) and len(marks.items()) == 2)
    next(b for b in walk(pop) if isinstance(b, Gtk.Button) and b.get_label() == "Remove").emit("clicked")
    yield ("wait", 400)
    check("Remove takes it out", marks.find(p2.url) is None and not later["children"])

    # -- the page: put in order by dragging
    for i in range(3):
        marks.add(f"M{i}", f"https://m{i}.example/", news)
    key(w, Gdk.KEY_o, C | S)
    yield ("wait", 500)
    page = w.active.native

    def names(f):
        return [n["title"] for n in f["children"]]

    def let_go(onto, n, low):
        drop = next(c for c in onto.observe_controllers() if isinstance(c, Gtk.DropTarget))
        return drop.emit("drop", f"mark:{n['id']}", 5.0, onto.get_height() * (0.9 if low else 0.1))

    def row(title):
        return next(x for x in walk(page) if getattr(x, "node", None) is not None and x.node["title"] == title)

    let_go(row("Quiet"), marks.find("https://m2.example/"), False)
    yield ("wait", 200)
    first = names(news)
    yield ("until", lambda: row("M1").get_height() > 0, 6)  # laid out late here
    let_go(row("M1"), marks.find("https://m2.example/"), True)
    yield ("wait", 200)
    check("bookmarks are put in order", first == ["M2", "Quiet", "M0", "M1"] and names(news) == ["Quiet", "M0", "M1", "M2"],
          f"{first} {names(news)}")
    head = next(x for x in walk(page) if isinstance(x, Gtk.Label) and x.get_label() == "Later").get_parent()
    let_go(head, marks.find("https://m0.example/"), False)
    yield ("wait", 200)
    check("and dropped in a folder", names(later) == ["M0"] and names(news) == ["Quiet", "M1", "M2"])
    shot(w, "81-page")

    # -- a folder as a group
    n = len(w.tabs)
    door = next(b for b in walk(page) if isinstance(b, Gtk.Button) and b.get_tooltip_text() == "Open them all in a group")
    door.emit("clicked")
    yield ("wait", 500)
    got = [x for x in w.tabs if x.group is not None and x.group.name == "News"]
    check("a folder opens as a group, only its first page loaded", len(got) == 3 and len(w.tabs) == n + 3 and w.active is got[0]
          and all(x.view is None and x.asleep for x in got[1:]), f"{[(x.url, x.asleep) for x in got]}")
    w._group_action(got[0].group, "close")
    yield ("wait", 400)

    # -- the bar
    key(w, Gdk.KEY_b, C | S)
    marks.add("Example", f"{BASE}/page2.html?bar")
    yield ("wait", 500)
    bar = w.marks_bar
    shown = [b.node["title"] for b in bar.line.items]
    b, c = bounds(bar, w.card), bounds(w.stack, w.card)
    check("the bar shows the top level, above the page", app.settings["bookmarks_bar"] and bar.get_mapped()
          and shown == ["News", "Later", "Example"] and b[1] < 50 and c[1] >= b[1] + b[3] - 1, f"{shown} {b} {c}")
    shot(w, "82-bar")
    w.select(t)
    count = len(w.tabs)
    bar.line.items[2].emit("clicked")
    yield ("until", loaded(t, "bar"), 8)
    check("a click opens it here", t.url.endswith("page2.html?bar") and len(w.tabs) == count, t.url)
    folder = bar.line.items[0]
    folder.popup()
    yield ("wait", 400)
    seen = texts(folder.get_popover())
    check("a folder drops its list", "Quiet" in seen and "Open All in a Group" in seen, str(seen))
    picture(folder.get_popover(), "83-bar-folder.png")
    folder.popdown()
    for i in range(30):
        marks.add(f"Number {i}", f"https://n{i}.example/")
    yield ("until", lambda: bar.line.fit > 3, 6)
    fit = bar.line.fit
    more = bar.line.more
    check("what doesn't fit is behind »", 3 < fit < 33 and more.get_child_visible()
          and w.root.get_width() <= 1280, f"{fit} of {len(bar.line.items)}")
    more.popup()
    yield ("wait", 400)
    check("and listed there", len([x for x in texts(more.get_popover()) if x.startswith("Number")]) == 33 - fit)
    more.popdown()
    menu = bar._right(bar.line.items[2], marks.tree[2])
    yield ("wait", 300)
    check("a right click has its menu", "Edit…" in texts(menu) and "Hide This Bar" in texts(menu))
    menu.popdown()
    key(w, Gdk.KEY_b, C | S)
    yield ("wait", 200)
    check("Ctrl+Shift+B puts it away, and it lets go", not bar.get_visible() and bar._changed not in marks.watchers)

    # -- all tabs
    pages_ = [x for x in w.tabs if x.url.startswith("http")]
    d = w.bookmark_all()
    yield ("wait", 400)
    d.name.set_text("Session")
    d.emit("response", "save")
    d.force_close()
    kept = next(f for f, _p in marks.folders() if f["title"] == "Session")
    check("all tabs are kept in a folder", [x["url"] for x in kept["children"]] == [x.url for x in pages_], str(kept))
    yield ("wait", 400)

    # -- groups by site
    urls = ("https://www.example.com/a", "https://two.test/", "https://mail.example.com/b", "https://three.test/")
    a, b1, c1, d1 = (w.open_tab(u, select=False, title=u, lazy=True) for u in urls)
    key(w, Gdk.KEY_s, C | Gdk.ModifierType.ALT_MASK)
    yield ("wait", 700)
    check("tabs are grouped by site", a.group is not None and a.group is c1.group and a.group.name == "example.com"
          and b1.group is None and d1.group is None and w.tabs.index(c1) == w.tabs.index(a) + 1,
          f"{[(x.url, x.group and x.group.name) for x in w.tabs]}")
    e = w.open_tab("https://example.com/late", select=False, title="late", lazy=True)
    e.group = None
    w.group_by_site()
    check("a later one joins its site's group", e.group is not None and e.group is a.group)
    shot(w, "84-by-site")
    w.ungroup_all()
    check("and all come apart again", all(x.group is None for x in w.tabs if not x.pinned))
    app.settings["group_links"] = True
    w.select(p2)
    link = w.open_from(f"{BASE}/article.html?link", p2)
    check("a link opened behind its page is grouped with it", link.group is not None and link.group is p2.group
          and w.active is p2, f"{link.group and link.group.name}")
    app.settings["group_links"] = False
    yield ("wait", 300)


def strip_phase(app):
    """The tabs on each side of the window: placed, folded, highlighted."""
    from seek.groups import Group
    w = app.windows[0]
    w.field.close()
    col = w.column
    tabs = [w.open_tab(f"{BASE}/{'article' if i % 2 else 'page2'}.html?s{i}", select=(i == 0)) for i in range(6)]
    yield ("until", lambda: all(loaded(t)() and t.title for t in tabs), 20)
    pin = w.open_tab(f"{BASE}/article.html?pin", pinned=True, select=False)
    yield ("until", loaded(pin), 10)
    group = Group("Trip", 2)
    w.put_in(tabs[2], group)
    w.put_in(tabs[3], group)

    def highlight_on(t):
        h, r = bounds(col.highlight, w), bounds(col._slots[t].child, w)
        return h and r and all(abs(a - b) <= 1.5 for a, b in zip(h, r)), f"highlight {h}, row {r}"

    def settled():
        return not any(animating(x, n) for x, n in (
            (col.highlight, "margin-top"), (col.highlight, "margin-start"), (col, "offset"),
            *((s, "room") for s in col._slots.values())))

    names = {"left": "70-left", "right": "71-right", "top": "72-top", "bottom": "73-bottom"}
    for side in ("top", "bottom", "right", "left"):
        app.settings["sidebar_side"] = side
        w.set_column_side(side)
        w.select(tabs[3])
        yield ("wait", 400)
        yield ("until", settled, 6)
        yield ("wait", 60)
        c, card = bounds(col, w), bounds(w.card, w)
        W, H = w.root.get_width(), w.root.get_height()
        placed = {"left": c[0] == 0 and card[0] >= c[2], "right": abs(c[0] + c[2] - W) < 1 and card[0] + card[2] <= c[0],
                  "top": c[1] == 0 and c[3] < 60 and card[1] >= c[3] and c[2] == W,
                  "bottom": abs(c[1] + c[3] - H) < 1 and c[3] < 60 and card[1] + card[3] <= c[1]}[side]
        on, said = highlight_on(tabs[3])
        check(f"{side}: placed, the highlight on the tab", placed and on, f"column {c}, card {card}; {said}")
        shot(w, names[side])
        inside = w.bar if side == "bottom" else col
        ctl = bounds(col.controls, w)
        check(f"{side}: the window's buttons are there", col.controls.is_ancestor(inside) and col.controls.get_mapped()
              and ctl[2] >= 50 and w.bar.get_visible(), f"{ctl}")
        w.select(tabs[5])
        yield ("wait", 400)
        yield ("until", settled, 6)
        yield ("wait", 60)
        on, said = highlight_on(tabs[5])
        check(f"{side}: the highlight glides along", on, said)
        w.move_active(-1)
        yield ("wait", 400)
        yield ("until", settled, 6)
        yield ("wait", 60)
        on, said = highlight_on(tabs[5])
        check(f"{side}: a tab moved, the highlight with it", on, said)
        w.open_site_card(tabs[5], col.anchor_for(tabs[5]))
        yield ("wait", 400)
        check(f"{side}: the site card opens from the tab", w.site_card_open())
        w.close_site_card()
        yield ("wait", 300)
        col.fold_button.emit("clicked")
        yield ("wait", 500)
        check(f"{side}: collapsed, the page has the window", w.folded and bounds(w.card, w)[2] >= W - 20
              and bounds(w.card, w)[3] >= H - 20, f"{bounds(w.card, w)}")
        near = 20 if col.across else 10
        at = {"left": (near, 300), "right": (W - near, 300), "top": (300, near), "bottom": (300, H - near)}[side]
        w._edge.emit("motion", float(at[0]), float(at[1]))
        yield ("wait", 250)
        check(f"{side}: collapsed from there, it stays away", not w.column_shown)
        w._edge.emit("motion", W / 2, H / 2)
        yield ("wait", 150)
        w._edge.emit("motion", float(at[0]), float(at[1]))
        check(f"{side}: near the edge, not at once", not w.column_shown)
        yield ("wait", 170)
        check(f"{side}: but once the pointer stays", w.column_shown)
        w._grace.stop()
        w._slide(False)
        yield ("wait", 500)
        if col.across:
            spot = lambda d: (300.0, float(d if side == "top" else H - d))  # noqa: E731
            w._edge.emit("motion", *spot(300))
            yield ("wait", 20)
            w._edge.emit("motion", *spot(90))
            check(f"{side}: a quick move towards it, and it's out before the edge", w.column_shown)
            w._grace.stop()
            w._slide(False)
            yield ("wait", 500)
            w._edge.emit("motion", *spot(118))
            yield ("wait", 200)
            w._edge.emit("motion", *spot(100))
            yield ("wait", 200)
            check(f"{side}: a slow one that near leaves the page alone", not w.column_shown)
            w.maximize()
            yield ("wait", 300)
            H = w.root.get_height()
            w._edge.emit("motion", *spot(300))
            yield ("wait", 20)
            w._edge.emit("motion", *spot(130))
            w._edge.emit("leave")
            yield ("wait", 500)
            check(f"{side}: overshooting onto the desktop's bar shows it, and it waits", w.column_shown)
            yield ("wait", 1200)
            check(f"{side}: but not for ever", not w.column_shown)
        x, y = {"left": (1, 300), "right": (W - 1, 300), "top": (300, 1), "bottom": (300, H - 1)}[side]
        w._edge.emit("motion", float(x), float(y))

        def out():  # looked at as it goes: a real pointer over the window soon sends it back
            w._grace.stop()
            c = bounds(col, w)
            return w.column_shown and {"left": c[0] == 0, "right": abs(c[0] + c[2] - W) < 1, "top": c[1] == 0,
                                       "bottom": abs(c[1] + c[3] - H) < 1}[side]

        yield ("until", out, 5, 20)
        check(f"{side}: the edge brings it out", out(), f"{bounds(col, w)}")
        if side == "top":
            shot(w, "74-top-over")
        w._over_column.emit("leave")
        yield ("wait", 400)
        yield ("until", settled, 6)
        yield ("wait", 60)
        check(f"{side}: and it goes again", not w.column_shown)
        col.fold_button.emit("clicked")
        yield ("wait", 500)
        check(f"{side}: kept open again", not w.folded and col.get_parent() is w.box)

    # -- many tabs in a strip: narrower, then scrolled, the one in front in sight
    app.settings["sidebar_side"] = "top"
    w.set_column_side("top")
    more = [w.open_tab("", select=False, title=f"Tab {i}", lazy=True) for i in range(24)]
    yield ("wait", 400)
    yield ("until", settled, 6)
    yield ("wait", 60)
    w.select(more[-1])
    yield ("wait", 400)
    yield ("until", settled, 6)
    yield ("wait", 60)
    on, said = highlight_on(more[-1])
    r = bounds(col._slots[more[-1]].child, w)
    check("top: thirty tabs, the last one in sight", on and col.pitch == 104 and r[0] >= 0 and r[0] + r[2] <= w.root.get_width(),
          f"pitch {col.pitch}, {said}")
    shot(w, "75-top-many")
    for t in more:
        w.close_tab(t, really=True)
    yield ("wait", 400)
    yield ("until", settled, 6)
    yield ("wait", 60)
    check("top: room again as they close", col.pitch > 100, f"pitch {col.pitch}")
    w.set_default_size(800, 600)
    yield ("wait", 400)
    yield ("until", settled, 6)
    yield ("wait", 60)
    narrow = col.pitch
    on, said = highlight_on(w.active)
    check("top: narrower with the window", on and narrow < 200, f"pitch {narrow}; {said}")
    app.settings["sidebar_side"] = "left"
    w.set_column_side("left")
    w.close()


def site_card(app):
    style = Adw.StyleManager.get_default()
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    w = app.new_window()
    d = w.show_shortcuts()
    yield ("wait", 700)
    shot(w, "18-shortcuts")
    cut = [x.get_label() for x in walk(d) if isinstance(x, Gtk.Label) and x.get_layout().is_ellipsized()
           or isinstance(x, Gtk.Label) and x.get_layout().get_line_count() > 1]
    check("shortcuts_sheet_fits", not cut, f"labels cut off or wrapped: {cut}")
    d.force_close()
    yield ("wait", 400)
    w.set_default_size(1280, 820)
    w.field.close()
    col = w.column
    a = w.open_tab(f"{BASE}/article.html?card", select=True)
    b = w.open_tab(f"{BASE}/page2.html?card", select=False)
    yield ("until", lambda: loaded(a)() and loaded(b)(), 15)
    yield ("wait", 600)
    lazy = w._site_card is None

    def is_open(tab=None):
        c = w._site_card
        return bool(c is not None and c.is_open() and c.get_mapped() and (tab is None or c.tab is tab))

    # -- site_card_opens: the four ways, and the three ways it goes
    ways, goes = {}, {}
    col.site_button.emit("clicked")  # 1. the site at the column's foot
    yield ("until", lambda: is_open(a), 3)
    ways["foot"] = is_open(a)
    key(w, Gdk.KEY_Escape)
    goes["esc"] = not is_open()
    sbin = col._slots[a].child  # 2. a click on the tab you're on
    click = controller(sbin, Gtk.GestureClick)
    click.get_current_button = lambda: 1
    click.emit("pressed", 1, 20.0, 14.0)
    click.emit("released", 1, 20.0, 14.0)
    yield ("until", lambda: is_open(a), 3)
    ways["row"] = is_open(a) and w.active is a
    press = controller(w, Gtk.GestureClick)
    w._on_window_press(press, 1, 900.0, 500.0)  # a press on the page
    goes["outside"] = not is_open()
    click.emit("pressed", 1, 20.0, 14.0)
    click.emit("released", 1, 20.0, 14.0)
    yield ("until", lambda: is_open(a), 3)
    w._on_window_press(press, 1, *[v + 5 for v in bounds(sbin, w)[:2]])  # on the row that opened it:
    kept = is_open(a)                                                   # its own click decides
    click.emit("released", 1, 20.0, 14.0)
    goes["row again"] = kept and not is_open()
    del click.get_current_button
    labels = menu_labels(col.tab_menu(b))  # 3. the tab menu's Site Information…
    col._menu_tab = b
    col._on_menu_action(None, GLib.Variant.new_string("site-info"))
    yield ("until", lambda: is_open(b), 3)
    ways["menu"] = labels[:1] == ["Site Information…"] and is_open(b) and w.active is b
    key(w, Gdk.KEY_i, C)  # Ctrl+I again: it goes
    goes["ctrl+i again"] = not is_open()
    w.select(a)
    key(w, Gdk.KEY_i, C)  # 4. Ctrl+I
    yield ("until", lambda: is_open(a), 3)
    ways["ctrl+i"] = is_open(a)
    card = w._site_card
    card.actions["find"].emit("clicked")  # an action runs: the card goes first
    yield ("until", lambda: not is_open() and w.find_bar.get_visible(), 5)
    goes["action"] = not is_open() and w.find_bar.get_visible()
    w.find_bar.close()
    # The field keeps its caret while the card is up, and Escape is the card's first.
    w.field.open("go")
    yield ("wait", 200)
    key(w, Gdk.KEY_i, C)
    yield ("wait", 400)
    focus = w.get_focus()
    field_kept = bool(is_open(a) and w.field.get_visible() and focus is not None
                      and (focus is w.field.entry or focus.is_ancestor(w.field.entry)))
    key(w, Gdk.KEY_Escape)
    field_kept = field_kept and not is_open() and w.field.get_visible()
    w.field.close()
    check("site_card_opens",
          lazy and all(ways.values()) and len(ways) == 4 and all(goes.values()) and field_kept,
          f"built at first open {lazy}; opened by {ways}; went on {goes}; tab menu {labels}; "
          f"address field kept its focus {field_kept}")

    # -- Ctrl+P: the print dialog, for the page (the card's Print too)
    printed = []
    w.print_page = lambda tab=None: printed.append(tab or w.page_tab())
    key(w, Gdk.KEY_p, C)
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(a), 3)
    card.actions["print"].emit("clicked")
    yield ("wait", 300)
    del w.print_page
    check("print_key", printed == [a, a] and not is_open(), f"printed {printed}")

    # -- site_card_zoom_remembered
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(a), 3)
    card.zoom_in.emit("clicked")
    z1, label, still = round(a.view.get_zoom_level(), 2), card.zoom_reset.get_label(), is_open(a)
    stored = storage.read_json(storage.ZOOM_FILE, {}).get("127.0.0.1")
    key(w, Gdk.KEY_Escape)
    a.view.reload()
    yield ("wait", 300)
    yield ("until", loaded(a), 10)
    z2 = round(a.view.get_zoom_level(), 2)
    c = w.open_tab(f"{BASE}/page2.html?zoom2", select=True)
    yield ("until", loaded(c), 10)
    z3 = round(c.view.get_zoom_level(), 2)
    d = w.open_tab(f"http://localhost:{PORT}/page2.html?zoom3", select=True)
    yield ("until", loaded(d), 10)
    z4 = round(d.view.get_zoom_level(), 2)
    w.select(a)
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(a), 3)
    card.zoom_reset.emit("clicked")
    z5, label5 = round(a.view.get_zoom_level(), 2), card.zoom_reset.get_label()
    left = storage.read_json(storage.ZOOM_FILE, {})
    key(w, Gdk.KEY_Escape)
    w.close_tab(c)
    w.close_tab(d)
    check("site_card_zoom_remembered",
          (z1, label, stored, z2, z3, z4, z5, label5) == (1.1, "110%", 1.1, 1.1, 1.1, 1.0, 1.0, "100%")
          and still and "127.0.0.1" not in left,
          f"+ gave {z1} ({label}, card still up {still}), zoom.json {stored}; after reload {z2}; "
          f"another tab on the site {z3}; another site {z4}; the % reset it to {z5} ({label5}), zoom.json {left}")

    # -- site_card_blocking_toggle
    w.select(a)
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(a), 3)
    rules = card.rules_label.get_label()
    was_on = card.blocking.get_active()
    card.blocking.set_active(False)
    yield ("wait", 300)
    yield ("until", loaded(a), 10)
    yield ("wait", 600)
    off_ad = yield ("js", a, "String(window.adLoaded)")
    off = app.shield.is_allowed("127.0.0.1")
    card_up = is_open(a)
    card.blocking.set_active(True)
    yield ("wait", 300)
    yield ("until", loaded(a), 10)
    yield ("wait", 600)
    on_ad = yield ("js", a, "String(window.adLoaded)")
    on = not app.shield.is_allowed("127.0.0.1")
    key(w, Gdk.KEY_Escape)
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(a), 3)
    shows_on = card.blocking.get_active()
    key(w, Gdk.KEY_Escape)
    check("site_card_blocking_toggle",
          was_on and off and off_ad == '"true"' and card_up and on and on_ad == '"undefined"' and shows_on
          and re.match(r"^[\d,]+ rules$", rules) is not None,
          f"switch on at first {was_on}, rule count {rules!r}; off: site allowed {off}, ad {off_ad}, "
          f"card still up {card_up}; on again: blocking {on}, ad {on_ad}, switch shows it {shows_on}")

    # -- site_card_insecure_wording
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(a), 3)
    http = (card.connection_label.get_label(), card.lock.has_css_class("unsafe"),
            card.lock.get_icon_name(), card.name_label.get_label(), card.host_label.get_label())
    key(w, Gdk.KEY_Escape)
    f = w.open_tab(GLib.filename_to_uri(os.path.join(HERE, "site", "page2.html")), select=True)
    yield ("until", loaded(f), 10)
    foot = col.site_button.get_visible()
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(f), 3)
    own = (card.connection_label.get_label(), card.lock.has_css_class("file"), "blocking" in card.sections,
           card.name_label.get_label())
    key(w, Gdk.KEY_Escape)
    w.close_tab(f)
    check("site_card_insecure_wording",
          http == ("Not secure: anyone on the network can see what you send", True, "channel-insecure-symbolic",
                   "The Quiet Article", f"127.0.0.1:{PORT}")
          and own == ("Your own file", True, False, "page2.html") and foot,
          f"http page: {http}; file page: {own}; the column's foot shows the file {foot}")

    # -- site_card_permissions_forget (stand-in requests for localhost)
    host = "localhost"
    L = w.open_tab(f"http://{host}:{PORT}/article.html?perm", select=True)
    yield ("until", loaded(L), 10)
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(L), 3)
    hidden_when_none = "permissions" not in card.sections
    key(w, Gdk.KEY_Escape)
    answers = []
    store = w.profile.permissions

    def ask(kind, what):
        return permissions.ask(L, host, what, [kind], lambda: answers.append(f"{kind} allow"),
                               lambda: answers.append(f"{kind} deny"))

    def respond(response):
        dialog = w.get_visible_dialog()
        if dialog is None:
            return False
        dialog.emit("response", response)  # as its button does; the button closes it too
        dialog.force_close()
        return True

    ask("location", "know your location")
    asked = yield ("until", lambda: w.get_visible_dialog() is not None, 5)
    respond("yes")
    yield ("until", lambda: w.get_visible_dialog() is None, 3)
    ask("location", "know your location")  # answered: not asked again
    not_asked = w.get_visible_dialog() is None
    ask("camera", "use your camera")
    yield ("until", lambda: w.get_visible_dialog() is not None, 5)
    respond("no")
    yield ("until", lambda: w.get_visible_dialog() is None, 3)
    remembered = store.of(host)
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(L), 3)
    rows = list(card.forget_buttons) if "permissions" in card.sections else []
    card.forget_buttons["location"].emit("clicked")
    after_forget = (store.of(host), "permissions" in card.sections, list(card.forget_buttons), is_open(L))
    key(w, Gdk.KEY_Escape)
    ask("location", "know your location")  # forgotten: asked again
    again = yield ("until", lambda: w.get_visible_dialog() is not None, 5)
    w.get_visible_dialog().force_close()  # dismissed: denied, not remembered
    yield ("until", lambda: w.get_visible_dialog() is None, 3)
    check("site_card_permissions_forget",
          hidden_when_none and asked and not_asked and again
          and remembered == [("camera", False), ("location", True)] and rows == ["camera", "location"]
          and after_forget == ([("camera", False)], True, ["camera"], True)
          and answers == ["location allow", "location allow", "camera deny", "location deny"]
          and store.of(host) == [("camera", False)],
          f"section hidden with none {hidden_when_none}; asked {asked}; second ask answered alone {not_asked}; "
          f"remembered {remembered}; card rows {rows}; after Forget (store, section, rows, card up) {after_forget}; "
          f"asked again {again}; answers {answers}; left {store.of(host)}")

    # -- site_card_unhide_one (localhost: the other checks' hidden things stay as they are)
    sels = ["nav", "h1", "aside"]
    app.hidden[host] = list(sels)
    storage.write_json(storage.HIDDEN_FILE, app.hidden)
    app.content.apply_hidden(app.hidden)
    L.view.reload()
    yield ("wait", 300)
    yield ("until", loaded(L), 10)
    yield ("wait", 300)
    shows = ("[" + ",".join(f"getComputedStyle(document.querySelector({json.dumps(x)})).display" for x in sels)
             + "].join(' ')")
    before = yield ("js", L, shows)
    key(w, Gdk.KEY_i, C)
    yield ("until", lambda: is_open(L), 3)
    count = card.hidden_label.get_label()
    card.hidden_toggle.emit("clicked")
    names = [r.get_first_child().get_label() for r in card.hidden_rows]
    listed = card.hidden_list.get_visible()
    for r in card.hidden_rows:  # the real mouse may rest on one, and show that instead
        r.set_can_target(False)
    yield ("wait", 100)
    hover = controller(card.hidden_rows[0], Gtk.EventControllerMotion)
    hover.emit("enter", 10.0, 10.0)
    yield ("wait", 500)
    hovering = yield ("js", L, "getComputedStyle(document.querySelector('nav')).display + ' ' + "
                               "(document.querySelector('[data-seek-outline]') || {children: []}).children.length")
    hover.emit("leave")
    yield ("wait", 400)
    left_alone = yield ("js", L, "getComputedStyle(document.querySelector('nav')).display + ' ' + "
                                 "!!document.querySelector('[data-seek-outline]')")
    card.hidden_rows[1].back.emit("clicked")  # Bring back the heading
    yield ("wait", 500)
    after = yield ("js", L, shows)
    kept = (app.hidden.get(host), storage.read_json(storage.HIDDEN_FILE, {}).get(host),
            card.hidden_label.get_label(), is_open(L), card.hidden_list.get_visible())
    check("site_card_unhide_one",
          before == '"none none none"' and count == "3 things hidden on this site" and listed
          and names == ["Navigation", "Heading", "Side panel"]
          and hovering == '"block 1"' and left_alone == '"none false"'
          and after == '"none block none"'
          and kept == (["nav", "aside"], ["nav", "aside"], "2 things hidden on this site", True, True),
          f"before {before}; card says {count!r}, lists {names} (open {listed}); hovering the first row: "
          f"{hovering} (display, outlines); after: {left_alone}; after Bring back on the heading, no reload: "
          f"{after}; kept {kept}")

    # -- screenshots: the card with everything on it, light and dark
    yield ("wait", 700)
    card_shot(w, card, "site-card-light")
    style.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    yield ("wait", 500)
    card_shot(w, card, "site-card-dark")
    style.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    yield ("wait", 300)

    # Bring back all: the rest come back, and the list goes.
    card.bring_back_all.emit("clicked")
    yield ("wait", 400)
    all_back = yield ("js", L, shows)
    gone = host not in app.hidden and "hidden" not in card.sections
    key(w, Gdk.KEY_Escape)
    store.forget(host, "camera")
    check("site_card_bring_back_all", all_back == '"block block block"' and gone,
          f"after Bring back all: {all_back}; list gone {gone}")
    style.set_color_scheme(Adw.ColorScheme.DEFAULT)
    w.close()
    yield ("wait", 500)


# -- restore ----------------------------------------------------------------------

def restore(app):
    w = app.windows[0]
    check("session restored", len(w.tabs) == 3, str([t.url for t in w.tabs]))
    check("pin restored as a pin", w.tabs[0].pinned)
    awake = [t for t in w.tabs if t.view is not None]
    col = w.column
    check("restore_keeps_fold",
          w.folded and col.get_parent() is w.root and col.props.offset == -col.width and col.has_css_class("over"),
          f"folded {w.folded}; column in the overlay {col.get_parent() is w.root}; "
          f"offset {col.props.offset} (width {col.width})")
    check("only the front tab loads at launch", len(awake) == 1 and awake[0] is w.active,
          f"{len(awake)} awake: {[t.url for t in awake]}; front {w.active.url}")
    yield ("until", loaded(w.active), 10)
    check("front tab shows its page", w.active.title != "", w.active.title)
    w.select(w.tabs[0])
    yield ("until", loaded(w.tabs[0]), 10)
    check("restored tab keeps its history", w.tabs[0].view.can_go_forward() or w.tabs[0].view.can_go_back())
    shot(w, "09-restored")


def gtk3(app):
    """tests/site/gtk3-session.json: written by the GTK 3 build, its remote tabs
    since pointed at local pages (their state blobs, which named the remote
    pages, dropped). The front tab is the pinned article, whose GTK 3 state
    carries four back/forward entries."""
    w = app.windows[0]
    titles = [t.title for t in w.tabs]
    awake = [i for i, t in enumerate(w.tabs) if t.view is not None]
    states = [bool(t.session_record()["state"]) for t in w.tabs]
    front = w.active
    ok = yield ("until", lambda: front.view is not None and not front.view.is_loading()
                and f"127.0.0.1:{PORT}/article.html" in (front.view.get_uri() or ""), 15)
    yield ("wait", 500)
    hist = front.view.get_back_forward_list().get_length() if front.view else 0
    shot(w, "16-gtk3-restored")
    check("restore_from_gtk3_session",
          len(w.tabs) == 6 and w.tabs[0].pinned and titles[0] == "The Quiet Article"
          and front is w.tabs[0] and awake == [0] and ok and states[:3] == [True] * 3 and hist >= 2,
          f"{len(w.tabs)} tabs {[x[:14] for x in titles]}; pinned {[t.pinned for t in w.tabs]}; "
          f"front {w.tabs.index(front)}; awake at launch {awake}; GTK 3 states {states}; front loaded {ok} "
          f"({front.view.get_uri() if front.view else None}) with {hist} back/forward entries")


# -- frames -----------------------------------------------------------------------

def frames(app):
    w = app.windows[0]
    w.field.close()
    col = w.column
    info(f"backend {type(w.get_display()).__name__}, renderer {type(w.get_renderer()).__name__}")
    tabs = [w.open_tab(f"{BASE}/page2.html?f{i}", select=(i == 0)) for i in range(12)]
    yield ("until", lambda: all(loaded(t)() for t in tabs), 20)
    for t in tabs:  # every page has been in front once, as in use
        w.select(t)
        yield ("wait", 120)
    yield ("wait", 1000)
    log = FrameLog(w)
    out = {"glide": [], "fold-out": [], "fold-in": []}
    walls = {k: [] for k in out}
    per = {k: [] for k in out}

    # The compositor stops a window it hides (covered, on another workspace)
    # from painting, and says so: such a run has no frames to measure.
    hidden = {k: 0 for k in out}

    def suspended():
        surface = w.get_surface()
        return bool(surface is not None and surface.get_state() & Gdk.ToplevelState.SUSPENDED)

    def take(kind):
        g, wg = log.stop(), log.wall_gaps()
        out[kind] += g
        walls[kind] += wg
        per[kind].append([round(x, 1) for x in g])
        hidden[kind] += suspended()

    timeouts = []

    def wait_done(kind, pred):
        ok = yield ("until", pred, 3, 10)
        if not ok:
            timeouts.append(kind)

    w.select(tabs[0])  # the glides go 0 -> 11 -> 0 ...
    yield ("wait", 800)
    for i in range(10):
        log.start()
        w.select(tabs[11] if i % 2 == 0 else tabs[0])
        yield from wait_done("glide", lambda: not animating(col.highlight, "margin-top"))
        take("glide")
        yield ("wait", 300)

    # The slide in starts after the grace: its log starts with its animation
    # and ends with it (the spring's done).
    real = motion.animate
    slid_in = []

    def animate(widget, target, to, kind, **kw):
        if widget is col and target.get_pspec().get_name() == "offset" and kind == "in":
            log.start()
            return real(widget, target, to, kind, done=lambda: slid_in.append(
                (log.stop(), log.wall_gaps())), **kw)
        return real(widget, target, to, kind, **kw)

    motion.animate = animate
    try:
        key(w, Gdk.KEY_s, C)
        yield ("wait", 1500)
        for i in range(3):
            log.start()
            w._edge.emit("motion", 1.0, 300.0)
            yield from wait_done("fold-out", lambda: not animating(col, "offset"))
            take("fold-out")
            slid_in.clear()
            yield ("wait", 400)
            w._over_column.emit("leave")
            yield ("wait", 200)
            yield from wait_done("fold-in", lambda: bool(slid_in))
            g, wg = slid_in[0] if slid_in else ([], [])
            hidden["fold-in"] += suspended()
            out["fold-in"] += g
            walls["fold-in"] += wg
            per["fold-in"].append([round(x, 1) for x in g])
            yield ("wait", 600)
    finally:
        motion.animate = real
    key(w, Gdk.KEY_s, C)

    for kind in out:
        g = out[kind]
        info(f"frames {kind}: {len(g)} gaps, p95 {p95(g):.1f} ms, longest {max(g, default=0):.1f} ms; "
             f"wall clock at after-paint: p95 {p95(walls[kind]):.1f}, longest {max(walls[kind], default=0):.1f}")
        info(f"  per run: {per[kind]}")
    if any(hidden.values()):
        info(f"the compositor had the window hidden (suspended) at the end of {hidden} runs: "
             "those painted no frames, or few")
    glide = out["glide"]
    fold = out["fold-out"] + out["fold-in"]
    # Enough frames in every run: a glide (~0.5 s) paints about 27, a fold
    # cycle (out ~0.14 s, then in ~0.35 s) about 28; a slide out alone, on
    # its 0.14 s spring, about 8.
    short_glides = [len(g) for g in per["glide"] if len(g) < MIN_GAPS]
    cycles = [len(o) + len(i) for o, i in zip(per["fold-out"], per["fold-in"])]
    short_folds = [n for n in cycles if n < MIN_GAPS] + [len(o) for o in per["fold-out"] if len(o) < MIN_OUT_GAPS]
    check("frames_glide", len(per["glide"]) == 10 and not short_glides and "glide" not in timeouts
          and max(glide, default=99) <= FRAME_LIMIT,
          f"{len(glide)} gaps over 10 glides (fewest in one {min(map(len, per['glide']), default=0)}); "
          f"p95 {p95(glide):.1f} ms; longest {max(glide, default=0):.1f} ms; timeouts {timeouts.count('glide')}")
    check("frames_fold", len(cycles) == 3 and not short_folds and not {"fold-out", "fold-in"} & set(timeouts)
          and max(fold, default=99) <= FRAME_LIMIT,
          f"{len(fold)} gaps over 3 slides out and in (per cycle {cycles}, per slide out "
          f"{[len(o) for o in per['fold-out']]}); p95 {p95(fold):.1f} ms; longest {max(fold, default=0):.1f} ms; "
          f"timeouts {[t for t in timeouts if t != 'glide']}")
    every = glide + fold
    print(f"frames: longest {max(every, default=0):.1f} ms, p95 {p95(every):.1f} ms", flush=True)
    with open(os.path.join(SHOTS, "frames.json"), "w") as f:
        json.dump({"gaps": out, "wall": walls}, f)


# -- memory -------------------------------------------------------------------------

from seek import memory, shield  # noqa: E402


def tree_mb():
    """(this process, everything it started) in MB, shared pages split."""
    me, parent = os.getpid(), {}
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            parent[int(p)] = int(open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()[1])
        except OSError:
            pass
    ours = {me}
    while True:
        more = {p for p, up in parent.items() if up in ours} - ours
        if not more:
            break
        ours |= more
    return memory.pss_mb(), sum(memory.pss_mb(p) for p in ours)


def memory_phase(app):
    w = app.windows[0]
    w.field.close()
    tab = w.open_tab("about:blank")
    yield ("wait", 8000)
    window, total = tree_mb()
    # A guard, not the goal (95 and 175): most of it is the graphics drivers.
    check("memory_at_rest", window <= 125 and total <= 240,
          f"window process {window:.0f} MB (at most 125), everything {total:.0f} MB (at most 240)")

    # New lists: downloaded, converted and compiled, all outside this process.
    sh = app.shield
    when, count, _mark = shield.read_stamp()
    shield.STAMP.write_text(f"{when} {count} changed")
    old = dict(sh.filters)
    sh.refresh()
    ok = yield ("until", lambda: not sh._refreshing, 120)
    yield ("wait", 1000)
    after = memory.pss_mb()
    check("memory_after_refresh", ok and all(sh.filters[g] is not old[g] for g in shield.GROUPS)
          and after - window <= 15, f"window process {window:.0f} -> {after:.0f} MB (at most 15 more); {sh.status}")
    left = [p.name for p in shield.ROOT.glob("rules-*.json")]
    check("converted_rules_deleted", not left, str(left))

    # Short of memory: every idle tab sleeps, but not one with words typed in it.
    tabs = [w.open_tab(f"{BASE}/page2.html?m{i}", select=False) for i in range(4)]
    typing = tabs[3]
    yield ("until", lambda: all(loaded(t)() for t in tabs), 15)
    w.select(typing)
    typing.view.grab_focus()
    yield ("js", typing, "document.body.insertAdjacentHTML('beforeend', '<textarea id=t></textarea>');"
                         "document.getElementById('t').focus(); document.execCommand('insertText', false, 'words')")
    w.select(tab)
    yield ("wait", 300)
    app.sleeper.on_low_memory(None, Gio.MemoryMonitorWarningLevel.LOW)
    yield ("wait", 1000)
    early = [t.view is None for t in tabs]
    app.sleeper.on_low_memory(None, Gio.MemoryMonitorWarningLevel.CRITICAL)
    yield ("until", lambda: all(t.view is None for t in tabs[:3]), 10)
    yield ("until", lambda: not app.sleeper.busy, 10)
    check("sleep_under_pressure", not any(early) and all(t.view is None for t in tabs[:3])
          and typing.view is not None and tab.view is not None,
          f"on a warning, asleep after a second's idling: {sum(early)}; critical: {sum(t.view is None for t in tabs[:3])}"
          f"/3 idle tabs asleep, the one typed in awake {typing.view is not None}, the front one {tab.view is not None}")

    # The pages over their limit: the tab unused longest sleeps, and no more than it takes.
    heavy = [w.open_tab(f"{BASE}/page2.html?h{i}", select=False) for i in range(3)]
    yield ("until", lambda: all(loaded(t)() for t in heavy), 15)
    for t in heavy:
        yield ("js", t, "window.held = Array.from({length: 40}, () => new Uint8Array(1 << 20).fill(7)); 1")
    for i, t in enumerate(heavy):
        t.last_active = time.time() - 1000 + i
    held = memory.pages_mb()
    real = memory.allowed_mb
    memory.allowed_mb = lambda _p: held - 30
    app.sleeper.fit_pages()
    yield ("until", lambda: not app.sleeper.busy, 15)
    asleep = [t.view is None for t in heavy]
    memory.allowed_mb = lambda _p: 1
    app.sleeper.fit_pages()
    yield ("until", lambda: not app.sleeper.busy, 30)
    memory.allowed_mb = real
    check("pages_kept_to_their_limit", held > 120 and asleep == [True, False, False] and all(t.view is None for t in heavy)
          and typing.view is not None and tab.view is not None,
          f"pages held {held:.0f} MB; 30 MB over: asleep {asleep}; far over: {[t.view is None for t in heavy]}, "
          f"the one typed in awake {typing.view is not None}, the front one {tab.view is not None}")


# -- Seek's own pages ---------------------------------------------------------------

def texts(widget):
    return [x.get_label() for x in walk(widget) if isinstance(x, Gtk.Label) and x.get_mapped() and x.get_label()]


def press(widget, text):
    """Click the button that says `text`."""
    for b in walk(widget):
        if isinstance(b, Gtk.Button) and b.get_mapped() and text in ([b.get_label()] + texts(b)):
            b.emit("clicked")
            return True
    return False


def pages_phase(app):
    from seek import downloads as D
    from seek import settings_page as SP
    w = app.windows[0]
    w.field.close()
    first_tab = w.open_tab(f"{BASE}/article.html")
    yield ("until", loaded(first_tab), 15)
    w.open_tab(f"{BASE}/page2.html")
    yield ("until", loaded(w.active), 15)

    # History, by its key; one of each page in a window.
    n = len(w.tabs)
    key(w, Gdk.KEY_h, C)
    yield ("wait", 600)
    h = w.active
    check("Ctrl+H opens the history page", h.url == "seek://history" and h.native is not None and h.view is None
          and not h.asleep and len(w.tabs) == n + 1, h.url)
    seen = texts(h.native)
    check("the visits are there, under Today", "Today" in seen and "The Quiet Article" in seen, str(seen[:8]))
    shot(w, "20-history")
    h.native.find.set_text("quiet")
    yield ("wait", 400)
    seen = texts(h.native)
    check("history: finds by a word", "The Quiet Article" in seen and not any("page2" in t for t in seen), str(seen[:8]))
    w.select(first_tab)
    key(w, Gdk.KEY_h, C)
    check("Ctrl+H again goes to the same tab", w.active is h and len(w.tabs) == n + 1)
    row = next(r for r in walk(h.native) if getattr(r, "url", "").endswith("article.html"))
    row.get_last_child().emit("clicked")
    yield ("wait", 200)
    check("history: a page is forgotten", not app.history.entries("quiet") and "Nothing matches" in texts(h.native))

    # The same tab goes to a website and back to being a page.
    key(w, Gdk.KEY_l, C)
    w.field.entry.set_text(f"{BASE}/page2.html?from-history")
    w.field.entry.emit("activate")
    ok = yield ("until", loaded(h, "from-history"), 15)
    check("a website opens in the page's place", ok and h.native is None and h.view is not None, h.url)
    yield ("js", h, "location.href = 'seek://settings'")
    yield ("wait", 500)
    check("a website can't open Seek's pages", h.native is None and h.url.startswith("http"), h.url)

    # Settings.
    key(w, Gdk.KEY_comma, C)
    yield ("wait", 500)
    s = w.active.native
    check("Ctrl+, opens Settings", w.active.url == "seek://settings" and "General" in texts(s))
    for i, (name, _icon, _groups) in enumerate(SP.SECTIONS):
        s.go(i)
        yield ("until", lambda: s.chosen.get_margin_top() == i * (SP.ROW + 2), 10)
        if name in ("General", "Appearance", "Privacy"):
            shot(w, f"21-settings-{name.lower()}")
        check(f"settings: {name}", texts(s.body)[0] == name and s.chosen.get_margin_top() == i * (SP.ROW + 2),
              f"{texts(s.body)[:3]} pill at {s.chosen.get_margin_top()}")

    # What Settings opens is in its tab, and Back returns to where it was.
    s.go(4)
    n, st = len(w.tabs), w.active
    s.away("passwords")
    yield ("wait", 300)
    check("a page opened from Settings takes its tab", w.active is st and len(w.tabs) == n and st.url == "seek://passwords", st.url)
    check("and Back is there", w.bar.back.get_sensitive() and not w.bar.forward.get_sensitive() and st.native.way.get_mapped())
    key(w, Gdk.KEY_h, C)
    yield ("wait", 300)
    check("the next one too", w.active is st and len(w.tabs) == n and st.url == "seek://history", st.url)
    w.bar.back.emit("clicked")
    yield ("wait", 300)
    check("Back goes to the one before", st.url == "seek://passwords" and w.bar.forward.get_sensitive(), st.url)
    st.native.way.emit("clicked")
    yield ("wait", 300)
    check("the way to Settings goes to the section it was in", st.url == "seek://settings/privacy" and st.native.section == 4
          and not w.bar.back.get_sensitive(), f"{st.url} {st.native.section}")
    key(w, Gdk.KEY_Right, Gdk.ModifierType.ALT_MASK)
    yield ("wait", 300)
    check("Forward goes on again", st.url == "seek://passwords" and st.trail == ["seek://settings/privacy"], st.url)
    st.load(f"{BASE}/page2.html?from-settings")
    yield ("until", loaded(st, "from-settings"), 15)
    check("a website after it has the way back", w.bar.back.get_sensitive() and st.view is not None)
    st.back()
    yield ("wait", 300)
    check("from a website back to Seek's page", st.url == "seek://passwords" and st.view is None, st.url)
    st.load("seek://settings")
    yield ("wait", 300)
    st.native.go(2)
    yield ("until", lambda: st.native.scroller.get_vadjustment().get_upper() > 900, 6)  # laid out late here
    st.native.scroller.get_vadjustment().set_value(120)
    st.native.away("memory")
    yield ("wait", 300)
    st.back()
    yield ("until", lambda: st.native.depth() == 120, 3)
    check("Back returns to where it was scrolled", st.native.section == 2 and st.native.depth() == 120, str(st.native.depth()))
    class Side:  # the mouse's own buttons
        def __init__(self, n): self.n = n
        def get_current_button(self): return self.n
        def set_state(self, _s): pass
    st.native._on_mouse(Side(9))
    yield ("wait", 300)
    went = st.url
    st.native._on_mouse(Side(8))
    yield ("wait", 300)
    check("the mouse's side buttons go forward and back", went == "seek://memory" and st.url == "seek://settings/tabs", f"{went} {st.url}")
    s = st.native
    s.find.set_text("cookies")
    yield ("wait", 400)
    seen = texts(s.body)
    check("settings: finds by a word", "Block third-party cookies" in seen and "Theme" not in seen
          and not s.chosen.get_visible(), str(seen))
    shot(w, "22-settings-search")
    s.find.set_text("update filter")
    yield ("wait", 400)
    app.settings["block_ads"] = False
    s.refresh()
    seen = texts(s.body)
    check("settings: a row that depends on another says why it's off", SP.BLOCKING[1] in seen, str(seen))
    check("no blocking anywhere once it's off", app.content.for_host("example.com") is app.content.plain)
    app.settings["block_ads"] = True
    s.go(1)
    yield ("wait", 400)
    toggles = next(x for x in walk(s.body) if isinstance(x, Adw.ToggleGroup))
    toggles.set_active_name("dark")
    yield ("wait", 500)
    check("settings: dark theme", w.has_css_class("dark") and app.settings["theme"] == "dark")
    shot(w, "23-settings-dark")
    toggles.set_active_name("light")
    yield ("wait", 300)

    # Downloads: into a throwaway folder.
    folder = tempfile.mkdtemp()
    app.settings["downloads_folder"] = folder
    app.profile.session.download_uri(f"{BASE}/article.html")
    ok = yield ("until", lambda: app.downloads.items and app.downloads.items[0].state == D.DONE, 15)
    key(w, Gdk.KEY_j, C)
    yield ("wait", 500)
    d = w.active.native
    seen = texts(d)
    check("a download is listed, in the chosen folder", ok and "article.html" in seen and "Completed" in seen
          and os.path.exists(os.path.join(folder, "article.html")), str(seen))
    slow = D.Item("https://example.com/disk.iso", "disk.iso")
    slow.size, slow.total = 700_000_000, 2_000_000_000
    app.downloads.items.insert(0, slow)
    app.downloads.changed(save=False)
    yield ("wait", 400)
    seen = texts(d)
    check("one under way shows how far it is", "Current downloads" in seen and "700 MB of 2.0 GB" in seen, str(seen))
    shot(w, "24-downloads")
    slow.last_bytes -= 11
    yield ("wait", 700)
    check("and that it has stalled", any(t.startswith("Stalled") for t in texts(d)), str(texts(d)))
    app.downloads.items.remove(slow)
    app.downloads.changed()
    os.remove(os.path.join(folder, "article.html"))
    app.downloads.retry(app.downloads.items[0])
    ok = yield ("until", lambda: app.downloads.items and app.downloads.items[0].state == D.DONE, 15)
    check("Retry downloads it again, once in the list", ok and len(app.downloads.items) == 1
          and os.path.exists(os.path.join(folder, "article.html")), str([i.state for i in app.downloads.items]))
    shutil.rmtree(folder)

    # Asleep and awake, pinned and reopened, and freed with the tab.
    page = weakref.ref(d)
    tab = w.active
    del d, seen
    w.close_tab(tab, really=True)
    yield ("wait", 300)
    gc.collect()
    check("a closed page is gone", page() is None and not app.downloads.watchers, repr(page()))
    w.reopen_closed()
    yield ("wait", 300)
    check("Ctrl+Shift+T brings it back", w.active.native is not None and w.active.url == "seek://downloads")
    records = [{k: v for k, v in t.session_record().items() if k != "left"} for t in w.tabs]
    check("the session remembers it by its address", {"url": "seek://downloads", "title": "Downloads", "pinned": False,
          "home": None, "state": None, "group": None} in records)

    # https first: a site that has only http still opens.
    # Asked for while another page is still on its way, when WebKit names that one.
    tab = w.open_tab("about:blank")
    yield ("until", lambda: tab.view is not None, 5)
    from seek import tab as T
    real, T.is_local = T.is_local, lambda _h: False
    tried = []
    plain = tab._plain_http
    tab._plain_http = lambda v, uri: (tried.append(uri), plain(v, uri))[1]
    real_port = T.urlparse

    class Parts:  # the test site's port stands in for port 80
        def __init__(self, uri):
            self.p = real_port(uri)
            self.port, self.scheme, self.hostname, self.netloc = None, self.p.scheme, self.p.hostname, self.p.netloc
            self._replace = self.p._replace

    T.urlparse = Parts
    tab.load(f"{BASE}/page2.html?plain")
    # The address is the tab's before its load begins: wait for the fallback too.
    ok = yield ("until", lambda: tried and tab.url.startswith("http:") and loaded(tab, "plain")(), 12)
    T.is_local, T.urlparse = real, real_port
    check("https first falls back to http", ok and tab.url.startswith("http:") and tried
          and "127.0.0.1" in app.profile.http_only, f"{tab.url} {tried}")

    app.settings["seen_version"] = ""
    app.settings.first_run = False
    app._tell_news()
    yield ("until", lambda: w.get_visible_dialog() is not None and "What's new in Seek" in texts(w.get_visible_dialog()), 6)
    card = w.get_visible_dialog()
    check("what's new, after an update", card is not None and "What's new in Seek" in texts(card))
    shot(w, "25-news")
    card.force_close()
    yield ("wait", 300)
    app._tell_news()
    check("and only once", w.get_visible_dialog() is None)


# -- the field, the bar above the page, bookmarks, import, welcome ----------------------

def field_rows(w):
    return [(r.kind, texts(r)[0] if texts(r) else "") for r in w.field._rows()]


def type_in(w, text):
    """Typed a letter at a time, as the ending filled in expects."""
    e = w.field.entry
    e.set_text("")
    w.field._last_typed = ""
    for i in range(1, len(text) + 1):
        e.set_text(text[:i])


def field_key(w, keyval, mods=0):
    controller(w.field.entry, Gtk.EventControllerKey).emit("key-pressed", keyval, 0, Gdk.ModifierType(mods))


def field_phase(app):
    import sqlite3
    from pathlib import Path
    from seek import importer, import_page
    w = app.windows[0]
    w.field.close()
    h = app.history
    for url, title, n in (("https://github.com/WebKit/WebKit", "WebKit", 9), ("https://news.example.com/", "Example News", 5),
                          ("https://www.youtube.com/results?search_query=lofi", "lofi - YouTube", 1)):
        for _ in range(n):
            h.visit(url, title)
    t = w.open_tab(f"{BASE}/article.html")
    yield ("until", loaded(t), 15)

    # The field.
    key(w, Gdk.KEY_t, C)
    yield ("wait", 300)
    type_in(w, "g")
    check("one letter is finished to a site's front door", w.field.entry.get_text() == "github.com"
          and w.field._rows()[0].target == "https://github.com/", w.field.entry.get_text())
    field_key(w, Gdk.KEY_BackSpace)
    w.field.entry.set_text("g")  # what the key leaves
    check("Backspace isn't undone by the ending", w.field.entry.get_text() == "g", w.field.entry.get_text())
    field_key(w, Gdk.KEY_g)
    type_in(w, "gihtub")
    check("a slip of the finger is forgiven", any("github" in t.lower() for _k, t in field_rows(w)), str(field_rows(w)))
    type_in(w, "set")
    rows = field_rows(w)
    check("Seek's own pages are offered, at the end", ("command", "Settings") in rows and rows[0][0] != "command", str(rows))
    type_in(w, "settings")
    check("a command named in full comes first", field_rows(w)[0] == ("command", "Settings"), str(field_rows(w)))
    type_in(w, "yt cats")
    check("yt cats searches YouTube", w.field._rows()[0].target.endswith("search_query=cats"), str(field_rows(w)))
    type_in(w, "youtu")
    hint = w.field.hint.get_label()
    field_key(w, Gdk.KEY_Tab)
    rows = field_rows(w)
    check("Tab searches a site, with past searches", hint == "Tab to search YouTube" and w.field.chip.get_visible()
          and ("history", "lofi") in rows, f"{hint}; {rows}")
    type_in(w, "two words")
    check("and the words go to it", w.field._rows()[0].target.endswith("search_query=two%20words"), str(field_rows(w)))
    shot(w, "30-field-site")
    w.field.entry.set_text("")
    field_key(w, Gdk.KEY_BackSpace)
    check("Backspace takes the chip away", w.field.site is None and not w.field.chip.get_visible())
    w.field.close()

    # Ctrl+K: the last used first, and again steps down.
    u = w.open_tab(f"{BASE}/page2.html?k1")
    v = w.open_tab(f"{BASE}/page2.html?k2")
    yield ("until", loaded(v), 15)
    w.select(t)
    yield ("wait", 30)
    w.select(u)
    key(w, Gdk.KEY_k, C)
    order = [r.target for r in w.field._rows()]
    check("Ctrl+K lists the last used first", order[:2] == [t, v], str([x.url for x in order]))
    key(w, Gdk.KEY_k, C)
    check("Ctrl+K again goes one down", w.field.list.get_selected_row() is w.field._rows()[1])
    w.field.entry.emit("activate")
    check("and Enter takes it", w.active is v, w.active.url)

    # Bookmarks.
    w.select(t)
    key(w, Gdk.KEY_d, C | S)
    key(w, Gdk.KEY_d, C | S)
    yield ("wait", 300)
    marks = app.bookmarks
    check("Ctrl+Shift+D keeps the page, once", [n["title"] for n in marks.items()] == ["The Quiet Article"], str(marks.tree))
    home = marks.add_folder("Home")
    for name in ("Wikipedia", "GitHub", "BBC News", "Weather", "Maps"):
        marks.add(name, f"https://{name.split()[0].lower()}.example/", home)
    key(w, Gdk.KEY_o, C | S)
    yield ("wait", 500)
    page = w.active.native
    seen = texts(page)
    check("the bookmarks page lists them", all(x in seen for x in ("Not in a folder", "The Quiet Article", "Home", "Weather")),
          str(seen))
    shot(w, "31-bookmarks")
    node = marks.find("https://weather.example/")
    pop = Gtk.Popover()
    page._fill_edit(pop, node)
    box = pop.get_child()
    entries = [x for x in walk(box) if isinstance(x, Gtk.Entry)]
    entries[0].set_text("Forecast")
    entries[1].set_text("not an address")
    entries[0].emit("activate")
    refused = node["title"] == "Weather" and entries[1].has_css_class("error")
    entries[1].set_text("https://forecast.example/")
    next(x for x in walk(box) if isinstance(x, Gtk.DropDown)).set_selected(0)
    entries[0].emit("activate")
    check("a bookmark is edited and moved", refused and node["title"] == "Forecast" and node in marks.tree
          and marks.find("https://forecast.example/") is node, str(node))
    key(w, Gdk.KEY_t, C)
    yield ("wait", 400)
    tiles = [x for x in walk(w.field.home) if isinstance(x, Gtk.Button)]
    check("Home fills the new tab's grid", w.field.home.get_mapped() and len(tiles) == 4, str(len(tiles)))
    shot(w, "32-home")
    type_in(w, "quiet")
    check("bookmarks are found in the field", ("bookmark", "The Quiet Article") in field_rows(w) and not w.field.home.get_visible(),
          str(field_rows(w)))
    w.field.close()

    # The bar above the page.
    w.select(t)
    bar = w.bar
    check("the bar shows the address", bar.get_mapped() and "127.0.0.1" in bar.label.get_text() and not
          bar.back.get_sensitive() and bar.reload.get_sensitive(), bar.label.get_text())
    shot(w, "33-bar")
    t.load(f"{BASE}/page2.html?bar")
    yield ("until", loaded(t, "?bar"), 15)
    check("back wakes up with somewhere to go", bar.back.get_sensitive() and not bar.forward.get_sensitive())
    bar.back.emit("clicked")
    ok = yield ("until", loaded(t, "article"), 15)
    check("and goes there", ok and bar.forward.get_sensitive(), t.url)
    key(w, Gdk.KEY_l, C)
    yield ("until", lambda: all(abs(p - q) <= 3 for p, q in zip(bounds(bar.address, w.card)[:3], bounds(w.field.entry, w.card)[:3])), 5)
    a, f = bounds(bar.address, w.card), bounds(w.field.entry, w.card)
    check("Ctrl+L edits the address in its place", all(abs(p - q) <= 3 for p, q in zip(a[:3], f[:3])), f"{a} {f}")
    type_in(w, "exam")
    yield ("wait", 200)
    shot(w, "34-bar-editing")
    w.field.close()
    dark = Adw.StyleManager.get_default()
    dark.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    yield ("wait", 400)
    shot(w, "35-bar-dark")
    dark.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    w.page_fullscreen(True)
    yield ("wait", 400)
    hidden = not bar.get_visible()
    w.page_fullscreen(False)
    yield ("wait", 400)
    check("it goes in a page's full screen, and comes back", hidden and bar.get_visible())
    app.set_address_bar(False)
    key(w, Gdk.KEY_l, C)
    yield ("wait", 300)
    check("switched off, it's away and the field is in the middle", not bar.get_visible() and not w.field.has_css_class("in-bar"))
    w.field.close()
    w._fill_main_menu()
    app.set_address_bar(True)
    check("and it comes back", bar.get_visible())
    w.field.close()

    # Import, from a made-up Brave.
    fake = Path(tempfile.mkdtemp())
    p = fake / ".config/BraveSoftware/Brave-Browser/Default"
    p.mkdir(parents=True)
    (p / "Bookmarks").write_text(json.dumps({"roots": {"bookmark_bar": {"children": [
        {"type": "url", "name": "Brought", "url": "https://brought.example/"}]}}}))
    db = sqlite3.connect(p / "History")
    db.execute("CREATE TABLE urls(url, title, visit_count, last_visit_time, hidden)")
    db.execute("INSERT INTO urls VALUES('https://visited.example/','Visited',3,?,0)",
               (int((time.time() - 60 + importer.SINCE_1601) * 1e6),))
    db.commit()
    db.close()
    real, importer.profiles = importer.profiles, lambda: real(fake)
    w.open_page("import")
    panel = w.active.native.panel
    yield ("until", lambda: panel.found is not None, 10)
    yield ("wait", 300)
    seen = texts(panel)
    check("import counts first and takes nothing", "1 bookmark" in seen and "1 page" in seen
          and not marks.find("https://brought.example/"), str(seen))
    shot(w, "36-import")
    panel.bring()
    check("then brings them in", marks.find("https://brought.example/") and h.entries("visited.example")
          and "1 new bookmark" in panel.said.get_label(), panel.said.get_label())
    panel.bring()
    check("twice brings nothing twice", "0 new bookmarks, 1 already here" in panel.said.get_label()
          and sum(n["title"] == "Brought" for n in marks.items()) == 1, panel.said.get_label())

    # The welcome.
    record = import_page.RECORD.read_bytes()
    import_page.RECORD.unlink()
    w.open_page("welcome")
    page = w.active.native
    page.go(1)
    check("welcome: going on without bringing says so", page.next.get_label() == "Not Now" and not page.skip.get_visible(), page.next.get_label())
    import_page.RECORD.write_bytes(record)
    page.go(0)
    for i, name in enumerate(("what", "bring", "look", "links")):
        yield ("wait", 600)
        shot(w, f"37-welcome-{name}")
        check(f"welcome: {name}", page.at == i and page.next.get_label() == ("Start Browsing" if i == 3 else "Continue"))
        if i < 3:
            page.next.emit("clicked")
    n = len(w.tabs)
    page.next.emit("clicked")
    yield ("wait", 300)
    check("the welcome closes itself", len(w.tabs) == n - 1 and not any(t.url == "seek://welcome" for t in w.tabs))
    importer.profiles = real
    shutil.rmtree(fake)


# -- many tabs: Ctrl+Tab, splits, the little window, previews, the player ----------------

def let_go(w):
    w._on_key_released(None, Gdk.KEY_Control_L, 0, C)


def tabs_phase(app):
    from seek import little
    w = app.windows[0]
    w.field.close()
    w.set_default_size(1280, 820)
    a = w.open_tab(f"{BASE}/article.html?a")
    yield ("until", loaded(a), 15)
    b = w.open_tab(f"{BASE}/page2.html?b")
    yield ("until", loaded(b), 15)
    c = w.open_tab(f"{BASE}/video.html?c")
    yield ("until", loaded(c), 15)
    d = w.open_tab(f"{BASE}/page2.html?d", select=False)

    # Ctrl+Tab.
    key(w, Gdk.KEY_Tab, C)
    quiet = not w.switcher.get_visible()
    let_go(w)
    check("a quick Ctrl+Tab goes to the tab before", quiet and w.active is b, w.active.url)
    key(w, Gdk.KEY_Tab, C)
    let_go(w)
    check("and again comes back", w.active is c, w.active.url)
    yield ("wait", 1600)
    check("a tab is pictured once it's left", b.picture is not None and b.picture.get_width() <= 352,
          str(b.picture and (b.picture.get_width(), b.picture.get_height())))
    key(w, Gdk.KEY_Tab, C)
    yield ("wait", 500)
    check("held, the cards show, last used first", w.switcher.get_mapped() and w.switcher.tabs == [c, b, a, d],
          str([t.url for t in w.switcher.tabs]))
    shot(w, "40-switcher")
    check("each card in its room", all(card.get_width() <= 180 for card in w.switcher.cards),
          str([card.get_width() for card in w.switcher.cards]))
    key(w, Gdk.KEY_Right, C)
    check("the arrows move", w.switcher.at == 2)
    key(w, Gdk.KEY_ISO_Left_Tab, C | S)
    check("Shift goes back", w.switcher.at == 1)
    key(w, Gdk.KEY_Tab, C)
    let_go(w)
    check("letting go takes the card", w.active is a and not w.switcher.get_visible(), w.active.url)
    key(w, Gdk.KEY_Tab, C)
    key(w, Gdk.KEY_Tab, C)
    key(w, Gdk.KEY_Escape, C)
    let_go(w)
    check("Escape changes nothing", w.active is a and not w.switcher.active)

    # Side by side.
    marked = yield ("js", a, "window.kept = 7; scrollTo(0, 300); 1")
    w.join(a, b)
    yield ("until", lambda: b.page.get_width() > 0 and abs(a.page.get_width() - b.page.get_width()) <= 1, 5)
    pa, pb = bounds(a.page, w.card), bounds(b.page, w.card)
    check("two tabs side by side", a.page.get_mapped() and b.page.get_mapped() and abs(pa[2] - pb[2]) <= 1
          and abs(pb[0] - pa[0] - pa[2] - 7) <= 1, f"{pa} {pb}")
    kept = yield ("js", a, "window.kept + ',' + scrollY")
    check("neither page loaded again", "7," in str(kept), str(kept))
    check("together in the column", w.tabs.index(b) == w.tabs.index(a) + 1 and w.column._slots[a].has_css_class("split-first")
          and w.column._slots[b].has_css_class("split-second"), str([t.url for t in w.tabs]))
    check("both count as on screen", a.keeps_awake() == b.keeps_awake() == "on screen")
    shot(w, "41-split")
    pair = a.pair
    pair._pressed(None, 1, pb[0] + 40, 100)
    check("a press in a page makes it the one in use", w.active is b)
    room = pair.get_width() - 7
    pair.move_to(room / 2 + 100)
    yield ("until", lambda: abs(a.page.get_width() - room / 2 - 100) <= 2, 5)
    moved = bounds(a.page, w.card)[2]
    pair.move_to(room / 2 + 10)
    yield ("wait", 200)
    check("the divider moves, and catches at even", abs(moved - room / 2 - 100) <= 2 and pair.ratio == 0.5, f"{moved} {pair.ratio}")
    pair.move_to(room * 0.4)
    w._move_tab(b, 0)
    check("the two move as one", w.tabs[:2] == [a, b], str([t.url for t in w.tabs]))
    w._move_tab(c, 1)
    check("and nothing comes between", w.tabs.index(b) == w.tabs.index(a) + 1, str([t.url for t in w.tabs]))
    w.select(a)
    w.move_active(1)
    check("Ctrl+Shift+PgDn too", w.tabs.index(b) == w.tabs.index(a) + 1, str([t.url for t in w.tabs]))
    app.save_session()
    from seek import session, storage
    saved = session.parse_session(storage.read_json(storage.SESSION_FILE, None))[0]
    check("the split is in the session", saved["splits"] == [(w.tabs.index(a), w.tabs.index(b), round(pair.ratio, 4))],
          str(saved["splits"]))
    w.page_fullscreen(True, a)
    yield ("until", lambda: not b.page.get_child_visible(), 5)
    alone = a.page.get_child_visible() and not b.page.get_child_visible()
    w.page_fullscreen(False, a)
    yield ("until", lambda: b.page.get_child_visible(), 5)
    check("a video in full screen has it all", alone and b.page.get_child_visible())
    w.select(c)
    yield ("wait", 200)
    check("another tab hides both", not a.page.get_mapped() and not b.page.get_mapped() and c.page.get_mapped())
    w.select(b)
    yield ("wait", 200)
    check("and one brings both back", a.page.get_mapped() and b.page.get_mapped())
    w.close_tab(b)
    yield ("wait", 300)
    check("closing one leaves the other", w.active is a and a.pair is None and a.page.get_mapped() and
          w.stack.get_visible_child() is a.page)
    w.reopen_closed()
    b = w.active
    yield ("until", loaded(b), 15)
    key(w, Gdk.KEY_n, C | Gdk.ModifierType.ALT_MASK)
    yield ("wait", 200)
    w.field._go("go", f"{BASE}/page2.html?beside")
    e = w.active
    yield ("until", loaded(e), 15)
    check("Ctrl+Alt+N opens a page beside this one", e.pair is not None and e.pair.tabs == (b, e), str(w.tabs))
    w.separate(e)
    check("Separate makes two tabs again", b.pair is None and e.pair is None and w.stack.get_visible_child() is e.page)
    w.column.dragging = c
    right = w.card.get_width() - 30
    w._on_card_drag(None, right, 100)
    hint = w.drop_hint.get_visible()
    w._on_card_drop(None, "", right, 100)
    w.column.dragging = None
    yield ("wait", 250)
    check("a tab dropped at the page's side opens there", hint and e.pair is not None and e.pair.tabs == (e, c)
          and not w.drop_hint.get_visible())
    w.separate(c)
    w.select(c)
    w.select(e)
    w.column.dragging = e
    w._on_card_drag(None, 20, 100)
    w._on_card_drop(None, "", 20, 100)
    w.column.dragging = None
    yield ("wait", 250)
    check("the tab in front, dropped there, opens beside the one before it", e.pair is not None and e.pair.tabs == (e, c))
    w.separate(c)
    n = len(app.windows)
    w.column.dragging = c
    w._on_card_drop(None, "", w.card.get_width() / 2, 100)
    w.column.dragging = None
    yield ("wait", 700)
    check("dropped in the middle, it gets its own window", len(app.windows) == n + 1 and c.window is not w)
    w3 = c.window
    w3.take_out(c)
    w.adopt_tab(c)
    w3.close()
    yield ("wait", 400)

    # A tab to a window of its own.
    yield ("js", a, "window.kept = 8; 1")
    w.tear_off(a)
    yield ("wait", 700)
    w2 = app.windows[-1]
    kept = yield ("js", a, "window.kept")
    check("a tab moves to a new window with its page", w2 is not w and w2.tabs == [a] and a.window is w2 and a not in w.tabs
          and str(kept) == "8", str(kept))

    # And back into the first, onto a tab; the window it leaves empty closes.
    onto = w.tabs[-1]
    w2.column.dragging = a
    check("another window takes it", w._dragged() is a and w._drop_place(w.card.get_width() / 2) == ("window", None))
    check("let go on a tab there", w.column._on_drop(str(id(a)), onto))
    yield ("wait", 700)
    kept = yield ("js", a, "window.kept")
    check("a tab goes back to another window with its page", a.window is w and w.active is a and w.tabs.index(a) == w.tabs.index(onto) - 1
          and w2 not in app.windows and str(kept) == "8", f"{kept} {w2 in app.windows}")
    w.tear_off(a)
    yield ("wait", 700)
    w2 = app.windows[-1]
    w2.column.dragging = a
    w._on_card_drop(None, str(id(a)), w.card.get_width() / 2, 100)
    yield ("wait", 700)
    check("over the page too", a.window is w and w2 not in app.windows and w.active is a)
    w.tear_off(a)
    yield ("wait", 700)
    app.windows[-1].close()
    yield ("wait", 500)

    # A pin's preview.
    w.select(b)
    w.toggle_pin(b)
    w.select(e)
    yield ("wait", 900)
    w.column.emit("pin-hover", b)
    yield ("wait", 300)
    early = w.preview.get_visible()
    yield ("wait", 700)
    check("resting on a pin shows its page", not early and w.preview.get_mapped() and w.preview.framed.get_visible() and w.preview.get_width() < 270
          and w.preview.title.get_label() == b.display_title)
    shot(w, "42-preview")
    w.column.emit("pin-hover", None)
    yield ("wait", 400)
    check("and leaving puts it away", not w.preview.get_visible())
    b.sleep()
    yield ("until", lambda: b.view is None, 5)
    w.column.emit("pin-hover", b)
    yield ("wait", 900)
    check("a sleeping pin says so, and sleeps on", "Asleep" in w.preview.detail.get_label() and b.view is None
          and w.preview.title.get_label() == "Second Page", w.preview.title.get_label())
    w.preview.hide()

    # The player.
    class Loud:
        """Stands in for a page that plays: the test machine may have no sound."""
        def __init__(self, view):
            self._v, self.on, self.muted = view, True, False
        def is_playing_audio(self):
            return self.on
        def set_is_muted(self, on):
            self.muted = on
        def __getattr__(self, name):
            return getattr(self._v, name)

    real = c.view
    yield ("js", c, "window.v = document.querySelector('video'); v.muted = true; v.loop = true; v.play(); 1")
    yield ("wait", 500)
    c.view = loud = Loud(real)
    c._on_sound(loud, None)
    yield ("until", lambda: c.quiet, 5)
    check("a muted film isn't heard", c.quiet and not c.audible)
    c.listen, c.quiet = (lambda: None), False
    w.update_row(c)
    check("a tab playing out of sight gets a row", w.column.players.get_visible() and len(w.column._playing) == 1)
    shot(w, "43-player")
    w.play_pause(c)
    yield ("wait", 400)
    c.view = real
    paused = yield ("js", c, "v.paused")
    c.view, loud.on = loud, False
    w.update_row(c)
    check("pause pauses it, and the row stays", str(paused) == "true" and w.column.players.get_visible() and c.halted and not loud.muted,
          f"{paused} {c.halted} {loud.muted}")
    w.play_pause(c)
    yield ("wait", 400)
    c.view = real
    paused = yield ("js", c, "v.paused")
    check("play goes on with it", str(paused) == "false" and not c.halted, str(paused))
    yield ("js", c, "v.pause(); 1")
    c.view, loud.on = loud, True
    w.play_pause(c)
    yield ("wait", 400)
    check("what can't be paused is muted", loud.muted and c.hushed)
    w.select(c)
    check("until the tab is looked at", not loud.muted and not c.halted and not w.column.players.get_visible())
    c.view = real

    # Tabs that close themselves.
    old = time.time() - 13 * 3600
    w.select(e)
    c.last_active = d.last_active = b.last_active = old
    app.sleeper.close_old()
    check("no tab closes by itself unless asked to", c in w.tabs and d in w.tabs)
    app.settings["close_after_hours"] = 12
    app.sleeper.close_old()
    yield ("until", lambda: c.view is None and d.view is None, 10)
    app.sleeper.close_old()
    gone = [r[0] for r in app.archive.items]
    check("then old ones do, pins don't", {r[1] for r in app.archive.items} == {"Video Page", "Second Page"} and c not in w.tabs and d not in w.tabs and b in w.tabs and len(gone) == 2, str(gone))
    app.settings["close_after_hours"] = 0
    w.open_page("closed")
    yield ("wait", 500)
    check("they're listed", any("video.html" in t for t in texts(w.active.native)), str(texts(w.active.native)))
    shot(w, "44-closed")

    # The little window.
    n = len(w.tabs)
    from gi.repository import Gio
    app.do_open([Gio.File.new_for_uri(f"{BASE}/article.html?link")], 1, "")
    lw = app.windows[-1]
    yield ("until", loaded(lw.active, "link"), 15)
    yield ("wait", 500)
    check("a link from another app opens in a little window", isinstance(lw, little.LittleWindow) and len(w.tabs) == n
          and lw.bar.get_mapped() and lw.get_width() == 900, f"{lw.get_width()}x{lw.get_height()}")
    shot(lw, "45-little")
    t = lw.active
    yield ("js", t, "window.kept = 9; 1")
    key(lw, Gdk.KEY_Return, C)
    yield ("wait", 700)
    kept = yield ("js", t, "window.kept")
    check("Keep moves its page to the main window", t in w.tabs and w.active is t and lw not in app.windows and str(kept) == "9", str(kept))
    app.do_open([Gio.File.new_for_uri(f"{BASE}/article.html?two")], 1, "")
    lw = app.windows[-1]
    yield ("until", loaded(lw.active, "two"), 15)
    key(lw, Gdk.KEY_w, C)
    yield ("wait", 500)
    check("Ctrl+W closes it", lw not in app.windows and w in app.windows)


# -- spaces ------------------------------------------------------------------------

def spaces_phase(app):
    from seek import spaces_page
    from seek.session import parse_session
    w = app.windows[0]
    w.field.close()
    got = []

    def ask(tab, script):
        got.clear()
        tab.run(f"JSON.stringify((() => {{ {script} }})() ?? null)",
                lambda v: got.append(json.loads(v.to_string()) if v is not None else None))
        return lambda: got

    page = f"{BASE}/article.html"
    home = app.spaces.list[0]
    a = w.open_tab(page)
    yield ("until", loaded(a, "article"), 15)
    check("one space is there with the way to a second", w.column.dots.get_visible() and w.space == "home"
          and w.column.dots.get_last_child().has_css_class("add"))
    yield ("until", ask(a, "document.cookie = 'who=home; max-age=999'; localStorage.who = 'home'; return document.cookie"), 5)
    app.bookmarks.add("Mine", "https://mine.example/")

    # A new one, through its dialog.
    d = spaces_page.edit(w)
    yield ("wait", 500)
    shot(w, "50-space-edit")
    d.parts[0].set_text("Work")
    d.parts[2].get_child_at_index(1).get_child().set_active(True)
    d.emit("response", "save")
    d.close()
    yield ("wait", 600)
    work = app.spaces.list[-1]
    check("a new space: empty, in front, its own colour", w.space == work.id and not w.tabs and work.name == "Work"
          and w.has_css_class("wash-1") and w.field.get_visible() and w.profile is not app.profile)
    b = w.open_tab(page)
    yield ("until", loaded(b, "article"), 15)
    yield ("until", ask(b, "return [document.cookie, localStorage.who ?? '']"), 5)
    check("it is signed out of the first", got == [["", ""]], str(got))
    yield ("until", ask(b, "document.cookie = 'who=work; max-age=999'; return document.cookie"), 5)
    yield ("wait", 300)
    check("its history and bookmarks are its own", w.profile.history.entries("article") and not w.profile.bookmarks.items()
          and app.history.entries("article"))
    shot(w, "51-work")

    # There and back.
    yield ("until", ask(a, "window.kept = 7; return document.cookie"), 5)
    check("the first is as it was, awake", got == ["who=home"] and a.view is not None and a.alive and a not in w.tabs, str(got))
    key(w, Gdk.KEY_1, C | Gdk.ModifierType.ALT_MASK)
    yield ("wait", 600)
    check("Ctrl+Alt+1 goes back", w.space == "home" and w.tabs == [a] and w.active is a and w.profile is app.profile
          and not w.has_css_class("wash-1") and w.stack.get_visible_child() is a.page)
    yield ("until", ask(a, "return window.kept"), 5)
    check("to the same page, not reloaded", got == [7], str(got))
    key(w, Gdk.KEY_k, C | Gdk.ModifierType.ALT_MASK)
    check("Ctrl+Alt+K goes on", w.space == work.id and w.active is b)
    check("and stops at the last", not w.step_space(1) and w.space == work.id)

    # A swipe, as the trackpad sends it.
    class Pad:
        def __init__(self, unit=Gdk.ScrollUnit.SURFACE):
            self.get_unit = lambda: unit

    col = w.column
    col._swipe_begin()
    down = [col._on_swipe(Pad(), 1, 9), col._on_swipe(Pad(), -70, 2)]
    col._swipe_end()
    check("up and down scrolls the tabs", down == [False, False] and w.space == work.id)
    col._swipe_begin()
    for _ in range(4):
        col._on_swipe(Pad(), -10, 1)
    held = col.sheet.shift
    col._swipe_end()
    yield ("until", lambda: abs(col.sheet.shift) < 1, 10)
    check("a short swipe goes back", held > 10 and w.space == work.id and abs(col.sheet.shift) < 1, f"{held} {col.sheet.shift}")
    col._swipe_begin()
    for _ in range(12):
        col._on_swipe(Pad(), -10, 1)
    col._swipe_end()
    yield ("until", lambda: abs(col.sheet.shift) < 1, 10)
    check("a longer one brings the one before, once", w.space == "home" and abs(col.sheet.shift) < 1, str(col.sheet.shift))

    # Tabs between spaces.
    shared = app.spaces.add("Shared", "camera-photo", 2, "")
    yield ("wait", 100)
    c = w.open_tab(f"{BASE}/page2.html")
    yield ("until", loaded(c, "page2"), 15)
    view = c.view
    w.move_to_space(c, shared)
    check("moved with its page where the sign-ins are the same", c not in w.tabs and w.space_of(c) == shared.id
          and c.view is view and w.active is a)
    d2 = w.open_tab(f"{BASE}/page2.html?x")
    yield ("until", loaded(d2, "?x"), 15)
    w.move_to_space(d2, work)
    new = w.parked[work.id][0][-1]
    check("opened anew where they aren't", new is not d2 and new.url.endswith("?x") and new.profile is b.profile and d2.view is None)
    popup = w.open_tab(f"{BASE}/page2.html?pop", after=b)
    yield ("until", lambda: popup.view is not None, 10)
    check("a tab from another space opens there, out of sight", w.space_of(popup) == work.id and popup.profile is b.profile
          and w.active is a)
    w.show_tab(popup)
    check("going to it goes to its space", w.space == work.id and w.active is popup)
    w.close_tab(popup)
    w.go_space(home)
    w.reopen_closed()
    check("a closed tab comes back in its own space", w.space == work.id and w.active.url.endswith("?pop"))
    w.go_space(home)
    w.close_tab(c)
    yield ("wait", 200)
    check("a page out of sight can close itself", w.space_of(c) is None and c.view is None)

    # What is written down.
    app.save_session()
    wd = parse_session(storage.read_json(storage.SESSION_FILE, None))[0]
    rows = {p["space"]: [t["url"] for t in p["tabs"]] for p in wd["parked"]}
    check("every row is in the session", wd["space"] == "home" and len(wd["tabs"]) == 1 and len(rows.get(work.id, [])) == 3, str(rows))
    app._restore()
    w2 = app.windows[-1]
    yield ("wait", 800)
    check("and comes back from it", w2 is not w and w2.space == "home" and len(w2.tabs) == 1
          and len(w2.row_of(work)) == 3 and all(t.asleep and t.profile is b.profile for t in w2.row_of(work)))
    w2.go_space(work)
    yield ("until", lambda: w2.active.view is not None, 10)
    check("asleep until its space is shown", w2.active.view is not None and sum(t.view is not None for t in w2.tabs) == 1)

    # Its page, then deleting one.
    w.present()
    w.open_page("spaces")
    p = w.active.native
    yield ("wait", 400)
    lines = [x for x in walk(p) if hasattr(x, "space") and x.has_css_class("plate-line")]
    check("the page lists them", [x.space.name for x in lines] == ["Home", "Work", "Shared"] and any(
        "Shares its sign-ins with Shared" in t for t in texts(p)), str(texts(p)))
    shot(w, "52-spaces")
    folder = b.profile._data
    history = b.profile.history
    app.delete_space(work)
    yield ("wait", 800)
    check("deleting one closes its tabs in every window", work not in app.spaces.list and b.view is None and w2.space != work.id
          and not w2.row_of(work) and work.id not in w.parked)
    check("and erases what was only its own", not history.entries("article") and folder.exists() and app.history.entries("article")
          and app.bookmarks.items())
    yield ("until", ask(a, "return document.cookie"), 5)
    check("the first is untouched", got == ["who=home"], str(got))
    w2.close()
    yield ("wait", 500)

    # No window is held by what the spaces keep.
    ref = weakref.ref(w2)
    del w2
    for _ in range(20):
        gc.collect()
        yield ("wait", 100)
        if ref() is None:
            break
    check("a closed window is freed", ref() is None)


# -- groups and folders ------------------------------------------------------------

def groups_phase(app):
    from seek import groups as G
    from seek.session import parse_session
    w = app.windows[0]
    w.field.close()
    col = w.column
    CA = C | Gdk.ModifierType.ALT_MASK

    def rows():
        """The column's rows as drawn, checked against what it thinks it shows."""
        names = []
        for x in col._shown:
            names.append(x.name.upper() if isinstance(x, G.Group) else x.url.rsplit("?", 1)[-1])
        real = [c for c in walk(col.rows) if c.get_parent() is col.rows and c.get_can_target()]
        return " ".join(names) if len(real) == len(col._shown) + 1 else f"{len(real)} widgets for {names}"

    def drop(what, onto):
        value = f"group:{what.id}" if isinstance(what, G.Group) else str(id(what))
        return col._on_drop(value, onto)

    def dialog(name):
        d = w.get_visible_dialog()
        d.parts[0].set_text(name)
        d.emit("response", "save")
        d.force_close()

    t = {}
    for n in "abcdef":
        t[n] = w.open_tab(f"{BASE}/page2.html?{n}", select=n == "a")
        yield ("until", loaded(t[n], n), 15)
    a, b, c, d, e, f = t.values()
    check("no groups at first", rows() == "a b c d e f", rows())

    # A group, by the key.
    w.select(b)
    key(w, Gdk.KEY_g, CA)
    yield ("wait", 500)
    shot(w, "60-group-new")
    dialog("Trip")
    yield ("wait", 600)
    trip = b.group
    check("Ctrl+Alt+G groups the tab in front", trip and trip.name == "Trip" and rows() == "a TRIP b c d e f", rows())
    y = col._highlight_to
    check("the highlight is on its row", y == 6 + 2 * 30 and w.active is b, str(y))
    drop(d, trip)
    check("a tab dropped on the heading goes last in it", rows() == "a TRIP b d c e f" and d.group is trip, rows())
    drop(f, b)
    check("one dropped on a tab in it takes its place", rows() == "a TRIP f b d c e", rows())
    new = w.open_tab(f"{BASE}/page2.html?n", after=b, select=False)
    yield ("until", loaded(new, "n"), 15)
    check("a link's tab opens in the group", new.group is trip and rows() == "a TRIP f b n d c e", rows())
    drop(b, c)
    check("one dropped outside leaves it", b.group is None and rows() == "a TRIP f n d b c e", rows())
    yield ("wait", 600)
    shot(w, "61-group")

    # Folding.
    w.select(a)
    w._group_action(trip, "fold")
    yield ("until", lambda: rows() == "a TRIP b c e", 5)
    check("folded, its tabs have no rows", rows() == "a TRIP b c e" and col._slots[trip].row.count.get_label() == "3", rows())
    w.cycle(1)
    yield ("until", lambda: rows() == "a TRIP f b c e", 5)
    check("the tab in front still has its row", w.active is f and rows() == "a TRIP f b c e", rows())
    shot(w, "62-folded")
    w.select(c)
    yield ("until", lambda: rows() == "a TRIP b c e", 5)
    check("until another is", rows() == "a TRIP b c e", rows())
    y = col._highlight_to
    check("with the highlight where the rows are now", y == 6 + 3 * 30, str(y))

    # Moving by the keys.
    w.select(b)
    w.move_active(-1)
    check("the keys go past a folded group", rows() == "a b TRIP c e", rows())
    w._group_action(trip, "fold")
    w.move_active(1)
    check("into an open one", b.group is trip and rows() == "a TRIP b f n d c e", rows())
    for _ in range(3):
        w.move_active(1)
    check("along it", b.group is trip and rows() == "a TRIP f n d b c e", rows())
    w.move_active(1)
    check("and out at its end", b.group is None and rows() == "a TRIP f n d b c e", rows())

    # Whole groups.
    w.put_in(e, G.Group("Work", 2))
    work = e.group
    check("a second group", rows() == "a TRIP f n d b c WORK e", rows())
    drop(work, a)
    check("a heading takes its group along, up", rows() == "WORK e a TRIP f n d b c", rows())
    drop(work, trip)
    check("down past another", rows() == "a TRIP f n d WORK e b c", rows())
    drop(work, None)
    check("and to the end", rows() == "a TRIP f n d b c WORK e", rows())
    w.join(f, a)
    check("a split is in one group", a.group is trip and f.group is trip and rows() == "TRIP f a n d b c WORK e", rows())
    w.separate(a)
    w.take_from_group(a)
    check("taken out, to just after it", rows() == "TRIP f n d a b c WORK e", rows())

    # Folders.
    w.toggle_pin(a)
    check("a pin is a square", a in col._pins and rows() == "TRIP f n d b c WORK e", rows())
    w.put_in(a, G.Group("Daily", 3, pinned=True))
    daily = a.group
    check("in a folder it's a row, above the rest", a not in col._pins and rows() == "DAILY a TRIP f n d b c WORK e", rows())
    drop(b, daily)
    check("a tab dropped on a folder is pinned", b.pinned and b.home == b.url and rows() == "DAILY a b TRIP f n d c WORK e", rows())
    check("a pin can't go in a group of tabs", not drop(b, trip) and not drop(b, c) and b.group is daily)
    check("nor a folder among them", (drop(daily, c), rows())[1].startswith("DAILY a b"), rows())
    drop(b, a)
    check("pins change places in it", rows().startswith("DAILY b a TRIP"), rows())
    w.select(b)
    w.close_tab(b)
    check("closing one puts it down", b in w.tabs and b.view is None and b.title and w.active is not b)
    yield ("wait", 600)
    shot(w, "63-folder")

    def labels(menu, out):
        for i in range(menu.get_n_items()):
            v = menu.get_item_attribute_value(i, "label", None)
            out += [v.get_string()] if v else []
            for link in ("section", "submenu"):
                m = menu.get_item_link(i, link)
                if m is not None:
                    labels(m, out)
        return out

    m = labels(col.tab_menu(c), [])
    check("a tab's menu names the groups", "Move to Group" in m and "Trip" in m and "Work" in m and "Daily" not in m
          and "Take Out of Group" not in m, str(m))
    m = labels(col.tab_menu(a), [])
    check("a pin's the folders", "Move to Folder" in m and "Take Out of Folder" in m and "Trip" not in m, str(m))
    col._popup_menu(col._slots[c], c, 5, 5)
    yield ("wait", 300)
    col._menu_group = None
    col.activate_action("column.act", GLib.Variant("s", f"group:{work.id}"))
    check("and puts it in one", c.group is work, rows())
    w.take_from_group(c)

    # Closing and coming back.
    w.select(n_ := new)
    w._group_action(trip, "close")
    yield ("wait", 600)
    check("a group closes whole, and the page beside it is in front", "TRIP" not in rows() and n_.view is None
          and w.active is not None and w.active.group is not trip and len(w.closed) >= 3, rows())
    w.reopen_closed()
    w.reopen_closed()
    yield ("wait", 500)
    check("its tabs come back into it", rows().count("TRIP") == 1 and sum(x.group is trip for x in w.tabs) == 2, rows())
    w._group_action(trip, "fold")
    w.select(c)
    app.save_session()
    before = rows()
    wd = parse_session(storage.read_json(storage.SESSION_FILE, None))[0]
    check("groups are in the session", {g["name"] for g in wd["groups"].values()} == {"Trip", "Work", "Daily"}, str(wd["groups"]))
    app._restore()
    w2 = app.windows[-1]
    yield ("wait", 800)
    col, kept = w2.column, w
    check("and come back from it as they were", w2 is not kept and rows() == before
          and next(g for g in G.of(w2.tabs) if g.name == "Trip").collapsed, f"{rows()} / {before}")
    # A space parks them, and has them again.
    space = app.spaces.add("Other")
    w2.go_space(space)
    check("another space has none", not col._shown or rows() == "", rows())
    app.save_session()
    w2.go_space(app.spaces.list[0])
    check("they're there again on the way back", rows() == before, rows())
    parked = parse_session(storage.read_json(storage.SESSION_FILE, None))[-1]["parked"]
    check("a parked row keeps its groups in the session", parked and len(parked[0]["groups"]) == 3, str(parked)[:200])
    w2.close()
    col = w.column
    yield ("wait", 500)
    w._group_action(daily, "ungroup")
    check("a deleted folder leaves its pins as squares", a in col._pins and b in col._pins and "DAILY" not in rows(), rows())
    w._group_action(work, "edit")
    yield ("wait", 300)
    dialog("Office")
    check("a group is renamed", "OFFICE" in rows() and col._slots[work].row.title.get_label() == "Office", rows())
    yield ("wait", 500)
    shot(w, "64-end")
    out = w.app.empty_window(False, w.space)
    w.take_out(e)
    out.adopt_tab(e)
    check("a tab in another window is in no group", e.group is None and "OFFICE" not in rows(), rows())
    ref = weakref.ref(w2)
    del w2
    for _ in range(20):
        gc.collect()
        yield ("wait", 100)
        if ref() is None:
            break
    check("a closed window is freed", ref() is None)


# -- session cookies ---------------------------------------------------------------

def _cookie_server():
    """A site that signs you in with a session cookie: (address, what each
    request for a path came with)."""
    import http.server
    import threading
    seen = {}

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen[self.path] = self.headers.get("Cookie") or ""
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            if self.path.startswith("/in"):
                self.send_header("Set-Cookie", "sid=secret; HttpOnly; SameSite=Strict")
                self.send_header("Set-Cookie", "lasts=1; Max-Age=9999")
            self.end_headers()
            self.wfile.write(b"<title>site</title><p>site")

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://localhost:{server.server_port}", seen


def _kept(profile):
    data = storage.read_json(profile.jar.file, None)
    return {c["name"]: c["value"] for c in data["cookies"]} if data else None


def signins_phase(app):
    w = app.windows[0]
    w.field.close()
    site, seen = _cookie_server()
    home = app.profile
    a = w.open_tab(f"{site}/in")
    yield ("until", loaded(a, "/in"), 15)
    yield ("until", lambda: _kept(home), 12)
    check("a sign-in without an expiry is written down, and only that", _kept(home) == {"sid": "secret"}, str(_kept(home)))
    check("in a file only you can read", home.jar.file.stat().st_mode & 0o777 == 0o600, oct(home.jar.file.stat().st_mode))
    yield ("js", a, "document.cookie = 'script=1'")
    yield ("until", lambda: "script" in _kept(home), 12)
    check("one set by a script too", "script" in _kept(home), str(_kept(home)))

    p = app.new_window(private=True)
    b = p.open_tab(f"{site}/in?private")
    yield ("until", loaded(b, "private"), 15)
    check("a private window keeps none", b.profile.jar is None and seen["/in?private"] == "")
    p.close()
    w.present()
    work = app.spaces.add("Work")
    w.go_space(work)
    w.field.close()
    c = w.open_tab(f"{site}/in?work")
    yield ("until", loaded(c, "work"), 15)
    check("a space with sign-ins of its own starts without", seen["/in?work"] == "", seen["/in?work"])
    yield ("js", c, "document.cookie = 'where=work'")
    yield ("until", lambda: "where" in (_kept(c.profile) or {}), 12)
    check("and keeps its own apart", "where" in _kept(c.profile) and "where" not in _kept(home))
    w.go_space(app.spaces.list[0])
    yield ("wait", 300)
    # Quitting a moment after: the harness does, once this returns.
    yield ("js", a, "document.cookie = 'late=1'")
    yield ("until", lambda: home.jar.dirty, 5)
    check("one set just before quitting isn't written yet", "late" not in _kept(home))


def signins2_phase(app):
    w = app.windows[0]
    w.field.close()
    site, seen = _cookie_server()
    home = app.profile
    # As the first page there is: nothing waits for the jar.
    a = w.open_tab(f"{site}/who")
    yield ("until", lambda: "/who" in seen, 15)
    sent = dict(x.split("=", 1) for x in seen["/who"].split("; ") if x)
    check("after a restart the first page is signed in", sent == {"sid": "secret", "script": "1", "late": "1", "lasts": "1"}, str(sent))
    yield ("until", loaded(a, "/who"), 10)
    r = yield ("js", a, "document.cookie")
    check("a cookie scripts couldn't read still can't be", "sid" not in r and "script" in r, r)
    work = app.spaces.list[-1]
    w.go_space(work)
    w.field.close()
    c = w.open_tab(f"{site}/who?work")
    yield ("until", loaded(c, "who?work"), 15)
    check("each space has its own back", "where=work" in seen["/who?work"] and "late" not in seen["/who?work"], seen["/who?work"])
    w.go_space(app.spaces.list[0])

    done = []
    home.clear(lambda *_: done.append(1))
    yield ("until", lambda: done, 10)
    check("clearing the site data takes the file", not home.jar.file.exists())
    yield ("wait", 6500)
    b = w.open_tab(f"{site}/who?cleared")
    yield ("until", loaded(b, "cleared"), 10)
    check("and it stays away", not home.jar.file.exists() and seen["/who?cleared"] == "", seen["/who?cleared"])
    check("the other space keeps its own", "where" in _kept(c.profile))
    app.settings["restore_session"] = False
    c.profile.jar.changed()
    yield ("until", lambda: not c.profile.jar.file.exists(), 12)
    check("without last time's tabs nothing is kept", not c.profile.jar.file.exists())
    app.settings["restore_session"] = True


# -- reading mode ------------------------------------------------------------------

def reader_phase(app):
    w = app.windows[0]
    w.field.close()
    out = []

    def ask(tab, script):
        out.clear()
        tab.run(f"JSON.stringify((() => {{ const q = (s) => document.querySelector('#seek-reader ' + s); "
                f"const css = (s, p) => getComputedStyle(typeof s === 'string' ? q(s) : s)[p]; const text = document.body.innerText; {script} }})())",
                lambda v: out.append(json.loads(v.to_string()) if v is not None else None))
        return lambda: out

    def read(name):
        tab = w.open_tab(f"{BASE}/reader/{name}.html")
        yield ("until", loaded(tab, name), 15)
        yield ("wait", 300)
        t0 = time.monotonic()
        w.toggle_reader(tab)
        yield ("until", lambda: tab.reading, 4)
        return tab, time.monotonic() - t0

    tab, _t = yield from read("comments")
    yield ("until", ask(tab, "return [text.includes('article 7'), text.includes('Nice, thanks'), text.includes('Rail'), q('h1').textContent]"), 5)
    check("the article, without its comments or the links beside it", out == [[True, False, False, "With comments"]], str(out))
    tab, _t = yield from read("cited")
    yield ("until", ask(tab, "return [text.includes('cited 7'), text.includes('stray')]"), 5)
    check("an article full of sources is still the article", out == [[True, False]], str(out))
    tab, _t = yield from read("plain")
    yield ("until", ask(tab, "return [text.includes('bare 3'), document.querySelectorAll('h1').length]"), 5)
    check("a page that is all text", out == [[True, 1]], str(out))
    tab, _t = yield from read("breaks")
    yield ("until", ask(tab, "return [text.includes('broken 0'), text.includes('broken 8'), text.includes('Essays')]"), 5)
    check("an old page with line breaks for paragraphs", out == [[True, True, False]], str(out))
    tab, _t = yield from read("docs")
    yield ("until", ask(tab, "return [text.includes('opening.'), text.includes('noted.'), !!q('copy-button, my-note'), text.includes('all link'), q('p:not([class])').innerText.slice(0, 8)]"), 5)
    check("first paragraphs outside the box come, a site's own buttons don't", out == [[True, True, False, False, "opening."]], str(out))
    tab, _t = yield from read("none")
    check("a page of links has no article, and is left alone", not tab.reading)
    tab, took = yield from read("deep")
    check("a deep page is quick", tab.reading and took < 1.5, f"{took:.2f} s")

    tab, _t = yield from read("news")
    yield ("wait", 500)
    yield ("until", ask(tab, """return {
        order: [...document.querySelectorAll('#seek-reader > *')].slice(0, 5).map((e) => e.className || e.tagName),
        lead: !!q('#lead') && q('#lead').naturalWidth, h1: document.querySelectorAll('h1').length,
        has: ['A. Writer', 'comes down to', 'A caption', 'story 2', 'rest of it', 'boxed 1', 'last.'].filter((x) => !text.includes(x)),
        not: ['The Paper', 'Not shown', 'screen reader', 'Skip this', 'Sign up', 'aside', 'Foot'].filter((x) => document.body.textContent.includes(x))}"""), 5)
    r = out[0]
    check("the title, byline, subheading, then the picture", r["order"][0] == "H1" and r["order"][1] == "seek-from"
          and "seek-above" in r["order"][2] and r["lead"] > 100 and r["h1"] == 1, str(r))
    check("nothing of the article is missing", r["has"] == [], str(r["has"]))
    check("nothing hidden or arranged around it is there", r["not"] == [], str(r["not"]))
    yield ("until", ask(tab, """return {
        list: css('#list', 'listStyleType'), size: css('p:not([class])', 'fontSize'), ground: css(document.body, 'backgroundColor'),
        wide: document.documentElement.scrollWidth <= innerWidth, pressed: !!q('#pressed') && !q('button'), late: q('#late').naturalWidth,
        gone: ['#broken', '#ad', '#fake', 'form', 'input', 'style'].filter((s) => q(s)), film: q('#film') && q('#film').src,
        table: q('#t').parentNode.className, link: q('#link').href}"""), 5)
    r = out[0]
    check("the site's styles are gone and Seek's apply, where the site allows no others",
          r["list"] == "disc" and r["size"] == "18px" and r["ground"] in ("rgb(255, 255, 255)", "rgb(28, 28, 28)") and r["wide"], str(r))
    check("pictures: in a button, not loaded yet, broken", r["pressed"] and r["late"] > 100 and r["gone"] == [], str(r))
    check("a film stays, an ad's frame doesn't", (r["film"] or "").endswith("/embed/none") and r["table"] == "seek-wide"
          and r["link"].endswith("page2.html"), str(r))
    shot(w, "70-reader")
    for theme, ground in (("dark", "rgb(28, 28, 28)"), ("light", "rgb(255, 255, 255)")):
        app.settings["theme"] = theme
        app.apply_theme()
        yield ("wait", 600)
        yield ("until", ask(tab, "return css(document.body, 'backgroundColor')"), 5)
        check(f"it follows the window: {theme}", out == [ground], str(out))
        shot(w, f"71-reader-{theme}")
    w.toggle_reader(tab)
    yield ("wait", 300)
    yield ("until", loaded(tab, "news"), 10)
    yield ("until", ask(tab, "return [!!document.getElementById('seek-reader'), !!document.querySelector('aside')]"), 5)
    check("and the page is back as it was", not tab.reading and out == [[False, True]], str(out))


# -- what a page can't do ------------------------------------------------------------

def guard_phase(app):
    """Pages that try to pass for another site, or to reach out of the browser."""
    import socket

    w = app.windows[0]
    w.field.close()
    dead = socket.create_server(("127.0.0.1", 0))  # takes a connection and never answers
    slow = f"http://localhost:{dead.getsockname()[1]}/bank"
    page = f"{BASE}/page2.html"

    def shown():
        return w.column._host.get_label()

    a = w.open_tab(page)
    yield ("until", loaded(a), 10)
    yield ("js", a, f"location.href = '{slow}'; 1")
    yield ("until", lambda: a.loading, 5)
    yield ("wait", 500)
    asked = []
    real = permissions.ask
    permissions.ask = lambda _tab, host, *rest: (asked.append(host), rest[-1]())[0] and True
    yield ("js", a, "navigator.geolocation.getCurrentPosition(() => {}, () => {}); 1")
    yield ("wait", 500)
    permissions.ask = real
    check("a page going to a slow site keeps its own name", a.url == page and shown() == "127.0.0.1",
          f"tab says {a.url}, column {shown()!r}, WebKit {a.view.get_uri()}")
    check("and asks for the location in its own", asked == ["127.0.0.1"], str(asked))
    a.view.stop_loading()
    yield ("wait", 300)
    check("stopped, it is still there", a.url == page and shown() == "127.0.0.1", a.url)
    a.load(slow)
    yield ("wait", 500)
    typed = a.url
    yield ("js", a, f"location.href = '{BASE}/article.html'; 1")
    yield ("until", loaded(a, "article"), 10)
    check("an address you typed shows at once", typed == slow and a.url.endswith("article.html"), f"{typed}, then {a.url}")

    yield ("js", a, "history.pushState({}, '', '/elsewhere'); 1")
    yield ("wait", 300)
    check("a page's own steps show", a.url == f"{BASE}/elsewhere", a.url)

    gone = socket.create_server(("127.0.0.1", 0))
    nowhere = f"http://127.0.0.1:{gone.getsockname()[1]}/"
    gone.close()  # nothing listens there
    a.load(nowhere)
    yield ("until", lambda: not a.loading, 10)
    yield ("wait", 500)
    check("a page that can't be had says its own address", a.url == nowhere, a.url)
    a.load(page)
    yield ("until", loaded(a, "page2"), 10)

    # A popup is blank until its page comes: the opener can write in it.
    app.web_settings.set_javascript_can_open_windows_automatically(True)
    n = len(w.tabs)
    yield ("js", a, f"window.pop = window.open('{slow}'); 1")
    yield ("until", lambda: len(w.tabs) > n, 5)
    yield ("wait", 500)
    pop = w.active
    check("a popup has no name before its page", pop is not a and pop.url == "about:blank" and not w.column.site_button.get_visible(),
          f"{pop.url}, site shown {w.column.site_button.get_visible()}")
    w.close_tab(pop, really=True)
    app.web_settings.set_javascript_can_open_windows_automatically(False)
    w.select(a)

    # Links other apps open.
    class App:
        @staticmethod
        def get_display_name():
            return "Test App"

    opened = []
    real_app = Gio.AppInfo.get_default_for_uri_scheme
    Gio.AppInfo.get_default_for_uri_scheme = staticmethod(lambda scheme: App)
    a._open_external = lambda uri, scheme: opened.append(uri)
    a.load(f"{BASE}/guard.html")  # by itself, not clicked: smb, then twice an app
    yield ("until", loaded(a, "guard"), 10)
    yield ("wait", 600)
    quiet = w.get_visible_dialog() is None
    yield ("until", lambda: w.get_visible_dialog() is not None, 5)
    d = w.get_visible_dialog()
    words = (d.get_heading(), d.get_body()) if d else None
    before = list(opened)
    if d:
        d.close()
    yield ("until", lambda: w.get_visible_dialog() is None, 5)
    yield ("wait", 5000)
    check("another app opens only when you say so", quiet and words is not None and words[0] == "Open Test App?"
          and "127.0.0.1" in words[1] and not before and not opened and w.get_visible_dialog() is None,
          f"smb quiet {quiet}; asked {words}; opened {opened}; asks again {w.get_visible_dialog() is not None}")
    Gio.AppInfo.get_default_for_uri_scheme = real_app
    del a._open_external

    # A page that stops as often as it's loaded.
    for _ in range(3):
        a._on_crash(a.view, WebKit.WebProcessTerminationReason.CRASHED)
        yield ("wait", 700)
    yield ("until", lambda: a.title == "This page keeps stopping", 5)
    check("a page that keeps stopping isn't loaded for ever", a.title == "This page keeps stopping", f"{a.title!r} {a.url}")
    dead.close()

    # A page that hangs: the window goes on, and offers to stop it.
    a.load(page)
    yield ("until", loaded(a, "page2"), 10)
    b = w.open_tab(f"{BASE}/article.html")
    yield ("until", loaded(b, "article"), 10)
    w.select(a)
    a.view.evaluate_javascript("setTimeout(() => { for (;;) {} }, 50); 1", -1, None, None, None, None)
    yield ("wait", 400)
    a.view.stop_loading()
    a.view.go_back()
    yield ("until", lambda: w.get_visible_dialog() is not None, 15)
    d = w.get_visible_dialog()
    said = d.get_heading() if d else None
    ticks = []
    GLib.timeout_add(20, lambda: (ticks.append(time.monotonic()), len(ticks) < 40)[1])
    yield ("until", lambda: len(ticks) >= 40, 5)
    longest = max(y - x for x, y in zip(ticks, ticks[1:])) if len(ticks) > 1 else 9
    if d:
        d.set_close_response("yes")
        d.close()
    yield ("until", lambda: a.title == "You stopped this page", 8)
    check("a page that hangs can be stopped, and holds nothing else up", said == "This page isn't responding" and longest < 0.2
          and a.title == "You stopped this page" and b.view is not None,
          f"said {said!r}; the window's longest pause meanwhile {longest * 1000:.0f} ms; then {a.title!r}")

    # The computer's own addresses, through WebRTC.
    a.load(page)
    yield ("until", loaded(a, "page2"), 10)
    yield ("js", a, "window.ice = []; (async () => { try { const p = new RTCPeerConnection(); p.createDataChannel('x');"
                    "p.onicecandidate = (e) => e.candidate && ice.push(e.candidate.candidate); await p.setLocalDescription(await p.createOffer()); }"
                    "catch (e) { ice.push('error ' + e) } })(); 1")
    yield ("wait", 3000)
    got = []
    a.run("JSON.stringify(window.ice || [])", lambda v: got.append(v and v.to_string()))
    yield ("until", lambda: got, 5)
    info(f"WebRTC candidates: {got}")


# -- passwords ---------------------------------------------------------------------

def asleep_phase(app):
    """Tabs sleep within minutes to spare memory: nothing may be lost by it."""
    import socket
    from seek.sleeper import HEARD_WAIT_S

    w = app.windows[0]
    w.field.close()
    page = f"{BASE}/sleeper.html"
    front = w.open_tab(f"{BASE}/article.html")
    yield ("until", loaded(front, "article"), 10)

    def opened(n):
        t = w.open_tab(f"{page}?{n}")
        return t

    def slept(t, early=True):
        done = []
        w.select(front)
        t.sleep(if_idle=True, done=lambda: done.append(1), early=early)
        return lambda: bool(done)

    # The page's sessionStorage is there again before the page's own scripts.
    a = opened("a")
    yield ("until", lambda: a.title == "token null", 10)
    yield ("js", a, "sessionStorage.setItem('token', 'it\\'s \"mine\" </script> \u00e9'); 1")
    yield ("until", slept(a), 10)
    gone = a.view is None
    other = opened("other")
    w.select(a)
    yield ("until", lambda: a.title.startswith("token it"), 10)
    yield ("until", lambda: other.title.startswith("token "), 10)
    check("a sleeping page keeps its session", gone and a.title == "token it's \"mine\" </script> \u00e9", f"asleep {gone}, {a.title!r}")
    check("and no other tab gets it", other.title == "token null", other.title)
    yield ("until", lambda: not a.loading, 10)
    a.load(f"{page}?again")
    yield ("until", lambda: a.url.endswith("again") and a.title.startswith("token it"), 10)
    content = app.content
    check("handed over once, with nothing left of it", content._own[a.view.get_user_content_manager()][1] is None
          and a.session is None and content.like(a.view) is content.blocking)
    had = len(app.shield.managers)
    w.select(front)
    yield ("js", a, "sessionStorage.clear(); 1")
    yield ("until", slept(a), 10)
    check("its own script list goes with its page", not content._own and len(app.shield.managers) == had - 1,
          f"{len(content._own)} left, {had} -> {len(app.shield.managers)} managers")

    # At something: it stays for now, and sleeps when its time has come.
    b = opened("b")
    yield ("until", lambda: b.title == "token null" and not b.loading, 10)
    yield ("js", b, "setInterval(() => { document.getElementById('log').append(' more'); }, 200); 1")
    yield ("until", slept(b), 10)
    early = b.view is not None
    yield ("until", slept(b, early=False), 10)
    check("a page still being written to isn't put to sleep early", early and b.view is None, f"early awake {early}, later {b.view}")

    c = opened("c")
    yield ("until", lambda: c.title == "token null" and not c.loading, 10)
    yield ("js", c, "const i = document.createElement('iframe'); i.src = 'page2.html'; document.body.append(i);"
                    "i.onload = () => { i.contentWindow.focus(); }; 1")
    yield ("wait", 1000)
    yield ("until", slept(c), 10)
    check("nor one with a frame you were in", c.view is not None)

    # Something typed inside a component's own tree.
    d = opened("d")
    yield ("until", lambda: d.title == "token null" and not d.loading, 10)
    d.view.grab_focus()
    yield ("js", d, "const h = document.createElement('div'); document.body.append(h); const s = h.attachShadow({mode: 'open'});"
                    "s.innerHTML = '<textarea></textarea>'; s.firstChild.focus(); document.execCommand('insertText', false, 'draft'); 1")
    yield ("until", slept(d, early=False), 10)
    check("a draft in a shadow tree keeps its tab awake", d.view is not None)

    # Its panels are where they were, the one filled late too.
    p = w.open_tab(f"{BASE}/panels.html")
    yield ("until", lambda: p.title == "Panels ready" and not p.loading, 10)
    yield ("js", p, "const at = (q, y) => { document.querySelector(q).scrollTop = y; }; sessionStorage.more = 1;"
                    "at('#list', 500); at('section .p:nth-of-type(2)', 700); at('#chat', 99999); at('#still', 300); 1")
    yield ("until", slept(p, early=False), 10)
    gone = p.view is None
    w.select(p)
    yield ("until", lambda: p.title == "Panels ready" and not p.loading, 10)
    yield ("wait", 700)
    now = yield ("js", p, "JSON.stringify([...document.querySelectorAll('.p')].map((e) => Math.round(e.scrollTop)))")
    check("a page's own panels keep their place", gone and json.loads(json.loads(now) if now.startswith('"') else now) == [500, 0, 700, 3800, 0], str(now))

    # A pop-up its page can still talk to; a plain link's new tab has no such tie.
    t = w.open_tab(f"{BASE}/tied.html", select=True)
    yield ("until", loaded(t, "tied"), 10)
    app.web_settings.set_javascript_can_open_windows_automatically(True)
    before = list(w.tabs)
    yield ("js", t, "window.up = window.open('page2.html?up'); 1")
    app.web_settings.set_javascript_can_open_windows_automatically(False)
    yield ("until", lambda: len(w.tabs) > len(before), 5)
    up = next(x for x in w.tabs if x not in before)
    yield ("until", loaded(up, "up"), 10)
    w.select(front)
    yield ("wait", 500)
    why = [t.keeps_awake(), up.keeps_awake()]
    yield ("until", slept(t, early=False), 10)
    yield ("js", up, "opener.postMessage('the answer', '*'); 1")
    yield ("until", lambda: t.title == "got the answer", 5)
    check("a page and the pop-up that answers it stay awake", why == ["tied to a pop-up"] * 2 and t.title == "got the answer", f"{why} {t.title!r}")
    w.close_tab(up, really=True, remember=False)
    yield ("wait", 300)
    check("until the pop-up is closed", t.keeps_awake() is None, str(t.keeps_awake()))
    before = list(w.tabs)
    w.select(t)
    yield ("js", t, "document.getElementById('link').click(); 1")
    yield ("until", lambda: len(w.tabs) > len(before), 5)
    plain = next(x for x in w.tabs if x not in before)
    yield ("until", loaded(plain, "page2"), 10)
    w.select(front)
    yield ("wait", 500)
    why = [t.keeps_awake(), plain.keeps_awake()]
    yield ("until", slept(t, early=False), 10)
    check("a plain link's new tab lets it sleep", why == [None, None] and t.view is None and plain.view is not None, str(why))

    # An upload under way.
    dead = socket.create_server(("127.0.0.1", 0))
    e = opened("e")
    yield ("until", lambda: e.title == "token null" and not e.loading and not e.sending, 10)
    rest = (dict(e.sending), e.keeps_awake())
    yield ("js", e, f"window.up = new AbortController(); fetch('http://127.0.0.1:{dead.getsockname()[1]}/', "
                    "{method: 'POST', mode: 'no-cors', body: 'x', signal: up.signal}).catch(() => {}); 1")
    yield ("until", lambda: bool(e.sending), 5)
    w.select(front)
    during = e.keeps_awake()
    yield ("js", e, "up.abort(); 1")
    yield ("until", lambda: not e.sending, 5)
    check("an upload keeps its tab awake until it's over", rest == ({}, "on screen") and during == "sending something"
          and e.keeps_awake() is None, f"before {rest}, during {during!r}, after {e.keeps_awake()!r} {e.sending}")
    dead.close()

    # A track paused a while ago, by the clock and when memory is short.
    long_ago = time.time() - 3600
    e.last_active, e.heard = long_ago, long_ago
    by_clock = e in app.sleeper.idle(600, HEARD_WAIT_S)
    check("a paused track waits longer, unless memory is short", not by_clock and e in app.sleeper.idle(600), f"by the clock {by_clock}")
    e.heard = 0.0

    class Sound:
        on = False

        def is_playing_audio(self):
            return self.on

    sound, marks = Sound(), []
    was, e.view, e.listen = e.view, sound, (lambda: None)
    for lasted in (1, 30):
        sound.on = True
        e._on_sound(sound, None)
        e._began -= lasted
        sound.on = False
        e._on_sound(sound, None)
        marks.append(bool(e.heard))
        e.heard = 0.0
    e.view = was
    del e.listen
    check("a blip isn't a track", marks == [False, True], str(marks))

    # Only as many as it takes, the longest left first; never the last one left.
    tabs = [opened(f"f{i}") for i in range(4)]
    for t in tabs:
        yield ("until", lambda t=t: t.title == "token null" and not t.loading, 10)
        yield ("js", t, "window.held = Array.from({length: 40}, () => new Uint8Array(1 << 20).fill(7)); 1")
    for t in [t for t in w.all_tabs() if t is not front and t not in tabs]:  # the last phase's too
        w.close_tab(t, really=True, remember=False)
    w.select(front)
    for i, t in enumerate(tabs):
        t.last_active, t.stirred = time.time() - 300 + i, 0.0
    yield ("wait", 2500)
    app.settings["pages_recent_mb"] = memory.pages_mb() - 30
    app.sleeper.fit_recent()
    yield ("until", lambda: not app.sleeper.busy, 20)
    some = [t.view is None for t in tabs]
    app.settings["pages_recent_mb"] = 1
    app.sleeper.fit_recent()
    yield ("until", lambda: not app.sleeper.busy, 40)
    most = [t.view is None for t in tabs]
    app.settings["pages_recent_mb"] = 0
    check("the recent pages stay, the others make room", some == [True, False, False, False] and most == [True, True, True, False]
          and front.view is not None, f"a little over {some}, far over {most}")

    # A site told to stay awake stays, whatever memory says.
    for i, t in enumerate(tabs):
        t.wake()
    yield ("until", lambda: all(t.view is not None and not t.loading for t in tabs), 20)
    w.select(tabs[0])
    yield ("wait", 300)
    w.open_site_card(tabs[0])
    switch = w.site_card.awake
    was = switch.get_active()
    switch.set_active(True)
    w.site_card.close()
    w.select(front)
    host = app.settings["awake_sites"]
    for t in tabs:
        t.last_active, t.stirred = time.time() - 9000, 0.0
    kept = [t.keeps_awake() for t in tabs]
    check("the site card keeps a site awake", not was and host == ["127.0.0.1"] and kept == ["kept awake"] * 4
          and not any(t in app.sleeper.idle(0) for t in tabs), f"{host} {kept}")
    tabs[0].keep_awake(False)
    check("and lets it sleep again", app.settings["awake_sites"] == [] and tabs[0].keeps_awake() is None, str(tabs[0].keeps_awake()))

    # Many opened at once: a few load, the rest wait for room, or for you.
    for t in tabs:
        w.close_tab(t, really=True)
    app.settings["pages_recent_mb"] = 1
    many = [w.open_tab(f"{page}?many{i}", select=False) for i in range(8)]
    yield ("until", lambda: all(t.view is not None and not t.loading for t in many[:4]), 15)
    yield ("wait", 1500)
    first = [t.view is not None for t in many]
    w.select(many[7])
    yield ("until", loaded(many[7], "many7"), 10)
    chosen = [t.view is not None for t in many]
    w.select(front)
    many[0].sleep()
    yield ("until", lambda: many[0].view is None, 10)
    app.load_queue._go_on()
    yield ("wait", 800)
    check("one gone to sleep unseen makes no room for the next", many[4].view is None and many[7].view is not None)
    for t in many:
        t.ahead -= 3600 if t.ahead else 0
    late = w.open_tab(f"{page}?late", select=False)
    yield ("wait", 800)
    check("a link opened later doesn't wait for them", late.view is not None)
    w.close_tab(late, really=True)
    many[0].wake()
    app.settings["pages_recent_mb"] = 5000
    yield ("until", lambda: all(t.view is not None for t in many), 20)
    check("many opened at once load a few at a time", first == [True] * 4 + [False] * 4 and chosen == [True] * 4 + [False] * 3 + [True]
          and all(t.view is not None for t in many), f"at first {first}, one chosen {chosen}, then {[t.view is not None for t in many]}")
    app.settings["pages_recent_mb"] = 0
    for t in many:
        w.close_tab(t, really=True)


def sync_phase(app):
    """Between this Seek and a pretended second computer in the same folder."""
    from pathlib import Path
    from seek import sync as S

    w = app.windows[0]
    w.field.close()
    app.settings["save_passwords"] = True
    marks, store = app.bookmarks, app.passwords.store
    marks.tree = []
    marks.add("Mine", "https://mine.example/")
    app.history.visit("https://seen.example/page", "Seen here")
    shared = Path(tempfile.mkdtemp())
    w.open_page("sync")
    page = w.active.native
    yield ("wait", 500)
    shot(w, "50-sync-off")
    page.use(str(shared))
    yield ("until", lambda: app.sync.last, 15)
    yield ("wait", 300)
    phrase = app.sync.phrase
    check("started, with a phrase to write down", bool(app.sync.last) and any(phrase in x for x in texts(page)), app.sync.status)
    shot(w, "51-sync-on")
    folder = shared / "Seek Sync"
    kept = S.storage.DATA / "sync.json"
    check("the phrase is in the keyring alone", phrase not in kept.read_text() and phrase.encode() not in S.BASE.read_bytes()
          and not any(b"mine.example" in f.read_bytes() for f in [*folder.iterdir(), S.BASE]))

    # The other one joins.
    _f, _p, key = S.set_up(shared, phrase)
    other, state = "0" * 16, {}
    settings = {f"set:{k}": app.settings[k] for k in S.SHARED}

    def there(tree, visits=None, passwords=None, **more):
        current = {"settings": {**settings, **more}}
        if passwords is not None:
            current["passwords"] = passwords
        state.update(S.exchange(folder, key, other, {"name": "Laptop", "tree": tree, "current": current, "history": visits or {}},
                                dict(state), time.time(), True))
        return S.syncing.grown(S.syncing.live(state["items"], "bookmarks"))

    tree = there([])
    check("it gets what is here", [n["title"] for n in tree] == ["Mine"] and "https://seen.example/page" in state["visits"], str(tree))
    tree.append({"id": "9" * 32, "title": "Theirs", "url": "https://theirs.example/"})
    account = 'pw:["bank.example", "me"]'
    there(tree, {"https://read.there/": ["Read there", 2, time.time()]}, {account: ["https", "made-up 1"]},
          **{"set:group_links": not app.settings["group_links"]})
    had_bar = settings["set:group_links"]
    yield ("until", lambda: marks.find("https://theirs.example/"), 15)
    yield ("until", lambda: not app.sync.busy, 5)
    check("what it adds comes here by itself", [n["title"] for n in marks.tree] == ["Mine", "Theirs"]
          and any(u == "https://read.there/" for u, *_ in app.history.entries()) and app.settings["group_links"] is not had_bar)
    rows = [r for r in store.rows or () if r.host == "bank.example"]
    check("but no password, until that is switched on", not rows)
    app.sync.include("passwords", True)
    yield ("until", lambda: any(r.host == "bank.example" for r in store.rows or ()), 15)
    yield ("until", lambda: not app.sync.busy, 5)
    got = []
    rows = [r for r in store.rows or () if r.host == "bank.example"]
    if rows:
        store.secret(rows[0], got.append)
        yield ("until", lambda: got, 5)
    check("then it does", got == ["made-up 1"], str(rows))

    # Changed and deleted here.
    marks.remove(marks.tree[0])
    store.save("bank.example", "me", "https", "made-up 2")
    app.history.delete(["https://read.there/"])

    def gone():
        value = S.unseal(key, S.read(folder / f"{app.sync.place['device']}.seek"), f"{app.sync.place['device']}.seek") or {}
        return value.get("items", {}).get(account, [None])[0] == ["https", "made-up 2"]

    yield ("until", gone, 20)
    yield ("until", lambda: not app.sync.busy, 5)
    tree = there(tree, {"https://read.there/": ["Read there", 2, time.time() - 60]}, {account: ["https", "made-up 1"]},
                 **{"set:group_links": app.settings["group_links"]})
    check("what changes here goes there", [n["title"] for n in tree] == ["Theirs"]
          and state["items"][account][0] == ["https", "made-up 2"] and state["drop"] == ["https://read.there/"],
          f"{[n['title'] for n in tree]} {state['drop']}")

    # Started again, as after a restart; then the keyring says no.
    before = [(r.host, r.user) for r in store.rows]
    s = app._sync
    s.key, s.phrase, s.state, s.last = None, None, {}, None
    s.wake()
    yield ("until", lambda: s.last, 15)
    check("it goes on after a restart", bool(s.last) and s.phrase == phrase and [n["title"] for n in marks.tree] == ["Theirs"]
          and [(r.host, r.user) for r in store.rows] == before, f"{s.status} {before}")
    given, store.secret = store.secret, lambda _r, then: then(None)
    s.state["read"] = {}
    s.soon(0)
    yield ("wait", 1500)
    store.secret = given
    now = S.syncing.live(s.state["items"], "passwords")
    check("a password the keyring won't give isn't deleted", now.get(account) == ["https", "made-up 2"], str(list(now)))

    # The folder goes away, and comes back.
    away = shared / "away"
    folder.rename(away)
    s.soon(0)
    yield ("until", lambda: s.status, 10)
    check("a folder that's gone is said, and nothing is lost", "isn't there" in s.status and len(marks.tree) == 1
          and not folder.exists(), s.status)
    away.rename(folder)
    s.soon(0)
    yield ("until", lambda: not s.status, 10)
    check("and it goes on when it's back", not s.status and len(marks.tree) == 1, s.status)
    yield ("until", lambda: not s.busy, 5)
    mine = s.place["device"]
    s.stop()
    yield ("until", lambda: not list(folder.glob(f"{mine}*")), 10)
    check("stopping leaves everything where it is", len(marks.tree) == 1 and store.rows and not kept.exists() and not S.BASE.exists()
          and (folder / f"{other}.seek").exists() and not list(folder.glob(f"{mine}*")))
    phrases = []
    S.kept_phrase(store.tag, phrases.append)
    yield ("until", lambda: phrases, 5)
    check("and forgets the phrase", phrases == [None])
    page.use(str(shared))
    yield ("wait", 500)
    shot(w, "52-sync-join")
    page.entry.set_text("wrong " + phrase)
    page.join()
    yield ("until", lambda: "phrase" in page.said, 10)
    check("a wrong phrase is turned away", "isn't this folder's" in page.said and not s.on, page.said)
    page.entry.set_text(phrase.replace("-", " ").upper())
    page.join()
    yield ("until", lambda: s.last and s.on and not s.busy, 15)
    check("the right one joins, and doubles nothing", s.on and [n["title"] for n in marks.tree] == ["Theirs"], page.said)
    s.stop()
    yield ("wait", 500)


def boards_phase(app):
    """Boards: saving a page, a picture and a link, notes, moving, playing, and memory."""
    from gi.repository import GdkPixbuf
    w = app.windows[0]
    w.field.close()
    t = w.open_tab(f"{BASE}/article.html", select=True)
    yield ("until", lambda: loaded(t)() and t.title, 10)
    yield ("wait", 300)
    key(w, Gdk.KEY_e, C | S)
    yield ("until", lambda: w.active.native is not None and w.active.native.get_mapped(), 5)
    bt = w.active
    check("Ctrl+Shift+E opens the boards, empty, saying how", any("Ctrl+Shift+S" in x for x in texts(bt.native)) and bt.title == "Boards")
    w.select(t)
    pop = w.save_to_board()
    yield ("wait", 300)
    check("Ctrl+Shift+S asks for a first board", "Save page to" in texts(pop), str(texts(pop)))
    pop.new.set_text("Shoes")
    pop.note.set_text("Nice type")
    pop.new.emit("activate")
    yield ("wait", 500)
    boards = app.boards
    shoes = boards.list[0]
    one = shoes["items"][0]
    check("the page is on it, with its note", (one["kind"], one["title"], one["note"]) == ("link", "The Quiet Article", "Nice type"), str(one))
    key(w, Gdk.KEY_s, C | S)
    yield ("wait", 300)
    w.save_to_board().save(shoes)
    yield ("wait", 300)
    check("the same page isn't there twice", len(shoes["items"]) == 1)

    def png(wide, tall, colour):
        p = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, wide, tall)
        p.fill(colour)
        return bytes(p.save_to_bufferv("png", [], [])[1])

    data = "data:image/png;base64," + base64.b64encode(png(600, 400, 0xCC5544FF)).decode()
    w.save_to_board(t, picture=data).save(shoes)
    yield ("until", lambda: len(shoes["items"]) == 2, 8)
    pic = shoes["items"][0]
    check("a picture of a page, with where it came from", (pic["kind"], pic["url"], pic["w"]) == ("picture", t.url, 480), str(pic))
    w.select(bt)
    yield ("wait", 500)
    check("a tile for the board", "2 items" in texts(bt.native), str(texts(bt.native)))
    press(bt.native, "Shoes")
    yield ("until", lambda: bt.url.endswith(shoes["id"]) and bt.native.get_mapped(), 5)
    yield ("wait", 300)
    page = bt.native
    check("it opens in the same tab, by its name", bt.title == "Shoes" and w.active is bt)
    page.entry.set_text("Soles in cork, not rubber")
    page.entry.emit("activate")
    page.entry.set_text(f"{BASE}/video.html")
    page.entry.emit("activate")
    yield ("until", lambda: shoes["items"][0]["title"], 8)
    check("a note and a link typed on the board", [i["kind"] for i in shoes["items"]] == ["link", "note", "picture", "link"]
          and page.entry.get_text() == "", str(shoes["items"][0]))
    video = boards.add(shoes, "video", "https://www.youtube.com/watch?v=aaaaaaaaaaa", "A made-up film", pic="", size=(0, 0))
    for i in range(40):
        page.put_picture(png(300, 200 + i * 9, 0x224466FF + (i * 5 << 24)), f"P{i}")
    yield ("until", lambda: len(shoes["items"]) == 45, 20)
    yield ("until", lambda: page.scroller.get_vadjustment().get_upper() > 5000, 8)  # laid out late here
    yield ("wait", 3000)
    on = [s for s in page._shapes if s.picture.get_paintable() is not None]
    check("only the pictures in sight are in memory", 0 < len(on) < 30 and len(page._shapes) == 41, f"{len(on)} of {len(page._shapes)}")
    first = on[0]
    a = page.scroller.get_vadjustment()
    a.set_value(a.get_upper())
    yield ("wait", 3000)
    check("and they change with scrolling", first.picture.get_paintable() is None and page._shapes[-1].picture.get_paintable() is not None,
          f"{a.get_value()} of {a.get_upper()}, first {first.picture.get_paintable() is None}, still a card {first in page._shapes}, last {page._shapes[-1].picture.get_paintable() is not None}")
    at = [bounds(c, page.grid) for c in page.grid.children()]
    hits = [(x, y) for i, x in enumerate(at) for y in at[i + 1:] if x[0] < y[0] + y[2] and y[0] < x[0] + x[2] and x[1] < y[1] + y[3] and y[1] < x[1] + x[3]]
    check("no card lies over another", not hits and len({round(x[0]) for x in at}) >= (3 if page.grid.get_width() > 900 else 2), f"{len(hits)}, {sorted({round(x[0]) for x in at})}")
    page.find.set_text("cork")
    yield ("until", lambda: len(list(page.grid.children())) == 1, 5)
    note = next(iter(page.grid.children())).item
    check("finding on the board", note["note"].startswith("Soles"))
    pop = page.edit(note, next(iter(page.grid.children())))
    yield ("wait", 300)
    pop.card.note.get_buffer().set_text("Soles in cork")
    pop.card.save()
    yield ("wait", 300)
    check("a note is edited in place", note["note"] == "Soles in cork" and "Soles in cork" in texts(page))
    page.find.set_text("")
    for i in [i for i in shoes["items"] if i["title"].startswith("P")][:34]:
        boards.take_out(i)
    boards.move(note, shoes, None)
    boards.move(video, shoes, None)
    yield ("wait", 600)
    a.set_value(0)
    yield ("wait", 400)
    picture(w.root, "95-board.png")
    n = len(w.tabs)
    boards.edit(video, url=f"{BASE}/video.html?2")
    page.use(video)
    yield ("until", lambda: w.peek_panel.is_open() and w.peek_panel.tab.view is not None, 8)
    check("a video plays over the board", len(w.tabs) == n and w.active is bt)
    w.peek_panel.close()
    other = boards.new("Lamps")
    boards.move(video, other)
    boards.move(pic, other)
    page.go()
    yield ("until", lambda: bt.native is not None and bt.native.get_mapped() and bt.native.open == "", 5)
    yield ("wait", 500)
    picture(w.root, "96-boards.png")
    check("moved to another board", [len(b["items"]) for b in boards.list][0] == 2 and "Lamps" in texts(bt.native))
    app.settings["glass"] = True
    app.show_glass()
    yield ("until", lambda: app._glass._css is not None, 5)
    yield ("wait", 300)
    picture(w.root, "96-boards-glass-closed.png")
    from seek.board_looks import Folder
    folders = [f for f in walk(bt.native) if isinstance(f, Folder)]
    for f in folders:
        f.fan(True)
    yield ("wait", 900)
    check("two folders, in Seek's grey", len(folders) == 2 and all(f.colour is None and not f.pattern for f in folders))
    boards.dress(boards.list[0], ("blue", "dots"))
    yield ("wait", 300)
    worn = next(f for f in walk(bt.native) if isinstance(f, Folder))
    check("a skin chosen, and worn", worn.colour is not None and worn.pattern == "dots" and worn.words.has_css_class("on-colour"))
    for theme in ("light", "dark"):
        app.settings["theme"] = theme
        app.apply_theme()
        yield ("wait", 400)
        picture(w.root, f"96-boards-glass-{theme}.png")
    app.settings["theme"] = "system"
    app.apply_theme()
    app.settings["glass"] = False
    for f in folders:
        f.fan(False)
    pop = w.save_to_board(t)
    yield ("wait", 300)
    check("the board used last is offered first", texts(pop).index("Lamps") < texts(pop).index("Shoes"), str(texts(pop)))
    pop.popdown()
    yield ("wait", 200)
    files = {f.name for f in boards.folder.iterdir()}
    kept = {i["pic"] for b in boards.list for i in b["items"] if i["pic"]}
    check("no picture is left behind", files == kept | {k + ".small" for k in kept}, f"{len(files)} {len(kept)}")
    from seek.boards import Boards
    check("it is all there after a restart", Boards().list == boards.list)


def folders_phase(app):
    """Downloads in a folder of their site's, or their kind's."""
    from seek import downloads as D
    from seek import folders as F
    from seek import folders_card
    w = app.windows[0]
    w.field.close()
    home, code = tempfile.mkdtemp(), tempfile.mkdtemp()
    s = app.settings
    s["downloads_folder"] = home
    away = f"http://localhost:{PORT}"  # the page's site; the files are on 127.0.0.1

    def came(n):
        return lambda: len(app.downloads.items) == n and app.downloads.items[0].state == D.DONE

    def where():
        return os.path.relpath(app.downloads.items[0].path, "/tmp")

    t = w.open_tab(f"{away}/article.html", select=True)
    yield ("until", lambda: loaded(t)() and t.title, 10)
    t.run(f"location.href = '{BASE}/files.zip'")
    yield ("until", came(1), 10)
    check("nothing chosen: in Downloads", app.downloads.items[0].path == os.path.join(home, "files.zip"), where())
    s["downloads_by_kind"] = True
    t.run(f"location.href = '{BASE}/files.zip'")
    yield ("until", came(2), 10)
    check("sorted by type", app.downloads.items[0].path == os.path.join(home, "Archives", "files.zip"), where())
    F.set_site(s, "localhost", code)
    t.run(f"location.href = '{BASE}/files.zip'")
    yield ("until", came(3), 10)
    check("the page's site has a folder, wherever the file is", app.downloads.items[0].path == os.path.join(code, "files.zip"), where())
    n = len(w.tabs)
    t.run(f"const a = document.createElement('a'); a.href = '{BASE}/files.zip'; a.target = '_blank'; document.body.append(a); a.click()")
    yield ("until", came(4), 10)
    yield ("wait", 500)
    check("so has a link that opens a tab", app.downloads.items[0].path == os.path.join(code, "files (2).zip"), where())
    check("and leaves no empty tab", len(w.tabs) == n and w.active is t, f"{n} {len(w.tabs)}")
    os.remove(app.downloads.items[0].path)
    app.downloads.retry(app.downloads.items[0])
    yield ("until", came(4), 10)
    check("Retry goes to the same folder", app.downloads.items[0].path == os.path.join(code, "files (2).zip"), where())
    w.select(t)
    w.open_site_card(t)
    yield ("wait", 400)
    card = w.site_card
    check("the site card says where", card.is_open() and card.folder_label.get_label() == F.short(code), str(texts(card)))
    picture(card.get_child(), "97-card.png")
    w.close_site_card()
    d = folders_card.manage(w)
    yield ("until", lambda: F.short(code) in texts(d), 6)
    check("and the dialog", "localhost" in texts(d) and F.short(code) in texts(d), str(texts(d)))
    picture(d.get_child(), "98-folders.png")
    d.close()
    yield ("wait", 400)
    shutil.rmtree(code)
    t.run(f"location.href = '{BASE}/files.zip'")
    yield ("until", came(5), 10)
    check("a folder that is gone isn't made anew", os.path.dirname(app.downloads.items[0].path) == os.path.join(home, "Archives")
          and not os.path.exists(code), where())
    w.open_site_card(t)
    yield ("wait", 300)
    w.site_card.folder_reset.emit("clicked")
    yield ("wait", 300)
    check("Reset, from the card", F.rules(s) == {} and w.site_card.folder_label.get_label() == F.short(home))
    w.close_site_card()
    yield ("wait", 300)
    w.open_page("settings")
    yield ("wait", 500)
    w.active.native.find.set_text("folder")
    yield ("wait", 400)
    seen = texts(w.active.native)
    check("settings has both", "Sort them by type" in seen and "Folders for sites" in seen, str(seen))
    shot(w, "99-folder-settings")
    shutil.rmtree(home)


def glass_phase(app):
    """The frosted look: off until asked for, there at once, gone again."""
    import sys as _s
    from seek import memory
    w = app.windows[0]
    w.field.close()
    t = w.open_tab(f"{BASE}/article.html", select=True)
    for name in ("tall", "video"):
        w.open_tab(f"{BASE}/{name}.html", select=False)
    yield ("until", lambda: loaded(t)() and t.title, 10)
    check("off, nothing of it is loaded", "seek.glass" not in _s.modules)
    before = memory.pss_mb()
    app.settings["glass"] = True
    app.show_glass()
    yield ("until", lambda: app._glass._css is not None, 5)
    yield ("wait", 500)
    from seek import glass as G
    check("on, it is drawn and kept for next time", G.FILE.exists() and app._glass._css is not None)
    grew = memory.pss_mb() - before
    check("it costs next to nothing", grew < 12, f"{grew:.1f} MB")
    for theme in ("light", "dark"):
        app.settings["theme"] = theme
        app.apply_theme()
        for strength in (30, 60, 100):
            app.settings["glass_strength"] = strength
            yield ("wait", 500)
            shot(w, f"93-glass-{theme}-{strength}")
        w.field.open("new")
        yield ("wait", 500)
        shot(w, f"93-glass-{theme}-field")
        w.field.close()
        w.fold(True)
        w._slide(True)
        yield ("wait", 600)
        shot(w, f"93-glass-{theme}-over")
        w.fold(False)
        yield ("wait", 400)
    app.settings["theme"] = "system"
    app.apply_theme()
    app.settings["glass"] = False
    check("off again, the look is as it was", app._glass._css is None)


def scripts_phase(app):
    """The filter lists' scripts (scriptlets.js): each does its work on the
    site a list names, leaves the rest of that page alone, and doesn't run on
    any other site, nor where blocking is off."""
    import subprocess
    from seek import shield
    w = app.windows[0]
    w.field.close()
    made = os.path.join(os.environ["SEEK_PROFILE"], "made")
    os.makedirs(made)
    lines = os.path.join(made, "ublock-test.txt")
    shutil.copy(os.path.join(HERE, "site", "scripts", "list.txt"), lines)
    subprocess.run([shield.compiler_path(), made, lines], check=True, capture_output=True)
    shutil.copy(os.path.join(made, "pages", "pages.bin"), shield.PAGES / "pages.bin")
    port = BASE.rsplit(":", 1)[1]

    def site(host, page="page"):
        return f"http://{host}.localhost:{port}/scripts/{page}.html"

    def got(url, ready="got.done"):
        tab, out = w.open_tab(url, select=True), []

        def asked(tab, what, out):
            out.clear()
            tab.view.evaluate_javascript(f"JSON.stringify({what})", -1, None, None, None,
                                         lambda v, r: out.append(json.loads(v.evaluate_javascript_finish(r).to_string())))
            return lambda: out

        yield ("until", loaded(tab), 10)
        for _ in range(40):
            yield ("until", asked(tab, f"!!(window.got && {ready})", out), 5)
            if out == [True]:
                break
            yield ("wait", 200)
        yield ("until", asked(tab, "got", out), 5)
        return tab, (out[0] if out else {})

    native = "function {}() {{\n    [native code]\n}}"
    plain = {
        "set": [True, 5, False], "aopr": 1, "aopw": 1, "aost": 2, "aost other": 3, "nowoif": "open",
        "native": [native.format("setTimeout"), native.format("eval"), "fetch"], "tooFar": "undefined",
        "eval": [2, 2], "json": '{"player":{"ads":[1],"id":2},"list":[{"isAd":1},{"id":3}]}',
        "acs": "ran", "acs other": "ran", "rmnt": "ran", "rpnt": 30,
        "fetch": '{"ads": 1, "title": "real"}', "fetch pruned": '{"ads": 1, "title": "real"}',
        "xhr": [200, '{"ads": 1, "title": "real"}'], "xhr pruned": [200, '{"ads": 1, "title": "real"}'],
        "click": ["popUnder", "menu"], "onclick": 1, "popup": False, "body": "no-scroll wide",
        "timers": ["adEvery", "adTimer", "goodEvery", "goodTimer"]}
    changed = {
        "set": [False, 5, True], "aopr": "stopped", "aopw": "stopped", "aost": "stopped",
        "popup": True, "eval": [None, 2], "json": '{"player":{"id":2},"list":[{"id":3}]}',
        "acs": None, "rmnt": None, "rpnt": 0, "fetch": "", "fetch pruned": '{"title":"real"}',
        "xhr": [200, "{}"], "xhr pruned": [200, '{"title":"real"}'],
        "click": ["menu"], "onclick": 0, "body": "wide", "timers": ["goodEvery", "goodTimer", "waited"]}

    def same(name, found, wanted):
        for k, v in wanted.items():
            now = found.get(k)
            if k == "timers" and v is plain["timers"] and now:
                now = sorted(set(now))
            check(f"{name}: {k}", now == v, str(now))

    _t, found = yield from got(site("shop"))
    same("asked for", found, {**plain, **changed})
    _t, found = yield from got(site("other"))
    check("another site is left alone", {k: v for k, v in found.items() if k not in ("timers", "rtc", "done")}
          == {k: v for k, v in plain.items() if k != "timers"}, str(found))
    tab, found = yield from got(site("outer", "frames"), "got && got.frame && got.other && got.srcdoc")
    check("a frame gets its own site's", found.get("frame") == ["boolean", "boolean"] and found.get("other") == ["undefined", "boolean"], str(found))
    check("one written by the page gets the page's", found.get("srcdoc") == ["undefined", "boolean"], str(found))

    app.shield.set_allowed("shop.localhost", True)
    _t, found = yield from got(site("shop"))
    check("not where blocking is off", found.get("set") == plain["set"] and found.get("rmnt") == "ran", str(found.get("set")))
    app.shield.set_allowed("shop.localhost", False)
    app.settings["block_ads"] = False
    _t, found = yield from got(site("shop"))
    check("nor with the blocker off", found.get("set") == plain["set"], str(found.get("set")))
    app.settings["block_ads"] = True
    _t, found = yield from got(site("shop"))
    check("and on again", found.get("set") == changed["set"], str(found.get("set")))


def weigh_phase(app):
    """What each tab holds: right, by the tab, and on a page of its own."""
    from seek import weigh
    w = app.windows[0]
    w.field.close()
    check("the helper is built", weigh.there())
    tabs = [w.open_tab(f"{BASE}/article.html?{n}", select=True) for n in (0, 60, 200)]
    yield ("until", lambda: all(loaded(t)() for t in tabs), 15)
    for t, n in zip(tabs, (0, 60, 200)):
        t.run(f"window.held = new Uint8Array({n} << 20).fill(7); 0")
    yield ("wait", 1500)
    got = []
    began = time.monotonic()
    weigh.ask(tabs, got.append)
    yield ("until", lambda: got, 5)
    took = 1000 * (time.monotonic() - began)
    mb = [got[0].get(t, (0, 0))[1] for t in tabs]
    check("each says what it holds", len(got[0]) == 3 and abs(mb[1] - mb[0] - 60) < 25 and abs(mb[2] - mb[0] - 200) < 35,
          f"{[round(x) for x in mb]} MB in {took:.0f} ms")
    check("and they are different processes", len({p for p, _mb in got[0].values()}) == 3)
    col, heavy = w.column, tabs[2]
    row = col._slots[heavy].row
    col._over(heavy)
    yield ("until", lambda: row.title.get_label().endswith(" MB"), 4)
    check("resting on a tab shows it", row.title.get_label().endswith(" MB") and abs(int(row.title.get_label().split()[0]) - mb[2]) < 40, row.title.get_label())
    picture(w.root, "98-tab.png")
    col._over(None)
    check("leaving brings the title back", row.title.get_label() == heavy.display_title)
    app.settings["tab_memory"] = False
    col._over(heavy)
    yield ("wait", 1500)
    check("not with the setting off", row.title.get_label() == heavy.display_title)
    col._over(None)
    app.settings["tab_memory"] = True
    private = app.new_window(private=True)
    hidden = private.open_tab(f"{BASE}/video.html", select=True)
    yield ("until", lambda: loaded(hidden)(), 10)
    w.present()
    mt = w.open_page("memory")
    page = None
    yield ("until", lambda: mt.native is not None and len(mt.native._rows) == 4, 8)
    page = mt.native
    page._pointer = SimpleNamespace(contains_pointer=lambda: False)  # rows hold still under the real mouse
    page.fill()
    yield ("wait", 600)
    figures = [int(f.get_label().split()[0]) for f in page._rows.values()]
    check("the page lists them, heaviest first", figures == sorted(figures, reverse=True) and next(iter(page._rows)) is heavy, str(figures))
    tabs[0].run("window.held = new Uint8Array(420 << 20).fill(7); 0")
    yield ("until", lambda: next(iter(page._rows)) is tabs[0], 9)
    check("one that grows goes up", next(iter(page._rows)) is tabs[0])
    said = texts(page)
    check("a private tab isn't named", "A private tab" in said and not any("Video" in s or "video.html" in s for s in said), str(said))
    picture(w.root, "98-memory.png")
    held = []
    page._weighed = lambda got, was=page._weighed: (held.append(1), was(got))
    yield ("until", lambda: held, 6)
    check("the figures renew", all(f.get_label() for f in page._rows.values()))
    opener, popup = yield from shared_pair(w, tag="weigh")
    w.select(mt)
    yield ("until", lambda: opener in page._rows and popup in page._rows and page._rows[popup].get_label(), 9)
    pair = sorted(page._rows[t].get_label() for t in (opener, popup))
    check("a popup shares its opener's", pair[1] == "shared" and pair[0].endswith(" MB"), str(pair))
    w.close_tab(popup)
    w.close_tab(opener)
    page._sleep(heavy)
    yield ("until", lambda: heavy not in page._rows, 8)
    check("put to sleep from there", heavy.view is None and any("1 tab asleep" in s for s in texts(page)), str(texts(page)[:4]))
    page._close(tabs[1])
    yield ("until", lambda: tabs[1] not in page._rows, 8)
    check("and closed", tabs[1] not in w.tabs)
    page._go(tabs[0])
    check("a click goes to it", w.active is tabs[0])
    yield ("wait", 300)
    check("it stops weighing out of sight", not page._timer.running)
    tabs[0].run("const end = Date.now() + 4000; while (Date.now() < end);")
    yield ("wait", 200)
    late = []
    began = time.monotonic()
    weigh.ask([tabs[0]], late.append)
    yield ("until", lambda: late, 4)
    check("a page that hangs holds nothing up", late == [{}] and time.monotonic() - began < 2, str(late))


def models_phase(app):
    """Connecting a model, and the panel that asks it about the page. The service is the test's own."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    seen, held = [], threading.Event()

    class Pretend(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _start(self, status=200):
            self.send_response(status)
            self.end_headers()

        def do_GET(self):
            ok = self.headers.get("Authorization") == "Bearer made-up"
            self._start(200 if ok else 401)
            self.wfile.write(json.dumps({"data": [{"id": "big"}, {"id": "small"}]} if ok else {"error": "no"}).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            asked = body["messages"][-1]["content"]
            if asked.endswith("fail"):
                self._start(500)
                self.wfile.write(b'{"error": {"message": "Out of order"}}')
                return
            self._start()
            for word in ("**The point:** ", "quiet is `useful`.\n", "- one\n- two <b>\n"):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": word}}]}).encode() + b"\n\n")
                self.wfile.flush()
                if asked.endswith("wait"):
                    held.wait(8)
            try:
                self.wfile.write(b"data: [DONE]\n\n")
            except OSError:
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Pretend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/v1"
    w = app.windows[0]
    w.field.close()
    check("nothing of it is read before it's asked for", "seek.llm" not in sys.modules and app._models is None)
    t = w.open_tab(f"{BASE}/article.html?secret=1", select=True)
    yield ("until", lambda: loaded(t)() and t.title, 10)
    yield ("until", lambda: t.view.get_width() > 600, 10)
    wide = t.view.get_width()
    key(w, Gdk.KEY_a, C | S)
    yield ("wait", 400)
    a = w.aside
    check("Ctrl+Shift+A opens the panel beside the page", a.get_mapped() and wide - t.view.get_width() - a.get_width() in (0, 1),  # its hairline
          f"{wide} {t.view.get_width()} {a.get_width()}")
    check("with no model, it says how to get one", "Connect a model" in texts(a) and not a.foot.get_mapped(), str(texts(a)))
    picture(w.root, "90-ask-empty.png")
    press(a, "Open Models")
    yield ("until", lambda: w.active.native is not None and w.active.native.get_mapped(), 5)
    page = w.active.native
    page.add("other")
    yield ("wait", 200)
    page.at.set_text(base)
    page.key.set_text("wrong")
    page.join()
    yield ("until", lambda: page.said and not page.busy, 5)
    check("a key that doesn't work isn't kept", "didn't accept" in page.said and not app.models.services and page.key.get_text() == "wrong")
    page.key.set_text("made-up")
    page.join()
    yield ("until", lambda: app.models.services and page.names.get("other"), 5)
    yield ("wait", 300)
    picture(w.root, "91-models.png")
    check("a good one is, in the keyring only", app.models.use == "other"
          and "made-up" not in storage.SETTINGS_FILE.read_text())
    drop = next(x for x in walk(page) if isinstance(x, Gtk.DropDown))
    drop.set_selected(1)
    yield ("wait", 300)
    check("its model is chosen on the page", app.models.model("other") == "big" and a.foot.get_visible(), app.models.model("other"))

    w.select(t)
    yield ("wait", 300)
    check("nothing was sent yet", not seen)
    press(a, "Summarise")
    yield ("until", lambda: len(a.turns) == 2, 8)
    yield ("wait", 200)
    sent = seen[-1]["messages"][-1]["content"]
    check("the page's text goes with the question", "The Quiet Article" in sent and sent.endswith("short points.") and "secret" not in sent, sent[:120])
    check("the answer is shown, its marks as looks", any(x.get_text() == "The point: quiet is useful.\n• one\n• two <b>"
          for x in walk(a) if isinstance(x, Gtk.Label)), str(texts(a)))
    picture(w.root, "92-ask.png")
    a.entry.get_buffer().set_text("And then?")
    a._send()
    yield ("until", lambda: len(a.turns) == 4, 8)
    check("the page goes once, what was said goes along", len(seen[-1]["messages"]) == 4 and seen[-1]["messages"][-1]["content"] == "And then?")
    a.entry.get_buffer().set_text("Please fail")
    a._send()
    yield ("until", lambda: a._halt is None, 8)
    b = a.entry.get_buffer()
    check("an error is said, and the question stays", "Out of order" in texts(a) and len(a.turns) == 4 and b.props.text == "Please fail", str(texts(a)[-3:]))
    b.set_text("Now wait")
    a._send()
    yield ("until", lambda: a._answer, 8)
    check("the button stops it", a.send.get_tooltip_text() == "Stop")
    a.send.emit("clicked")
    held.set()
    yield ("wait", 300)
    check("and keeps what came", a._halt is None and a.turns[-1] == ("assistant", "**The point:** ") and "Stopped" in texts(a), str(a.turns[-1]))
    a.with_page.set_active(False)
    a.clear()
    b.set_text("Hello")
    a._send()
    yield ("until", lambda: len(a.turns) == 2, 8)
    check("without the page, only the question goes", [m["content"] for m in seen[-1]["messages"][1:]] == ["Hello"])
    a.clear()
    yield ("wait", 200)
    held.clear()
    b.set_text("wait")
    a._send()
    key(w, Gdk.KEY_a, C | S)
    yield ("until", lambda: not a.get_mapped() and t.view.get_width() == wide, 6)
    check("the keys again put the panel away", not a.get_mapped() and t.view.get_width() == wide)
    p = app.new_window(private=True)
    yield ("wait", 800)
    p.field.close()
    p.show_aside(True)
    yield ("wait", 300)
    check("in a private window the page stays out unless it is ticked", not p.aside.with_page.get_active())
    gone = weakref.ref(p)
    n = len(app.models.watchers)
    p.close()
    del p
    yield ("wait", 1500)
    gc.collect()
    yield ("wait", 300)
    gc.collect()
    check("a closed window lets go of its panel", len(app.models.watchers) == n - 1 and gone() is None)
    app.models.forget("other")
    held.set()
    server.shutdown()
    server.server_close()


def passwords_phase(app):
    w = app.windows[0]
    w.field.close()
    store = app.passwords.store
    port = BASE.rsplit(":", 1)[1]
    at = lambda name, page="": f"http://{name}.localhost:{port}/signin/{page}"  # noqa: E731
    got = []

    def ask(tab, script):
        """In the page's own world, as a person's typing and clicks arrive."""
        got.clear()

        def done(v, res):
            try:
                got.append(json.loads(v.evaluate_javascript_finish(res).to_string()))
            except (GLib.Error, ValueError) as e:
                got.append(str(e))

        tab.view.evaluate_javascript(f"JSON.stringify((() => {{ {script} }})() ?? null)", -1, None, None, None, done)
        return lambda: got

    def typed(box, text):
        return (f"var b = document.getElementById('{box}'); b.focus(); b.value = {json.dumps(text)};"
                "b.dispatchEvent(new Event('input', {bubbles: true}));")

    def open_(url):
        t = w.open_tab(url)
        return t

    signin = w.signin
    offered = lambda: signin.card is not None  # noqa: E731
    said = lambda: texts(signin.card) if signin.card else []  # noqa: E731

    # Signing in, and the offer.
    t = open_(at("shop"))
    yield ("until", loaded(t, "signin"), 15)
    t.view.grab_focus()
    yield ("wait", 300)
    yield ("until", ask(t, "return [typeof window.__seekForms, typeof window.__seekToken]"), 5)
    check("the page can't see the script", got == [["undefined", "undefined"]], str(got))
    yield ("until", ask(t, typed("u", "me@made.up") + typed("p", "s3cret one") + "return 1"), 5)
    check("no list with nothing kept", not signin.is_open())
    yield ("until", ask(t, "document.getElementById('go').click()"), 5)
    yield ("until", offered, 10)
    check("a sign-in that took is offered", any("Save the password" in x for x in said()) and "me@made.up" in said(), str(said()))
    yield ("wait", 300)
    shot(w, "40-save-offer")
    signin.card.save.emit("clicked")
    yield ("until", lambda: store.rows, 5)
    check("and kept", [r[:3] for r in store.rows or ()] == [("shop.localhost", "me@made.up", "http")] and not offered(), str(store.rows))

    # Coming back.
    t.load(at("shop"))
    yield ("until", loaded(t, "signin/"), 15)
    yield ("wait", 500)
    yield ("until", ask(t, "return document.getElementById('p').value + document.getElementById('u').value"), 5)
    check("nothing is filled by itself", got == [""], str(got))
    t.view.grab_focus()
    yield ("until", ask(t, "document.getElementById('u').focus()"), 5)
    yield ("until", signin.is_open, 5)
    check("the account hangs from the box", signin.is_open() and "me@made.up" in texts(signin.pop))
    yield ("wait", 700)
    shot(signin.pop, "41-accounts")
    key(w, Gdk.KEY_Down)
    key(w, Gdk.KEY_Return)
    yield ("wait", 500)
    yield ("until", ask(t, "return [document.getElementById('u').value, document.getElementById('p').value]"), 5)
    check("picked, it fills both", got == [["me@made.up", "s3cret one"]] and not signin.is_open(), str(got))
    yield ("until", ask(t, "document.getElementById('go').click()"), 5)
    yield ("until", loaded(t, "in.html"), 10)
    yield ("wait", 2200)
    check("a known one isn't offered again", not offered())

    # A changed one; then never.
    t.load(at("shop"))
    yield ("until", loaded(t, "signin/"), 15)
    yield ("until", ask(t, typed("u", "me@made.up") + typed("p", "s3cret two") + "document.getElementById('go').click()"), 5)
    yield ("until", offered, 10)
    check("a changed one is an update", any("Update the password" in x for x in said()), str(said()))
    if offered():
        signin.card.save.emit("clicked")
    yield ("wait", 500)
    store.secret(store.rows[0], got.append)
    yield ("until", lambda: got and got[-1] == "s3cret two", 5)
    check("which replaces the old", got[-1] == "s3cret two" and len(store.rows) == 1)
    t.load(at("shop"))
    yield ("until", loaded(t, "signin/"), 15)
    yield ("until", ask(t, typed("u", "other") + typed("p", "x1") + "document.getElementById('go').click()"), 5)
    yield ("until", offered, 10)
    if offered():
        signin.card.never.emit("clicked")
    check("never for this site", app.settings["passwords_never"] == ["shop.localhost"] and len(store.rows) == 1)

    # In two steps, with no page loaded: refused, then not.
    t.load(at("bank", "steps.html?bad"))
    yield ("until", loaded(t, "?bad"), 15)
    yield ("until", ask(t, typed("u", "me@bank.made.up") + "document.getElementById('go').click()"), 5)
    yield ("wait", 400)
    yield ("until", ask(t, typed("p", "wrong") + "document.getElementById('go2').click()"), 5)
    yield ("wait", 3500)
    check("a refused one isn't offered", not offered(), str(said()))
    t.load(at("bank", "steps.html"))
    yield ("until", loaded(t, "steps.html"), 15)
    yield ("wait", 300)
    yield ("until", ask(t, typed("u", "me@bank.made.up") + "document.getElementById('go').click()"), 5)
    yield ("wait", 400)
    yield ("until", ask(t, typed("p", "right") + "document.getElementById('go2').click()"), 5)
    yield ("until", offered, 8)
    check("two steps are one account", "me@bank.made.up" in said(), str(said()))
    if offered():
        signin.card.save.emit("clicked")
    yield ("wait", 400)
    t.load(at("bank", "steps.html"))
    yield ("until", loaded(t, "steps.html"), 15)
    t.view.grab_focus()
    yield ("wait", 300)
    yield ("until", ask(t, "document.getElementById('u').focus()"), 5)
    yield ("until", signin.is_open, 5)
    yield ("wait", 600)
    if signin.is_open():
        signin.rows[0][0].emit("clicked")
    yield ("wait", 400)
    yield ("until", ask(t, "return document.getElementById('u').value"), 5)
    check("the first step takes the name alone", got == ["me@bank.made.up"], str(got))

    # Where there is nothing to offer.
    t.load(at("bank", "signup.html"))
    yield ("until", loaded(t, "signup"), 15)
    t.view.grab_focus()
    yield ("wait", 300)
    yield ("until", ask(t, "document.getElementById('q').focus()"), 5)
    yield ("wait", 500)
    check("nothing hangs from a search box", not signin.is_open())

    # A new account: a password made here, kept as it goes out.
    yield ("until", ask(t, "document.getElementById('p').focus()"), 5)
    yield ("until", signin.is_open, 5)
    check("a new account is offered a password, and no old one", signin.is_open() and len(signin.rows) == 1
          and "Use a strong password" in texts(signin.pop), str(texts(signin.pop) if signin.pop else None))
    yield ("wait", 700)
    shot(signin.pop, "41b-strong")
    signin.rows[0][0].emit("clicked")
    yield ("wait", 500)
    yield ("until", ask(t, "return [...document.querySelectorAll('input[type=password]')].map(b => b.value)"), 5)
    made = got[0][0] if got and isinstance(got[0], list) else ""
    check("it goes in both boxes", len(made) == 20 and got == [[made, made]], str([len(x) for x in got[0]] if got else got))
    before = len(store.rows)
    yield ("until", ask(t, "document.getElementById('eye').click()"), 5)
    yield ("until", lambda: len(store.rows) == before + 1, 5)
    yield ("until", ask(t, typed("u", "new@made.up") + "document.getElementById('go').click()"), 5)
    yield ("until", lambda: any(r.user == "new@made.up" for r in store.rows), 5)
    yield ("until", lambda: len(store.rows) == before + 1, 5)
    new = [r for r in store.rows if r.user == "new@made.up"]
    check("kept as it goes out, once, under its name", len(new) == 1 and len(store.rows) == before + 1, str(store.rows))
    if new:
        got.clear()
        store.secret(new[0], got.append)
        yield ("until", lambda: got, 5)
        check("and it is the one the page has", got == [made])
        store.forget(new[0])
        yield ("until", lambda: len(store.rows) == before, 5)
    yield ("wait", 2200)
    signin.drop_offer()
    app.settings["suggest_passwords"] = False
    t.load(at("bank", "signup.html"))
    yield ("until", loaded(t, "signup"), 15)
    yield ("wait", 300)
    yield ("until", ask(t, "document.getElementById('p').focus()"), 5)
    yield ("wait", 500)
    check("and none when that is off", not signin.is_open())
    app.settings["suggest_passwords"] = True
    other = open_(at("elsewhere"))
    yield ("until", loaded(other, "elsewhere"), 15)
    other.view.grab_focus()
    yield ("until", ask(other, "document.getElementById('u').focus()"), 5)
    yield ("wait", 500)
    check("nor on another site", not signin.is_open())
    app.settings["passwords_never"] = []
    other.load(at("shop"))
    yield ("until", loaded(other, "shop"), 15)
    other.view.grab_focus()
    yield ("until", ask(other, "document.getElementById('p').focus()"), 5)
    yield ("until", signin.is_open, 5)
    key(w, Gdk.KEY_Escape)
    check("Escape puts the list away", not signin.is_open())
    yield ("until", ask(other, "document.getElementById('u').focus()"), 5)
    yield ("until", signin.is_open, 5)
    w.select(t)
    yield ("wait", 400)
    check("and so does another tab", not signin.is_open())

    # A private window fills, and keeps nothing.
    app.new_window(private=True)
    p = app.windows[-1]
    yield ("wait", 500)
    p.field.close()
    pt = p.open_tab(at("private"))
    yield ("until", loaded(pt, "private"), 15)
    yield ("until", ask(pt, typed("u", "x") + typed("p", "y") + "document.getElementById('go').click()"), 5)
    yield ("until", loaded(pt, "in.html"), 10)
    yield ("wait", 2200)
    check("a private window never offers", p.signin.card is None and w.signin.card is None, str(said()))
    p.close()
    yield ("wait", 500)

    # The page.
    w.present()
    w.open_page("passwords")
    page = w.active.native
    yield ("until", lambda: page.rows is not None, 5)
    yield ("wait", 300)
    rows = lambda: [x for x in walk(page) if hasattr(x, "kept")]  # noqa: E731
    seen = " ".join(texts(page))
    check("the page lists them, with no password", len(rows()) == 2 and "me@bank.made.up" in seen and "right" not in seen
          and "s3cret" not in seen, seen)
    shot(w, "42-passwords")
    bank = next(r for r in rows() if r.kept.host == "bank.localhost")
    bank.show_it.emit("clicked")
    yield ("until", lambda: bank.secret.get_label() == "right", 5)
    check("shown when asked", bank.secret.get_label() == "right", f"{bank.secret.get_label()} {bank in rows()}")
    bank.show_it.emit("clicked")
    check("and hidden", bank.secret.get_label() == "•" * 10)
    page._fill_add(page.adding)
    for e, text in zip(page.adding.fields, ("added.example/login", "me", " as typed ")):
        e.set_text(text)
    page.adding.save()
    yield ("until", lambda: len(rows()) == 3, 5)
    check("one added by hand", any(r.kept[:3] == ("added.example", "me", "https") for r in rows()), str([r.kept for r in rows()]))
    page.bring("url,username,password\nhttps://csv.example/,a,1\nhttps://added.example/,me, as typed \n")
    yield ("until", lambda: len(rows()) == 4, 5)
    check("a file from another manager", len(rows()) == 4 and "1 new password, 1 already here" in w.toast_label.get_label(),
          w.toast_label.get_label())
    page.find.set_text("csv")
    yield ("until", lambda: len(rows()) == 1, 5)
    check("found by a word", [r.kept.host for r in rows()] == ["csv.example"], str([r.kept for r in rows()]))
    store.forget(rows()[0].kept)
    yield ("until", lambda: not rows(), 5)
    check("deleted", not rows() and len(store.rows) == 3)

    # Brave's, from a made-up profile.
    import sqlite3
    from pathlib import Path
    from seek import importer
    from tests.unit.test_passwords import wrapped
    fake = Path(tempfile.mkdtemp())
    d = fake / ".config/BraveSoftware/Brave-Browser/Default"
    d.mkdir(parents=True)
    (d / "Bookmarks").write_text(json.dumps({"roots": {"bookmark_bar": {"children": []}}}))
    db = sqlite3.connect(d / "Login Data")
    db.execute("CREATE TABLE logins(origin_url, username_value, password_value, blacklisted_by_user, date_created)")
    db.executemany("INSERT INTO logins VALUES(?,?,?,0,0)", [("https://brave.example/", "b", wrapped("from Brave")),
                                                            ("https://bad.example/", "b", b"v10short")])
    db.commit()
    db.close()
    real, importer.profiles = importer.profiles, lambda: real(fake)
    w.open_page("import")
    panel = w.active.native.panel
    yield ("until", lambda: panel.found is not None, 10)
    yield ("wait", 300)
    check("the import counts them", "2 passwords" in texts(panel) and len(store.rows) == 3, str(texts(panel)))
    shot(w, "43-import-passwords")
    for expect in ("1 new password, 1 couldn't be read", "0 new passwords, 1 already here, 1 couldn't be read"):
        panel.bring()
        yield ("until", lambda: panel.said.get_label() == expect, 10)
        check("brought: " + expect, panel.said.get_label() == expect, panel.said.get_label())
    importer.profiles = real
    shutil.rmtree(fake)
    check("none of it in Seek's own files", not any(
        word in f.read_bytes() for f in Path(os.environ["SEEK_PROFILE"]).rglob("*") if f.is_file() and f.name != "test.keyring"
        for word in (b"s3cret", b"from Brave")))


# -- the finishing touches: a waking tab's picture, the link's address, clean links -------

def touches(app):
    from seek import covers
    w = app.windows[0]
    w.field.close()
    a = w.open_tab(f"{BASE}/article.html?cover")
    yield ("until", loaded(a), 15)
    b = w.open_tab(f"{BASE}/page2.html")
    yield ("until", loaded(b), 15)
    a.sleep()
    yield ("until", lambda: a.view is None, 5)
    yield ("until", lambda: covers.path_of(a).exists(), 5)
    check("a tab is pictured as it falls asleep", covers.path_of(a).exists())
    w.select(a)
    shown = w.cover.get_visible() and w.cover.get_paintable() is not None
    yield ("until", loaded(a, "cover"), 15)
    yield ("wait", 700)
    check("the picture covers it as it wakes, then goes", shown and not w.cover.get_visible()
          and not covers.path_of(a).exists())
    w.select(b)
    a.sleep()
    yield ("until", lambda: a.view is None, 5)
    w.select(a)
    w.select(b)
    check("it never covers another tab", not w.cover.get_visible())

    w.show_link("https://example.com/somewhere")
    yield ("wait", 100)
    at = bounds(w.link_label, w.card)
    w._mind_the_link(None, at[0] + 5, at[1] + 5)
    yield ("until", lambda: bounds(w.link_label, w.card)[0] > at[0], 3)
    moved = bounds(w.link_label, w.card)
    check("the link's address steps aside", moved[0] > at[0] + at[2], f"{at} {moved}")
    w.show_link(None)
    still = w.link_label.get_visible()
    yield ("wait", 250)
    check("and goes a moment after", still and not w.link_label.get_visible())
    w.show_link("https://example.com/somewhere")
    w.select(a)
    check("another tab in front takes it away at once", not w.link_label.get_visible())
    w.select(b)

    pressed = []
    w.toast("Downloaded film.webm", ("Open", lambda: pressed.append("open")), ("Show in Folder", lambda: pressed.append("folder")))
    b1 = w.toast_label.get_next_sibling()
    offered = w.toast_box.get_visible() and w.toast_box.get_can_target() and b1.get_label() == "Open"
    b1.emit("clicked")
    check("a notice can be acted on", offered and pressed == ["open"] and not w.toast_box.get_visible(), pressed)
    w.toast("Pinned")
    check("a plain one lets clicks through", w.toast_label.get_next_sibling() is None and not w.toast_box.get_can_target())

    other = app.new_window()
    check("a new window is as big as this one", other.get_default_size() == w.get_default_size(), str(other.get_default_size()))
    other.close()
    yield ("wait", 300)
    w.present()

    from seek import marks as cards
    kept = w.profile.bookmarks
    into = kept.add_folder("Undo", items=[(x, f"https://{x}.example/") for x in ("one", "two", "three")])
    cards.let_go(w, into["children"][1])
    gone = len(into["children"])
    w.toast_label.get_next_sibling().emit("clicked")
    check("a bookmark let go comes back where it was", gone == 2 and [n["title"] for n in into["children"]] == ["one", "two", "three"],
          str([n["title"] for n in into["children"]]))

    menus, popup = [], Gtk.PopoverMenu.popup
    Gtk.PopoverMenu.popup = lambda p: (menus.append(p), popup(p))
    w.column._popup_menu(w.column.menu_button, a, 4, 4)
    yield ("until", lambda: menus and menus[0].get_mapped(), 5)
    yield ("wait", 500)
    Gtk.PopoverMenu.popup = popup
    scroller = menus[0].get_first_child().get_first_child()
    adj = scroller.get_vadjustment()
    check("a tab's menu shows its last line", adj.get_upper() <= adj.get_page_size() + 1, f"{adj.get_upper()} in {adj.get_page_size()}")
    menus[0].popdown()
    menus.clear()

    app.ask_restart("The camera is switched on")
    yield ("wait", 300)
    d = w.get_visible_dialog()
    check("a switch that needs a new start offers it", d is not None and d.get_response_label("yes") == "Restart Now"
          and d.get_response_label("no") == "Later" and not app.again)
    d.force_close()

    w.copy_clean("https://example.com/a?id=3&utm_source=x&fbclid=y")
    got = []
    w.get_display().get_clipboard().read_text_async(None, lambda c, r: got.append(c.read_text_finish(r)))
    yield ("until", lambda: got, 5)
    check("a clean link is copied", got == ["https://example.com/a?id=3"], str(got))
    d = w.show_shortcuts()
    yield ("wait", 500)
    shot(w, "50-shortcuts")
    d.force_close()
    from seek import news
    d = news.show(w)
    yield ("until", lambda: len(texts(d)) > 6, 6)
    check("this version has its news", len(texts(d)) > 6, str(texts(d)[:3]))
    shot(w, "51-news")
    d.force_close()


DUSK_EYES = """
const find = (s) => { const [a, b] = s.split(" >>> "); const e = document.querySelector(a); return b ? e.shadowRoot.querySelector(b) : e; };
const pen = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
const lin = (c) => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
const lum = (s, p) => { pen.canvas.width = 1; pen.fillStyle = getComputedStyle(find(s))[p]; pen.fillRect(0, 0, 1, 1);
  const d = pen.getImageData(0, 0, 1, 1).data; return 0.2126 * lin(d[0]) + 0.7152 * lin(d[1]) + 0.0722 * lin(d[2]); };
const hue = (s, p) => +(/oklch\\(\\S+ \\S+ ([\\d.]+)/.exec(getComputedStyle(find(s))[p]) || [])[1];
"""
DUSK_LOOKS = {
    "the ground is dark": "lum('body','backgroundColor') < 0.05",
    "the writing is light": "lum('#p','color') > 0.4",
    "a link keeps its hue": "Math.abs(hue('#a','color') - 264) < 12",
    "a border from a variable shows": "lum('#card','borderTopColor') > lum('body','backgroundColor') && lum('#card','borderTopColor') < 0.12",
    "a dark bar stays dark": "lum('#bar','backgroundColor') < 0.02 && lum('#bar','color') > 0.6",
    "the cascade's layers hold": "Math.abs(hue('#l','backgroundColor') - 29) < 10",
    "an icon drawn by a mask is light": "lum('#i','backgroundColor') > 0.4",
    "a photo is left alone": "getComputedStyle(find('#photo')).filter === 'none'",
    "writing over a photo is left alone": "lum('#over','color') < 0.02",
    "a black logo is turned light": "getComputedStyle(find('#logo')).filter.includes('invert')",
    "colours in attributes": "lum('#t','backgroundColor') < 0.05",
    "colours in style": "lum('#s','backgroundColor') < 0.05 && lum('#s','color') > 0.4",
    "a sheet from another site": "lum('#far','backgroundColor') < 0.05 && lum('#far','color') > 0.4",
    "a gradient from another site": "getComputedStyle(find('#fade')).backgroundImage.includes('oklch(0.2')",
    "a shadow root": "lum('#root >>> .in','backgroundColor') < 0.05",
}


def dark_phase(app):
    w = app.windows[0]
    w.field.close()
    app.settings["theme"] = "dark"
    app.apply_theme()
    port = BASE.rsplit(":", 1)[1]
    at = lambda name: f"http://{name}.localhost:{port}/dusk/{name}.html"  # noqa: E731

    def asked(tab, what, out):
        out.clear()
        tab.run(f"(() => {{ {DUSK_EYES} return JSON.stringify({what}); }})()",
                lambda v: out.append(json.loads(v.to_string()) if v is not None else None))
        return lambda: out

    def open_(name):
        return w.open_tab(at(name))

    out = []
    light = open_("light")
    yield ("until", loaded(light, "light"), 15)
    yield ("wait", 500)
    yield ("until", asked(light, "typeof window.__seekDusk", out), 5)
    check("off, a page gets nothing", out == ["undefined"] and not light.darkened, str(out))
    app.settings["darken_pages"] = True
    app.dusk.refresh()
    yield ("until", lambda: light.darkened, 5)
    yield ("wait", 1500)
    looks = "{" + ",".join(f"{json.dumps(k)}: (() => {{ try {{ return {v}; }} catch (e) {{ return String(e); }} }})()"
                           for k, v in DUSK_LOOKS.items()) + "}"
    yield ("until", asked(light, looks, out), 5)
    for name in DUSK_LOOKS:
        check(f"darkened: {name}", out and out[0] and out[0][name] is True, str(out and out[0] and out[0][name]))
    yield ("until", asked(light, "window.__seekDusk.state()", out), 5)
    info(json.dumps(out[0]))
    shot(w, "60-dark-light-page")

    dark = open_("dark")
    yield ("until", lambda: dark.dark_itself is not None, 10)
    check("a dark page is left alone", dark.dark_itself and not dark.darkened)
    answers = open_("answers")
    yield ("until", lambda: answers.dark_itself is not None, 10)
    check("so is one that goes dark when asked", answers.dark_itself and not answers.darkened)
    claims = open_("claims")
    yield ("until", lambda: claims.darkened, 10)
    check("one that only says it does is darkened", claims.darkened)
    huge = open_("huge")
    yield ("until", lambda: huge.darkened, 10)
    yield ("wait", 1500)
    yield ("until", asked(huge, "[window.__seekDusk.state().mode, getComputedStyle(document.documentElement).filter]", out), 5)
    check("too many styles: the filter does it", out[0][0] == "filter" and "invert" in out[0][1], str(out))

    w.select(light)
    w.toggle_dusk()
    yield ("until", lambda: not light.darkened, 5)
    yield ("until", asked(light, "lum('body','backgroundColor')", out), 5)
    check("a site switched off is as it was made", out[0] > 0.9 and not light.darkened and app.settings["darken_sites"] == {"light.localhost": False}, str(out))
    light.view.reload()
    yield ("wait", 300)
    yield ("until", loaded(light), 10)
    yield ("wait", 300)
    check("and stays so", not light.darkened)
    w.open_site_card()
    yield ("wait", 400)
    card = w._site_card
    check("the site card has the switch", "dusk" in card.sections and not card.dusk.get_active())
    card.dusk.set_active(True)
    yield ("until", lambda: light.darkened, 5)
    check("switched back, nothing is kept", light.darkened and app.settings["darken_sites"] == {})
    shot(w, "61-dark-site-card")
    card.close()
    check("what a site measured isn't written down", "claims.localhost" in app.dusk.seen and "claims" not in json.dumps(
        {k: v for k, v in app.settings.values.items()}))

    p = app.new_window(private=True) or app.windows[-1]
    p.field.close()
    t = p.open_tab(at("light").replace("light.localhost", "shy.localhost"))
    yield ("until", lambda: t.darkened, 10)
    p.toggle_dusk(t)
    yield ("until", lambda: not t.darkened, 5)
    check("a private window keeps nothing", not t.darkened and "shy.localhost" not in app.dusk.seen
          and app.settings["darken_sites"] == {})
    p.close()

    article = w.open_tab(f"{BASE}/article.html")
    yield ("until", lambda: article.darkened, 10)
    w.toggle_reader(article)
    yield ("until", lambda: article.reading, 5)
    yield ("wait", 500)
    yield ("until", asked(article, "[lum('body','backgroundColor'), getComputedStyle(document.documentElement).filter]", out), 5)
    check("reading mode keeps its own dark look", out[0][0] < 0.05 and out[0][1] == "none", str(out))
    app.settings["theme"] = "light"
    app.apply_theme()
    yield ("until", lambda: not claims.darkened, 5)
    yield ("until", asked(claims, "lum('body','backgroundColor')", out), 5)
    check("Seek turned light: so are the pages", out[0] > 0.9 and not claims.darkened, str(out))


class Test(A.SeekApp):
    code = 1

    def do_activate(self):
        A.SeekApp.do_activate(self)
        if not getattr(self, "_driving", False):
            self._driving = True
            Runner(self, {"first": first, "restore": restore, "gtk3": gtk3, "frames": frames, "lifecycle": lifecycle,
                          "sitecard": sitecard_phase, "memory": memory_phase, "pages": pages_phase, "field": field_phase, "tabs": tabs_phase, "touches": touches, "dark": dark_phase, "passwords": passwords_phase, "sync": sync_phase, "spaces": spaces_phase, "groups": groups_phase, "reader": reader_phase, "guard": guard_phase, "asleep": asleep_phase, "signins": signins_phase, "signins2": signins2_phase, "layout": layout_phase, "strip": strip_phase, "marks": marks_phase, "models": models_phase, "boards": boards_phase, "glass": glass_phase, "weigh": weigh_phase, "scripts": scripts_phase, "folders": folders_phase}[PHASE](self))


app = Test()
app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)  # beside a Seek that is open
app.run([sys.argv[0]])
if os.environ.get("SEEK_TEST_ABORT") == PHASE:
    os.abort()  # test-only: proves tests/run.sh fails a phase that crashes after its summary
sys.exit(app.code)
