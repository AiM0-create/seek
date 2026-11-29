"""Drives a real Seek window through its features and checks each one.

usage: drive.py PHASE PORT   (PHASE: first | restore)
Needs SEEK_PROFILE set to a throwaway folder.
"""
import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from seek import app as A  # noqa: E402
from gi.repository import Gdk, GLib  # noqa: E402

PHASE, PORT = sys.argv[1], sys.argv[2]
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = os.path.join(os.path.dirname(__file__), "shots")
os.makedirs(SHOTS, exist_ok=True)
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def shot(w, name):
    gw = w.get_window()
    os.system(f"import -window {gw.get_xid()} {SHOTS}/{name}.png 2>/dev/null")


def key(w, keyval, mods=0):
    ev = Gdk.Event.new(Gdk.EventType.KEY_PRESS)
    ev.keyval = keyval
    ev.state = mods
    ev.window = w.get_window()
    return w._on_key(w, ev)


C, S = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK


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

            def poll():
                try:
                    ok = pred()
                except Exception:
                    ok = False
                if ok or time.time() - start > timeout:
                    self.step(ok)
                    return False
                return True

            GLib.timeout_add(150, poll)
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
        bad = [r for r in results if not r[1]]
        print(f"\n{len(results) - len(bad)}/{len(results)} passed", flush=True)
        self.app._quitting = True
        self.app.save_session()
        self.app.quit()


def loaded(tab, url_part=None):
    return lambda: tab.view and not tab.view.is_loading() and (url_part is None or url_part in (tab.url or ""))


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
    yield ("until", loaded(tab), 10)
    yield ("wait", 600)
    ad = yield ("js", tab, "String(window.adLoaded)")
    check("turning blocking off for the site lets the ad load", ad == '"true"', ad)
    w.set_blocking("127.0.0.1", True)
    yield ("until", loaded(tab), 10)
    yield ("wait", 600)
    ad = yield ("js", tab, "String(window.adLoaded)")
    check("turning it back on blocks it again", ad == '"undefined"', ad)

    # Hide an element with the picker, the way a click would.
    key(w, Gdk.KEY_h, C | S)
    yield ("wait", 300)
    yield ("js", tab, """
      const el = document.getElementById('cookie-banner'); const r = el.getBoundingClientRect();
      const x = r.left + 30, y = r.top + 10;
      dispatchEvent(new MouseEvent('mousemove', {clientX:x, clientY:y, bubbles:true}));
      el.dispatchEvent(new MouseEvent('click', {clientX:x, clientY:y, bubbles:true, cancelable:true}));
      dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true})); 1""", A.WORLD)
    yield ("wait", 500)
    sels = app.hidden.get("127.0.0.1", [])
    check("picked element remembered for the site", bool(sels), str(sels))
    tab.view.reload()
    yield ("until", loaded(tab), 10)
    yield ("wait", 400)
    d = yield ("js", tab, "getComputedStyle(document.getElementById('cookie-banner')).display")
    check("hidden element stays hidden after reload", d == '"none"', d)

    # Reading mode.
    key(w, Gdk.KEY_r, C | S)
    yield ("wait", 700)
    r = yield ("js", tab, "JSON.stringify([!!document.querySelector('main h1'), document.querySelectorAll('nav,aside,#cookie-banner').length, (document.querySelector('main')||{}).innerText?.length||0])")
    check("reading mode shows just the article", tab.reading and r.startswith('"[true,0,'), r)
    shot(w, "03-reader")
    key(w, Gdk.KEY_r, C | S)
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
    rows = [(r.kind, str(r.target)[:60]) for r in w.field.list.get_children()]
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
    key(w, Gdk.KEY_Tab, C)
    check("Ctrl+Tab cycles", w.active is tab)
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
        os.system(f"import -window {app.float_window.get_window().get_xid()} {SHOTS}/05-float.png 2>/dev/null")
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
    w.find_entry.set_text("again")
    yield ("wait", 600)
    check("find on page counts matches", "1 match" in w.find_count.get_label(), w.find_count.get_label())
    w.close_find()

    # Private window keeps nothing.
    pw = app.new_window(private=True)
    check("private window uses an ephemeral store", pw.profile.context.get_website_data_manager().is_ephemeral())
    pw.field.entry.set_text(f"{BASE}/page2.html?private")
    pw.field.entry.emit("activate")
    yield ("until", loaded(pw.active), 10)
    shot(pw, "07-private")
    pw.close()
    yield ("wait", 300)
    w.select(w.tabs[1])
    shot(w, "08-final")
    app.save_session()
    sess = json.load(open(A.storage.SESSION_FILE))
    urls = [t["url"] for t in sess["windows"][0]["tabs"]]
    check("session saved without the private window", len(sess["windows"]) == 1 and not any("private" in u for u in urls), str(urls))


def restore(app):
    w = app.windows[0]
    check("session restored", len(w.tabs) == 3, str([t.url for t in w.tabs]))
    check("pin restored as a pin", w.tabs[0].pinned)
    awake = [t for t in w.tabs if t.view is not None]
    check("only the front tab loads at launch", len(awake) == 1 and awake[0] is w.active, str(len(awake)))
    yield ("until", loaded(w.active), 10)
    check("front tab shows its page", w.active.title != "", w.active.title)
    w.select(w.tabs[0])
    yield ("until", loaded(w.tabs[0]), 10)
    check("restored tab keeps its history", w.tabs[0].view.can_go_forward() or w.tabs[0].view.can_go_back())
    shot(w, "09-restored")


class Test(A.SeekApp):
    def do_activate(self):
        A.SeekApp.do_activate(self)
        Runner(self, (first if PHASE == "first" else restore)(self))


sys.exit(Test().run([sys.argv[0]]))
