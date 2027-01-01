"""The phases of rust_drive.py."""
import json
import os
import sqlite3
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import contextlib
import shutil
import ssl
import struct
import subprocess
import sys

from rust_drive import A, BASE, Bag, C, PORT, S, check, phase  # noqa: F401


@phase()
def models(s):
    """Connecting a model, and the panel that asks it about the page. The service is the test's own."""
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
            try:
                for word in ("**The point:** ", "quiet is `useful`.\n", "- one\n- two <b>\n"):
                    self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": word}}]}).encode() + b"\n\n")
                    self.wfile.flush()
                    if asked.endswith("wait"):
                        held.wait(8)
                self.wfile.write(b"data: [DONE]\n\n")
            except OSError:
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Pretend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/v1"
    s.key("Escape")
    t = s.open(f"{BASE}/article.html?secret=1")
    s.until(lambda: s.tab(t).title)
    s.key("a", C | S)
    time.sleep(0.5)

    def panel():
        return s.one(css="aside")

    s.until(lambda: panel().box[3] > 100, 3)
    check("Ctrl+Shift+A opens the panel beside the page", panel().box[2] >= 340, panel().box)
    check("with no model, it says how to get one", s.says("Connect a model", panel()) and not s.find(css="aside-foot"))
    s.snap("90-ask-empty")
    s.press("Open Models")
    s.until(lambda: s.tab().native)
    time.sleep(0.4)
    rows = s.find(css="plate-line")
    other = next(r for r in rows if s.says("OpenAI's language", r))
    s.press(s.one("Connect", type="GtkButton", of=other))
    s.until(lambda: s.find(type="GtkPasswordEntry"))
    s.text(s.one(type="GtkEntry", of=s.find(css="plate-card")[0]), base)
    s.text(s.one(type="GtkPasswordEntry"), "wrong")
    s.press(s.one("Connect", css="main") if s.find("Connect", css="main") else s.find("Connect", type="GtkButton")[0])
    ok = s.until(lambda: s.says("didn't accept"), 5)
    check("a key that doesn't work isn't kept", ok and not s.state().settings.models and s.one(type="GtkPasswordEntry").text == "wrong",
          (s.state().settings.models, s.texts()))
    s.text(s.one(type="GtkPasswordEntry"), "made-up")
    s.press(s.find("Connect", type="GtkButton")[0])
    ok = s.until(lambda: (s.one(type="GtkDropDown").options or {}).get("all") == ["Choose a model", "big", "small"], 6)
    s.snap("91-models")
    settings = Path(s.config, "settings.json").read_text()
    check("a good one is, in the keyring only", ok and s.state().settings.models["use"] == "other" and "made-up" not in settings, settings[:300])
    s.ask("pick", id=s.one(type="GtkDropDown").id, value=1)
    time.sleep(0.4)
    check("its model is chosen on the page", s.state().settings.models["services"]["other"]["model"] == "big")
    s.ask("select", tab=t)
    time.sleep(0.4)
    check("nothing was sent yet", not seen)
    s.press("Summarise")
    s.until(lambda: any("two <b>" in x for x in s.texts(panel())), 8)
    sent = seen[-1]["messages"][-1]["content"]
    check("the page's text goes with the question", "The Quiet Article" in sent and sent.endswith("short points.") and "secret" not in sent, sent[:120])
    check("the answer is shown, its marks as looks", "The point: quiet is useful.\n• one\n• two <b>" in s.texts(panel()), s.texts(panel()))
    s.snap("92-ask")

    def say(text):
        s.text(s.one(type="GtkTextView", of=panel()), text)
        s.press(s.one(css="aside-send"))

    say("And then?")
    s.until(lambda: len(seen) == 2, 8)
    time.sleep(0.4)
    check("the page goes once, what was said goes along", len(seen[-1]["messages"]) == 4 and seen[-1]["messages"][-1]["content"] == "And then?")
    say("Please fail")
    ok = s.until(lambda: s.says("Out of order", panel()), 8)
    check("an error is said, and the question stays", ok and s.one(type="GtkTextView", of=panel()).text == "Please fail", s.texts(panel()))
    say("Now wait")
    s.until(lambda: s.says("The point:", panel()) and s.texts(panel()).count("The point:"), 8)
    check("the button stops it", s.one(css="aside-send").tip == "Stop", s.one(css="aside-send"))
    s.press(s.one(css="aside-send"))
    held.set()
    time.sleep(0.4)
    check("and keeps what came", "Stopped" in s.texts(panel()) and "The point:" in s.texts(panel()), s.texts(panel())[-4:])
    s.press(s.one(css="aside-chip"))
    s.press("Start again")
    n = len(seen)
    say("Hello")
    s.until(lambda: len(seen) > n, 8)
    check("without the page, only the question goes", [m["content"] for m in seen[-1]["messages"][1:]] == ["Hello"], seen[-1])
    time.sleep(0.4)
    s.ask("page", name="models")
    time.sleep(0.6)
    s.press("Disconnect, and forget the key")
    time.sleep(0.6)
    kept = Path(s.profile, "test.keyring")
    check("disconnecting forgets it", s.state().settings.models["services"] == {} and s.find("Open", type="GtkButton"), s.state().settings.models)
    del kept
    server.shutdown()


def marks_of(s):
    return s.file("data/bookmarks.json") or []


def names(tree):
    return [n["title"] for n in tree]


def count(history):
    with sqlite3.connect(history) as db:
        return db.execute("SELECT count(*) FROM visits").fetchone()[0]


def visits(s):
    with sqlite3.connect(f"file:{s.data}/history.sqlite?mode=ro", uri=True) as db:
        return {url: (title, count) for url, title, count in db.execute("SELECT url, title, count FROM visits")}


@phase(files=lambda: {"data/bookmarks.json": [{"id": "1" * 32, "title": "Mine", "url": "https://mine.example/"}],
                      "config/settings.json": {"save_passwords": True}})
def sync(s):
    """Between this Seek and a pretended second computer in the same folder, which is Python's."""
    os.environ["SEEK_PROFILE"] = tempfile.mkdtemp()  # Python's half keeps its own things there
    sys.path.insert(0, os.environ.get("SEEK_PYTHON", str(Path(__file__).resolve().parents[2] / "linux-python")))
    from seek import sync as Y
    s.key("Escape")
    s.open(f"{BASE}/article.html")
    seen_here = f"{BASE}/article.html"
    s.until(lambda: seen_here in visits(s), 5)
    shared = Path(tempfile.mkdtemp())
    s.page("sync")
    s.snap("50-sync-off")
    s.ask("sync", path=str(shared))
    ok = s.until(lambda: s.says("Up to date"), 15)
    phrase = s.ask("phrase")
    folder = shared / "Seek Sync"
    check("started, with a phrase to write down", ok and phrase and s.says(phrase), s.texts())
    s.snap("51-sync-on")
    kept, base = Path(s.data, "sync.json"), Path(s.data, "sync.base")
    check("the phrase is in the keyring alone", phrase not in kept.read_text() and phrase.encode() not in base.read_bytes()
          and not any(b"mine.example" in f.read_bytes() for f in [*folder.iterdir(), base]))
    device = json.loads(kept.read_text())["device"]

    _f, _p, key = Y.set_up(shared, phrase)
    other, state = "0" * 16, {}
    now = s.state().settings
    settings = {f"set:{k}": now[k] for k in Y.SHARED if k in now}

    def there(tree, seen=None, passwords=None, **more):
        current = {"settings": {**settings, **more}}
        if passwords is not None:
            current["passwords"] = passwords
        state.update(Y.exchange(folder, key, other, {"name": "Laptop", "tree": tree, "current": current, "history": seen or {}},
                                dict(state), time.time(), True))
        return Y.syncing.grown(Y.syncing.live(state["items"], "bookmarks"))

    def idle():
        return s.until(lambda: not s.ask("syncing").busy, 8)

    tree = there([])
    check("it gets what is here", names(tree) == ["Mine"] and seen_here in state["visits"], tree)
    tree.append({"id": "9" * 32, "title": "Theirs", "url": "https://theirs.example/"})
    account = 'pw:["bank.example", "me"]'
    had = now["group_links"]
    there(tree, {"https://read.there/": ["Read there", 2, time.time()]}, {account: ["https", "made-up 1"]}, **{"set:group_links": not had})
    s.until(lambda: names(marks_of(s)) == ["Mine", "Theirs"], 15)
    idle()
    check("what it adds comes here by itself", names(marks_of(s)) == ["Mine", "Theirs"] and "https://read.there/" in visits(s)
          and s.state().settings["group_links"] is (not had), (marks_of(s), list(visits(s))))
    accounts = lambda: s.ask("accounts")  # noqa: E731
    check("but no password, until that is switched on", accounts() == [])
    row = next(r for r in s.find(css="plate-line") if s.says("Passwords", r))
    s.press(s.one(type="GtkSwitch", of=row))
    s.until(lambda: accounts(), 15)
    idle()
    check("then it does", accounts() == [["bank.example", "me", "made-up 1"]], accounts())

    s.ask("unmark", url="https://mine.example/")
    s.ask("keep", host="bank.example", user="me", password="made-up 2")
    s.ask("forget", url="https://read.there/")

    def gone():
        value = Y.unseal(key, Y.read(folder / f"{device}.seek"), f"{device}.seek") or {}
        return value.get("items", {}).get(account, [None])[0] == ["https", "made-up 2"]

    s.until(gone, 20)
    idle()
    tree = there(tree, {"https://read.there/": ["Read there", 2, time.time() - 60]}, {account: ["https", "made-up 1"]},
                 **{"set:group_links": not had})
    check("what changes here goes there", names(tree) == ["Theirs"] and state["items"][account][0] == ["https", "made-up 2"]
          and state["drop"] == ["https://read.there/"], (names(tree), state["drop"], state["items"].get(account)))

    s.quit()
    s.start()
    s.until(lambda: s.ask("syncing").last, 20)
    idle()
    said = s.ask("syncing")
    check("it goes on after a restart", said.last and s.ask("phrase") == phrase and names(marks_of(s)) == ["Theirs"]
          and accounts() == [["bank.example", "me", "made-up 2"]], (said, accounts()))

    away = shared / "away"
    folder.rename(away)
    s.ask("syncnow")
    s.until(lambda: s.ask("syncing").status, 10)
    said = s.ask("syncing").status
    check("a folder that's gone is said, and nothing is lost", "isn't there" in said and len(marks_of(s)) == 1 and not folder.exists(), said)
    away.rename(folder)
    s.ask("syncnow")
    s.until(lambda: not s.ask("syncing").status, 10)
    check("and it goes on when it's back", not s.ask("syncing").status and len(marks_of(s)) == 1, s.ask("syncing"))
    idle()
    s.page("sync")
    s.press("Stop on This Computer…")
    s.until(lambda: s.win().dialog, 3)
    s.press("Stop")
    s.until(lambda: not list(folder.glob(f"{device}*")), 10)
    check("stopping leaves everything where it is", len(marks_of(s)) == 1 and accounts() and not kept.exists() and not base.exists()
          and (folder / f"{other}.seek").exists() and not list(folder.glob(f"{device}*")),
          (marks_of(s), accounts(), kept.exists(), base.exists()))
    s.quit()
    s.start()
    check("and forgets the phrase", s.ask("phrase") is None and not s.ask("syncing").status, s.ask("syncing"))
    s.page("sync")
    s.ask("sync", path=str(shared))
    entry = s.until(lambda: s.one(type="GtkEntry", of=s.one(css="plate-column")), 5)
    s.snap("52-sync-join")
    s.text(entry, "wrong " + phrase)
    s.press("Join")
    ok = s.until(lambda: s.says("isn't this folder's"), 10)
    check("a wrong phrase is turned away", ok and not s.ask("syncing").on, s.texts())
    s.text(s.one(type="GtkEntry", of=s.one(css="plate-column")), phrase.replace("-", " ").upper())
    s.press("Join")
    s.until(lambda: s.ask("syncing").last, 15)
    idle()
    check("the right one joins, and doubles nothing", s.ask("syncing").on and names(marks_of(s)) == ["Theirs"], (s.ask("syncing"), marks_of(s)))


# -- what several phases use ------------------------------------------------------------

def field(s, win=0):
    return s.one(css="field-entry", win=win)


def go(s, text, win=0):
    """Typed in the field, and Return."""
    s.text(field(s, win), text)
    time.sleep(0.25)
    s.ask("enter", id=s.one(type="GtkText", of=field(s, win), win=win).id)


def rows(s, win=0):
    return [(s.texts(r, win) or [""])[0] for r in s.find(css="field-row", win=win)]


def showing(s, tab, code):
    return s.js(tab, code)


def titles(s, n=0):
    return [t.title for t in s.tabs(n)]


def settle(s):
    time.sleep(0.6)


@phase(lists=True)
def first(s):
    check("fresh start opens the field", s.win().field)
    s.snap("01-field")
    go(s, f"127.0.0.1:{PORT}/article.html")
    ok = s.until(lambda: "article" in s.tab().url and not s.tab().loading and s.tab().title, 15)
    t = s.tab().id
    check("typed address loads the page", ok and s.tab().url.startswith("http://127.0.0.1"), s.tab().url)
    check("tab title from page", s.tab().title == "The Quiet Article", s.tab().title)
    ok = s.until(lambda: s.state().shield.startswith("On"), 240)
    check("Brave filter lists are at work", ok, s.state().shield)

    def ad():
        time.sleep(0.4)
        s.loaded(t)
        time.sleep(0.6)
        return s.js(t, "[String(window.adLoaded), getComputedStyle(document.querySelector('.adsbygoogle-box')).display, "
                       "getComputedStyle(document.querySelector('.cc-window')).display]")

    s.ask("reload", tab=t)
    got = ad()
    check("ad script blocked by network rule", got[0] == "undefined", got)
    check("the lists' word that nothing is hidden on 127.0.0.1 counts", got[1] == "block", got)
    check("for the cookie list too", got[2] == "block", got)
    other = s.open(f"{BASE.replace('127.0.0.1', 'news.localhost')}/article.html")
    s.loaded(other)
    hidden = lambda: s.js(other, "getComputedStyle(document.querySelector('.cc-window')).display")  # noqa: E731
    check("cookie notice hidden by cookie list", s.until(lambda: hidden() == "none", 4), hidden())
    s.ask("close", tab=other)
    s.ask("select", tab=t)
    s.snap("02-article-blocked")
    s.ask("blocking", host="127.0.0.1", on=False)
    got = ad()
    check("turning blocking off for the site lets the ad load", got[0] == "true", got)
    s.ask("blocking", host="127.0.0.1", on=True)
    got = ad()
    check("turning it back on blocks it again", got[0] == "undefined", got)

    s.key("h", C | S)
    time.sleep(0.4)
    s.js(t, """(() => { const r = document.querySelector('aside').getBoundingClientRect(), x = r.left + 30, y = r.top + 10;
      const target = document.elementFromPoint(x, y); window.__seekPicked = target;
      dispatchEvent(new MouseEvent('mousemove', {clientX: x, clientY: y, bubbles: true}));
      target.dispatchEvent(new MouseEvent('click', {clientX: x, clientY: y, bubbles: true, cancelable: true}));
      dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); })()""", world="seek")
    s.until(lambda: s.file("data/hidden.json"), 4)
    added = (s.file("data/hidden.json") or {}).get("127.0.0.1", [""])
    same = s.js(t, f"document.querySelector({json.dumps(added[0])}) === window.__seekPicked", world="seek")
    check("picked element remembered for the site", added[0] and same, added)
    s.ask("reload", tab=t)
    ad()
    said = s.js(t, f"getComputedStyle(document.querySelector({json.dumps(added[0])})).display")
    check("hidden element stays hidden after reload", said == "none", said)

    s.key("r", C | S)
    s.until(lambda: s.tab(t).reading, 4)
    time.sleep(0.4)
    said = s.js(t, "[!!document.querySelector('main h1'), document.querySelectorAll('nav,aside,#cookie-banner').length]")
    check("reading mode shows just the article", s.tab(t).reading and said == [True, 0], said)
    s.snap("03-reader")
    s.key("r", C | S)
    s.until(lambda: not s.tab(t).reading, 4)
    s.loaded(t)
    check("reading mode toggles off", not s.tab(t).reading)

    t2 = s.open(f"{BASE}/page2.html", select=False)
    s.until(lambda: s.tab(t2).title, 5)
    check("background tab opened, current kept", len(s.tabs()) == 2 and s.win().active == t and s.tab(t2).title == "Second Page", s.tab(t2))
    s.key("t", C)
    s.text(field(s), "127.0.0.1")
    time.sleep(0.4)
    got = rows(s)
    check("field suggests open tabs and history", any("Second Page" in r for r in got) and len(got) > 1, got)
    s.snap("04-suggestions")
    s.key("Escape")
    s.until(lambda: not s.win().field, 2)
    s.key("k", C)
    time.sleep(0.3)
    s.text(field(s), "second")
    time.sleep(0.3)
    got = rows(s)
    s.ask("enter", id=s.one(type="GtkText", of=field(s)).id)
    s.until(lambda: s.win().active == t2, 3)
    check("Ctrl+K finds the tab by name, and goes there", got and "Second Page" in got[0] and s.win().active == t2, got)

    s.key("Page_Down", C)
    check("Ctrl+PageDown cycles", s.win().active == t)
    s.key("w", C)
    check("Ctrl+W closes", len(s.tabs()) == 1 and s.win().active == t2)
    s.key("T", C | S)
    check("Ctrl+Shift+T reopens", len(s.tabs()) == 2 and "article" in s.tab().url, s.tab().url)
    t = s.tab().id
    s.loaded(t)

    s.ask("load", tab=t, url=f"{BASE}/page2.html")
    s.loaded(t, "page2")
    s.key("Left", A)
    s.loaded(t, "article")
    time.sleep(0.3)
    s.js(t, "scrollTo(0, 900)")
    time.sleep(0.6)
    s.ask("select", tab=t2)
    s.ask("sleep", tab=t)
    check("background tab sleeps", s.tab(t).asleep)
    s.ask("select", tab=t)
    s.loaded(t)
    s.until(lambda: s.js(t, "scrollY") == 900, 4)
    y = s.js(t, "scrollY")
    check("woken tab comes back at its scroll position", y == 900, y)
    check("woken tab keeps its back/forward history", s.tab(t).forward)
    s.key("d", C)
    check("Ctrl+D pins", s.tab(t).pinned and s.tabs()[0].id == t)

    vt = s.open(f"{BASE}/video.html")
    time.sleep(1.5)
    n = s.state().floats
    s.key("p", C | S)
    s.until(lambda: s.tab(vt).floating, 4)
    playing = s.js(vt, "!document.getElementById('v').paused")
    check("video floats into its own window, playing", s.tab(vt).floating and s.state().floats == n + 1 and playing, (s.tab(vt), playing))
    s.snap("06-floating-placeholder")
    board = s.ask("tree", floating=True)
    sound = next((x for x in board if (x.tip or "").startswith("Mute")), None)
    if sound:
        s.press(sound)
    check("the floating window's own button mutes it, and its tab says so", sound and s.until(lambda: s.find(tip="Unmute"), 3))
    back = next((x for x in board if (x.tip or "").startswith("Unmute")), sound)
    if back:
        s.press(back)
    s.key("p", C | S)
    s.until(lambda: not s.tab(vt).floating, 4)
    time.sleep(0.5)
    check("video returns to its tab", not s.tab(vt).floating and s.state().floats == n)
    s.key("equal", C)
    check("Ctrl+= zooms", abs(s.tab(vt).zoom - 1.1) < 0.01, s.tab(vt).zoom)
    s.key("0", C)
    check("Ctrl+0 is the size it was", s.tab(vt).zoom == 1.0)
    s.ask("select", tab=t2)
    s.key("f", C)
    entry = s.until(lambda: next(x for x in s.find(type="GtkText") if x.focus), 3)
    s.text(entry, "again")
    ok = s.until(lambda: s.says("1 match"), 5)
    check("find on page counts matches", ok, s.texts())
    s.press("Close (Esc)") if s.find(tip="Close (Esc)") else s.pointer.key("Escape")

    s.ask("window", private=True)
    s.until(lambda: len(s.state().windows) == 2, 4)
    time.sleep(0.5)
    p = s.open(f"{BASE}/page2.html?private", win=1)
    s.snap("07-private", win=1)
    check("a private window opens", s.win(1).private and s.tab(p).title == "Second Page")
    s.ask("shut", win=1)
    s.until(lambda: len(s.state().windows) == 1, 5)
    check("and nothing of it is remembered", not any("private" in u for u in visits(s)))
    s.ask("select", tab=t2)
    s.key("s", C)
    s.until(lambda: s.win().folded, 3)
    s.snap("08-final")
    before = [t.url for t in s.tabs()]
    s.quit()
    said = s.file("data/session.json")
    urls = [x["url"] for x in said["windows"][0]["tabs"]]
    check("session saved without the private window", len(said["windows"]) == 1 and not any("private" in u for u in urls), urls)
    s.start()
    s.loaded(s.win().active)
    now = s.win()
    check("started again, the tabs are there", [t.url for t in now.tabs] == before, [t.url for t in now.tabs])
    check("the same one in front, still folded", s.tab().url.endswith("page2.html") and now.folded and not now.field, s.tab().url)
    check("the pin stayed", now.tabs[0].pinned and "article" in now.tabs[0].url)
    check("only the one in front is loaded", all(t.asleep for t in now.tabs if t.id != now.active), [(t.url, t.asleep) for t in now.tabs])
    s.ask("select", tab=now.tabs[0].id)
    s.loaded(now.tabs[0].id)
    got = s.tab(now.tabs[0].id)
    check("a tab from last time wakes with its history", got.forward or got.back, got)


@phase()
def layout(s):
    """Sizes, the highlight, folding, the field, Peek, the load queue and many tabs."""
    s.ask("scheme", value="light")
    s.key("Escape")
    a = s.open(f"{BASE}/article.html")
    b = s.open(f"{BASE}/page2.html", select=False)
    pin = s.open(f"{BASE}/page2.html?pin", select=False)
    s.ask("act", tab=pin, name="pin")
    settle(s)

    def column():
        return s.one(type="SeekColumn") if s.find(type="SeekColumn") else s.one(css="column")

    def slot(t):
        x = s.tab(t).row
        return s.ask("tree", id=x)[0]

    def highlight():
        return s.one(css="highlight")

    def on(t):
        h, r = highlight().box, slot(t).box
        return abs(h[1] - r[1]) <= 1.5 and abs(h[0] - r[0]) <= 1.5, (h, r)

    check("no header bar", not s.find(type="GtkHeaderBar") and not s.find(type="AdwHeaderBar"))
    card, col = s.one(css="card").box, column().box
    W, H = s.win().size
    root = s.one(css="column").box if s.find(css="column") else col
    gaps = [round(card[0] - (root[0] + root[2])), round(card[1]), round(W - card[0] - card[2]), round(H - card[1] - card[3])]
    check("the page is a card, 8 from each edge", all(g == 8 for g in gaps), (gaps, card, col, (W, H)))
    check("the column is 232 wide, a row 28 high, a pin 30", col[2] == 232 and slot(b).box[3] == 28 and s.one(css="pin").box[3] == 30,
          (col, slot(b).box, s.one(css="pin").box))
    s.snap("10-light")
    s.ask("scheme", value="dark")
    time.sleep(0.6)
    s.snap("11-dark")
    s.ask("scheme", value="light")

    grip = s.one(css="grip")
    x, y = s.centre(grip)
    got = []
    for to in (100, 600):
        s.drag(s.one(css="grip"), (to, y))
        time.sleep(0.3)
        got.append(column().box[2])
        now = s.centre(s.one(css="grip"))
        s.drag(s.one(css="grip"), (now[0] + 232 - column().box[2], y))
        time.sleep(0.3)
    check("the column can be dragged from 176 to 440", got == [176, 440], got)
    check("and back", abs(column().box[2] - 232) <= 2, column().box)

    more = [s.open(f"{BASE}/page2.html?row{i}", select=False, wait=False) for i in range(10)]
    s.ask("select", tab=b)
    settle(s)
    s.ask("select", tab=more[-1])
    start = highlight().box[1]
    settle(s)
    ok, said = on(more[-1])
    check("the highlight glides to the tab", start != highlight().box[1] and ok, (start, said))
    s.click(slot(b))
    settle(s)
    check("a click on a row goes there", s.win().active == b)
    s.ask("select", tab=a)
    settle(s)

    s.set("fold_to_icons", False)
    s.key("s", C)
    time.sleep(1.2)
    s.snap("12-folded")
    s.move(1, 300)
    time.sleep(0.6)
    out = column().box
    s.snap("13-folded-out")
    s.move(700, 300)
    time.sleep(1.2)
    back = [x.box for x in s.find(css="highlight", shown=False)]
    check("folded, the edge brings the tabs out, and they go back", s.win().folded and out[0] == 0 and (not back or back[0][0] < 0), (out, back))
    s.ask("full", on=True)
    time.sleep(1.0)
    s.move(1, 300)
    time.sleep(0.6)
    here = s.find(css="highlight", shown=False) if s.win().full else None  # this screen has no full screen
    check("in full screen the edge does nothing", not here or here[0].box[0] < 0, here and here[0].box)
    s.ask("full", on=False)
    time.sleep(0.8)
    s.move(700, 300)
    s.key("s", C)
    settle(s)
    check("Ctrl+S brings them back for good", not s.win().folded and column().box[0] == 0)

    s.key("t", C)
    settle(s)
    s.snap("14-field")
    check("the field settles in", s.win().field and s.one(css="field").box[2] > 200, s.one(css="field"))
    s.pointer.key("Escape")
    s.until(lambda: not s.win().field, 3)
    check("Escape puts it away", not s.win().field)

    s.ask("peek", tab=a, url=f"{BASE}/page2.html")
    ok = s.until(lambda: s.win().peek and s.win().peek.title, 10)
    time.sleep(0.5)
    p, card = s.one(css="peek").box, s.one(css="card").box
    over = p[0] > card[0] and p[1] > card[1] and p[0] + p[2] < card[0] + card[2] and p[1] + p[3] < card[1] + card[3]
    check("a Peek opens over the page", ok and over and s.win().active == a, (p, card))
    s.snap("15-peek")
    n = len(s.tabs())
    s.key("Escape")
    s.until(lambda: not s.win().peek, 2)
    check("Escape closes it", not s.win().peek and len(s.tabs()) == n)
    s.ask("peek", tab=a, url=f"{BASE}/page2.html?kept")
    s.until(lambda: s.win().peek and s.win().peek.title, 10)
    kept = s.win().peek.id
    s.js(kept, "window.__kept = 42")
    s.press(s.one(css="peek-keep"))
    time.sleep(0.5)
    ids = [t.id for t in s.tabs()]
    check("kept, it is a tab after its page, not loaded again", s.win().active == kept and ids.index(kept) == ids.index(a) + 1
          and s.js(kept, "window.__kept") == 42 and not s.win().peek, ids)
    s.ask("select", tab=a)
    s.ask("peek", tab=a, url=f"{BASE}/popup.html")
    s.until(lambda: s.win().peek and not s.win().peek.loading and "popup" in s.win().peek.url, 10)
    time.sleep(0.3)
    before = {t.id for t in s.tabs()}
    s.js(s.win().peek.id, "document.getElementById('pop').click()")
    s.until(lambda: [t for t in s.tabs() if t.id not in before and t.title and "page2" in t.url], 10)
    new = [t for t in s.tabs() if t.id not in before]
    check("a pop-up from a Peek is a tab in front", len(new) == 1 and "page2" in new[0].url and s.win().active == new[0].id and not s.win().peek,
          (new, s.win().peek))

    was = s.state().settings["pages_recent_mb"]
    s.set("pages_recent_mb", 0)
    bg = [s.open(f"{BASE}/article.html?bg{i}", select=False, wait=False) for i in range(12)]
    most, end = 0, time.monotonic() + 40
    while time.monotonic() < end:
        all_ = {t.id: t for t in s.tabs()}
        most = max(most, sum(bool(all_[t].loading) for t in bg))
        if all(all_[t].title and not all_[t].loading and not all_[t].asleep for t in bg):
            break
        time.sleep(0.03)
    check("twelve tabs at once load a few at a time", time.monotonic() < end and 1 <= most <= 6, most)
    s.set("pages_recent_mb", was)

    s.set("less_motion", True)
    s.ask("select", tab=b)
    time.sleep(0.4)
    s.ask("select", tab=more[-1])
    time.sleep(0.12)
    check("with less motion the highlight is there at once", on(more[-1])[0], on(more[-1])[1])
    s.set("less_motion", False)
    for i in range(60):
        s.open(f"{BASE}/page2.html?many{i}", select=False, wait=False)
    last = s.tabs()[-1].id
    s.ask("select", tab=last)
    time.sleep(1.2)
    ok, said = on(last)
    check("with eighty tabs it follows a row scrolled into view", ok and 0 < said[1][1] < H, said)


@phase()
def lifecycle(s):
    """Pages, tabs and windows really go when closed; Peek, floating videos and dialogs go with their tabs."""
    s.key("Escape")
    a = s.open(f"{BASE}/tick.html?listen")
    t1 = s.open(f"{BASE}/page2.html?free1")
    s.ask("watch", tab=t1)
    s.key("w", C)
    t2 = s.open(f"{BASE}/page2.html?free2", select=False)
    s.ask("load", tab=t2, url=f"{BASE}/page2.html?free2b")
    s.loaded(t2, "free2b")
    s.ask("watch", tab=t2)
    s.ask("sleep", tab=t2)
    s.ask("peek", tab=a, url=f"{BASE}/page2.html?free3")
    s.until(lambda: s.win().peek and s.win().peek.title, 10)
    s.ask("watch", tab=s.win().peek.id)
    s.key("Escape")
    gone = lambda *left: s.until(lambda: set(s.ask("watched")) <= set(left), 5)  # noqa: E731
    ok = gone(f"tab {BASE}/page2.html?free2b", f"tab {BASE}/page2.html?free1")  # a closed one may be kept to be reopened
    check("a closed page, a slept one and a Peek are freed", ok, s.ask("watched"))
    s.ask("select", tab=t2)
    s.loaded(t2, "free2b")
    check("the slept one wakes with its history", s.tab(t2).back, s.tab(t2))

    def ticks():
        return s.js(a, "window.__ticks")

    t3 = s.open(f"{BASE}/tick.html")
    s.until(lambda: s.tab(t3).title.startswith("tick "), 10)
    s.until(lambda: (ticks() or 0) > 3, 5)
    heard = ticks()
    s.ask("close", tab=t3)
    time.sleep(0.4)
    start = ticks()
    time.sleep(1.5)
    check("a closed page stops", heard and heard > 3 and ticks() == start, (heard, start, ticks(), s.tab(a), s.js(a, "[location.href, document.readyState, document.title]")))

    def pair(to, tag):
        op = s.open(f"{BASE}/opener.html?to={to}&{tag}")
        before = {t.id for t in s.tabs()}
        s.js(op, "document.getElementById('link').click()")
        new = s.until(lambda: [t for t in s.tabs() if t.id not in before and t.title and not t.loading], 10)
        return op, new and new[0].id

    op, pp = pair("tick.html", "ticks")
    check("a pop-up shares its opener's process", pp and s.tab(op).shared and s.tab(pp).shared, (s.tab(op), pp and s.tab(pp)))
    s.ask("close", tab=pp)
    time.sleep(0.5)
    start = ticks()
    time.sleep(1.5)
    check("and stops when it is closed, its opener staying", ticks() == start and s.tab(op) and not s.tab(op).shared, (start, ticks()))

    s.ask("select", tab=a)
    s.ask("peek", tab=a, url=f"{BASE}/page2.html?stack")
    s.until(lambda: s.win().peek and s.win().peek.title, 10)
    s.key("t", C)
    time.sleep(0.5)
    both = s.win().field and bool(s.win().peek)
    s.key("Escape")
    kept = bool(s.win().peek)
    check("which goes", not s.win().field)
    s.key("t", C)
    n = len(s.tabs())
    go(s, f"{BASE}/page2.html?fromfield")
    s.until(lambda: "fromfield" in s.tab().url and not s.tab().loading, 10)
    check("the field is over a Peek, Escape is the field's first", both and kept and "fromfield" in s.tab().url and len(s.tabs()) == n + 1
          and not s.win().peek, (both, kept, s.tab().url))
    s.ask("select", tab=a)
    s.ask("peek", tab=a, url=f"{BASE}/page2.html?find")
    s.until(lambda: s.win().peek and s.win().peek.title, 10)
    s.key("f", C)
    entry = s.until(lambda: next(x for x in s.find(type="GtkText") if x.focus), 3)
    s.text(entry, "again")
    check("finding looks in the Peek", s.until(lambda: s.says("1 match"), 5), (entry, s.texts()[-6:], s.win()))
    s.pointer.key("Escape")
    time.sleep(0.3)
    n = len(s.tabs())
    s.key("w", C)
    s.until(lambda: not s.win().peek, 2)
    check("Ctrl+W closes the Peek, not the tab", not s.win().peek and len(s.tabs()) == n and s.win().active == a)

    pinned = s.open(f"{BASE}/video.html?pin")
    s.ask("act", tab=pinned, name="pin")
    time.sleep(1.5)
    s.ask("float", tab=pinned)
    s.until(lambda: s.tab(pinned).floating, 4)
    was = s.tab(pinned).floating
    s.key("w", C)
    time.sleep(0.6)
    t = s.tab(pinned)
    check("Ctrl+W on a floating pin puts it down", was and t and t.pinned and t.asleep and not t.floating, (was, t))
    vt = s.open(f"{BASE}/video.html?block")
    time.sleep(1.5)
    s.ask("float", tab=vt)
    s.until(lambda: s.tab(vt).floating, 4)
    was = s.tab(vt).floating
    s.ask("blocking", host="127.0.0.1", on=False)
    time.sleep(0.5)
    s.loaded(vt)
    check("a floating video comes home when blocking changes", was and not s.tab(vt).floating and not s.tab(vt).asleep, (was, s.tab(vt)))
    s.ask("blocking", host="127.0.0.1", on=True)
    s.loaded(vt)

    gt = s.open(f"{BASE}/page2.html?geo")
    s.js(gt, "window.said = ''; navigator.geolocation.getCurrentPosition(() => said = 'yes', () => said = 'no')")
    asked = s.until(lambda: s.win().dialog, 5)
    s.snap("18-asks")
    s.key("w", C)
    waited = bool(s.tab(gt)) and s.win().dialog
    s.ask("close", tab=gt)
    gone_ = s.until(lambda: not s.win().dialog, 4)
    check("a question goes with its tab, and keys wait for it", asked and waited and gone_, (asked, waited, gone_))

    s.ask("select", tab=a)
    s.ask("peek", tab=a, url=f"{BASE}/page2.html?pk1")
    s.until(lambda: s.win().peek and s.win().peek.title, 10)
    k = s.win().peek.id
    s.js(k, f"location.href = '{BASE}/article.html?pk2'")
    s.loaded(k, "pk2")
    s.key("equal", C)
    zoomed = s.tab(k).zoom, s.tab(a).zoom
    s.key("0", C)
    s.key("bracketleft", C)
    s.loaded(k, "pk1")
    back = s.tab(k).url
    s.key("Right", A)
    s.loaded(k, "pk2")
    fwd = s.tab(k).url
    s.js(k, "window.mark = 1")
    s.key("F5")
    time.sleep(0.5)
    s.loaded(k)
    fresh = s.js(k, "String(window.mark)")
    s.key("c", C | S)
    time.sleep(0.3)
    copied = s.ask("clip").text
    check("the keys act on the Peek, not the tab under it", zoomed == (1.1, 1.0) and "pk1" in back and "pk2" in fwd and fresh == "undefined"
          and copied == s.tab(k).url and "listen" in s.tab(a).url, (zoomed, back, fwd, fresh, copied))
    s.key("Escape")

    for how in ("sleep", "close"):
        base = web_pids(s)
        t = s.open(f"{BASE}/heavy.html?{how}", select=False)
        s.until(lambda: s.tab(t).title == "Heavy 1", 10)
        time.sleep(0.5)
        heavy = {p for p in web_pids(s) - base if rss(p) >= 150}
        s.ask(how, tab=t)
        ok = s.until(lambda: not (web_pids(s) & heavy), 3)
        check(f"{how}: its web process ends at once", len(heavy) == 1 and ok, heavy)

    op, pp = pair("page2.html?popup1", "sleep")
    s.ask("select", tab=a)
    for t in (op, pp):
        s.ask("sleep", tab=t)
    check("tabs that share a process sleep too, neither closed", s.tab(op) and s.tab(pp) and s.tab(op).asleep and s.tab(pp).asleep, (s.tab(op), s.tab(pp)))
    s.ask("select", tab=pp)
    s.loaded(pp)
    check("and wake", s.tab(pp).title == "Second Page")
    op, pp = pair("page2.html?popup2", "pin")
    s.ask("act", tab=op, name="pin")
    s.ask("select", tab=op)
    s.key("w", C)
    time.sleep(0.6)
    check("a pin that shares one is put down, not closed", s.tab(op) and s.tab(op).pinned and s.tab(op).asleep and s.tab(pp), s.tab(op))

    s.ask("window")
    s.until(lambda: len(s.state().windows) == 2, 4)
    t = s.open(f"{BASE}/page2.html?freew", win=1)
    s.ask("peek", tab=t, url=f"{BASE}/page2.html?freewp")
    s.until(lambda: s.win(1).peek and s.win(1).peek.title, 10)
    s.ask("page", name="settings", win=1)
    time.sleep(0.5)
    s.ask("page", name="boards", win=1)
    s.ask("watch", win=1)
    s.ask("watch", tab=t)
    s.key("a", C | S, win=1)
    s.key("b", C | S, win=1)
    time.sleep(0.4)
    s.ask("shut", win=1)
    s.until(lambda: len(s.state().windows) == 1, 5)
    old = {f"tab {BASE}/page2.html?free1", f"tab {BASE}/page2.html?free2b"}
    gone(*old)
    left = set(s.ask("watched")) - old
    check("a closed window is freed, with all in it", not left, left)


def web_pids(s):
    """The web processes of this Seek."""
    parent, pids = {}, set()
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            stat = Path(f"/proc/{p}/stat").read_text()
            argv0 = Path(f"/proc/{p}/cmdline").read_bytes().split(b"\0")[0]
        except OSError:
            continue
        parent[int(p)] = int(stat.rsplit(")", 1)[1].split()[1])
        if argv0.endswith(b"WebKitWebProcess"):
            pids.add(int(p))

    def mine(pid):
        while pid > 1:
            if pid == s.app.pid:
                return True
            pid = parent.get(pid, 0)
        return False

    return {p for p in pids if mine(p)}


def rss(pid):
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return 0


# -- the site card ------------------------------------------------------------------------

HIDDEN = ["nav", "h1", "aside"]


@phase(files=lambda: {"data/hidden.json": {"localhost": HIDDEN}}, lists=True)
def sitecard(s):
    s.key("Escape")
    s.ask("scheme", value="light")
    s.key("question", C | S)
    sheet = s.until(lambda: s.win().dialog, 3)
    if sheet:
        s.snap("18-shortcuts")
        s.ask("undialog")
        s.until(lambda: not s.win().dialog, 3)
    a = s.open(f"{BASE}/article.html?card")
    b = s.open(f"{BASE}/page2.html?card", select=False)
    s.until(lambda: s.tab(a).title and s.tab(b).title)

    def card():
        return s.one(css="site-card")

    def open_():
        s.key("i", C)
        s.until(lambda: s.win().card and s.texts(card()), 3)

    def shut():
        s.key("Escape")
        s.until(lambda: not s.win().card, 3)

    def part(css):
        return s.one(css=css, of=card())

    # The ways it opens and goes.
    s.ask("press", id=s.tab(a).row)
    check("a click on the tab you're on opens the card", s.until(lambda: s.win().card, 3) and s.win().active == a)
    shut()
    check("Escape puts it away", not s.win().card)
    open_()
    check("Ctrl+I opens it", s.win().card and "The Quiet Article" in s.texts(card()), s.texts(card()))
    s.click([600, 500, 20, 20])
    check("a click on the page puts it away", s.until(lambda: not s.win().card, 3))
    open_()
    s.key("i", C)
    check("Ctrl+I again too", s.until(lambda: not s.win().card, 3))
    s.ask("act", tab=b, name="site-info")
    check("the tab menu's Site Information… goes to that tab", s.until(lambda: s.win().card, 3) and s.win().active == b)
    shut()
    s.ask("select", tab=a)
    open_()
    s.press("Find")
    check("an action runs, and the card goes first", s.until(lambda: s.win().find, 3) and not s.win().card)
    s.key("Escape")
    s.until(lambda: not s.win().find, 3)
    s.key("t", C)
    open_()
    focus = [x for x in s.tree() if x.focus]
    up = s.win()
    shut()
    check("the field keeps its caret under the card, and Escape is the card's first",
          up.card and up.field and focus and focus[0].type == "GtkText" and s.win().field, (up.card, up.field, focus[:1]))
    s.key("Escape")

    # Zoom, kept for the site.
    open_()
    s.press(s.one(tip="Zoom In", of=card()))
    said = s.one(tip="Actual Size", of=card())
    said = s.texts(said)
    kept = s.until(lambda: s.file("data/zoom.json"), 3)
    shut()
    s.ask("reload", tab=a)
    s.loaded(a)
    c = s.open(f"{BASE}/page2.html?zoom2")
    d = s.open(f"http://localhost:{PORT}/page2.html?zoom3")
    zooms = [round(s.tab(t).zoom, 2) for t in (a, c, d)]
    s.ask("select", tab=a)
    open_()
    s.press(s.one(tip="Actual Size", of=card()))
    back = round(s.tab(a).zoom, 2)
    gone = s.until(lambda: "127.0.0.1" not in (s.file("data/zoom.json") or {}), 3)
    shut()
    s.ask("close", tab=c)
    s.ask("close", tab=d)
    check("zoom is the site's: kept, and in its other tabs", said == ["110%"] and kept == {"127.0.0.1": 1.1} and zooms == [1.1, 1.1, 1.0]
          and back == 1.0 and gone, (said, kept, zooms, back, gone))

    # Blocking, for the site.
    s.until(lambda: s.js(a, "String(window.adLoaded)") == "undefined", 20)
    open_()
    line = part("card-blocking")
    rules, was = s.texts(line), s.one(type="GtkSwitch", of=line)
    s.press(was)
    off = s.until(lambda: s.js(a, "String(window.adLoaded)") == "true", 8)
    stays = s.win().card
    s.press(s.one(type="GtkSwitch", of=part("card-blocking")))
    on = s.until(lambda: not s.tab(a).loading and s.js(a, "String(window.adLoaded)") == "undefined", 8)
    shut()
    open_()
    check("blocking is switched for the site", was.on and off and stays and on and s.one(type="GtkSwitch", of=part("card-blocking")).on
          and any(t.endswith(" rules") for t in rules), (was.on, off, stays, on, rules))
    check("and says plainly that http can be seen", s.says("Not secure: anyone on the network can see what you send", card())
          and "unsafe" in part("lock").css, s.texts(card()))
    shut()
    f = s.open(Path(__file__).with_name("site").joinpath("page2.html").as_uri())
    open_()
    check("a file of yours is said to be one", s.says("Your own file", card()) and not s.find(css="card-blocking", of=card()), s.texts(card()))
    shut()
    s.ask("close", tab=f)

    # What a site was let do. Nothing is switched on: notifications, and the place refused.
    q = s.open(f"http://localhost:{PORT}/article.html?perm")
    open_()
    none = not s.find(css="card-permissions", of=card())
    shut()

    def asks(code, answer):
        s.js(q, code + "; 1")
        there = s.until(lambda: s.win().dialog, 4)
        said = there and s.until(lambda: [t for t in s.texts() if "wants to" in t], 2)
        if there and answer:
            s.ask("answer", value=answer)
            s.until(lambda: not s.win().dialog, 4)
        return there and said

    place = "navigator.geolocation.getCurrentPosition(() => window.cam = 'yes', () => window.cam = 'no')"
    bell = "Notification.requestPermission().then(a => window.bell = a)"
    one = asks(bell, "yes")
    let = s.until(lambda: s.js(q, "window.bell"), 4)
    s.js(q, "window.bell = 0; " + bell + "; 1")
    time.sleep(0.6)
    twice = s.win().dialog
    two = asks(place, "no")
    no = s.until(lambda: s.js(q, "window.cam"), 4)
    open_()
    lines = s.texts(part("card-permissions"))
    check("a site asks once, and the card says what it was told", none and one and let == "granted" and not twice and two and no == "no"
          and lines == ["Permissions", "Location", "Refused", "Forget", "Notifications", "Allowed", "Forget"], (none, one, let, twice, two, no, lines))
    s.press(s.one(tip="Ask again next time localhost wants your location", of=card()))
    time.sleep(0.4)
    check("Forget takes one away", s.texts(part("card-permissions")) == ["Permissions", "Notifications", "Allowed", "Forget"], s.texts(part("card-permissions")))
    shut()
    s.ask("reload", tab=q)  # WebKit itself remembers a no for as long as the page is there
    s.loaded(q)
    again = asks(place, "dismiss")
    s.ask("reload", tab=q)
    s.loaded(q)
    check("and it is asked again; put away is a no that isn't kept", again and asks(place, "dismiss"), again)

    # What was hidden on it, one brought back.
    shows = "[" + ",".join(f"getComputedStyle(document.querySelector({json.dumps(x)})).display" for x in HIDDEN) + "].join(' ')"
    before = s.js(q, shows)
    open_()
    count = s.says("3 things hidden on this site", card())
    s.press(part("card-disclosure"))
    time.sleep(0.4)
    lines = s.find(css="card-hidden-row", of=card())
    names_ = [s.texts(x)[0] for x in lines]
    s.ask("over", id=lines[0].id, on=True)
    outline = "getComputedStyle(document.querySelector('nav')).display + ' ' + (document.querySelector('[data-seek-outline]') || {children: []}).children.length"
    over = s.until(lambda: s.js(q, outline) == "block 1", 3)
    s.ask("over", id=lines[0].id, on=False)
    left = s.until(lambda: s.js(q, outline) == "none 0", 3)
    s.snap("site-card-light")
    s.ask("scheme", value="dark")
    time.sleep(0.4)
    s.snap("site-card-dark")
    s.press(s.one(type="GtkButton", of=lines[1]))
    after = s.until(lambda: s.js(q, shows) == "none block none", 3)
    kept = s.until(lambda: (s.file("data/hidden.json") or {}).get("localhost") == ["nav", "aside"], 3)
    check("what's hidden is listed, shown as the pointer is on it, and brought back", before == "none none none" and count
          and names_ == ["Navigation", "Heading", "Side panel"] and over and left and after and kept,
          (before, count, names_, over, left, s.js(q, shows), kept))
    s.press("Bring back all")
    time.sleep(0.4)
    check("or all of it", s.js(q, shows) == "block block block" and not s.find(css="card-hidden", of=card())
          and "localhost" not in (s.file("data/hidden.json") or {}), s.js(q, shows))
    s.ask("scheme", value="")


# -- Seek's own pages --------------------------------------------------------------------------

@phase(files=lambda: {"config/settings.json": {"seen_version": "0.4.0", "downloads_folder": tempfile.mkdtemp(prefix="seek-down-")}})
def pages(s):
    s.key("Escape")
    one = s.open(f"{BASE}/article.html")
    s.until(lambda: s.tab(one).title)
    s.open(f"{BASE}/page2.html")
    n = len(s.tabs())

    def body():
        return s.one(css="plate")

    def look(text):
        s.text(s.one(type="GtkSearchEntry", of=body()), text)
        time.sleep(0.5)

    s.key("h", C)
    time.sleep(0.6)
    h = s.tab()
    check("Ctrl+H opens the history page", h.url == "seek://history" and h.native and not h.asleep and len(s.tabs()) == n + 1, h)
    check("the visits are there, under Today", s.says("Today", body()) and s.says("The Quiet Article", body()), s.texts(body())[:9])
    s.snap("20-history")
    look("quiet")
    check("history: finds by a word", s.says("The Quiet Article", body()) and not s.says("page2", body()), s.texts(body())[:9])
    s.ask("select", tab=one)
    s.key("h", C)
    check("Ctrl+H again goes to the same tab", s.tab().id == h.id and len(s.tabs()) == n + 1)
    s.press(s.one(tip="Forget", of=body()))
    time.sleep(0.4)
    check("history: a page is forgotten", s.says("Nothing matches", body()) and not any("article" in v for v in visits(s)), (s.texts(body()), visits(s)))
    s.key("l", C)
    go(s, f"{BASE}/page2.html?from-history")
    s.loaded(h.id, "from-history")
    check("a website opens in the page's place", not s.tab(h.id).native and "from-history" in s.tab(h.id).url, s.tab(h.id))
    s.js(h.id, "location.href = 'seek://settings'; 1")
    time.sleep(0.6)
    check("a website can't open Seek's pages", not s.tab(h.id).native and s.tab(h.id).url.startswith("http"), s.tab(h.id).url)

    # Settings.
    s.key("comma", C)
    time.sleep(0.6)
    st = s.tab().id
    check("Ctrl+, opens Settings", s.tab().url == "seek://settings" and s.says("General", body()))
    sections = [(s.texts(b)[0], b) for b in s.find(css="section", of=body())]
    for i, (name, b) in enumerate(sections):
        s.press(b)
        time.sleep(0.6)
        said = s.texts(body())
        check(f"settings: {name}", said.count(name) == 2, said[:20])
        s.snap(f"21-settings-{name.lower().replace(' ', '-')}")

    def section(name):
        s.press(next(b for n, b in [(s.texts(b)[0], b) for b in s.find(css="section", of=body())] if n == name))
        time.sleep(0.4)

    section("Privacy")
    n = len(s.tabs())
    s.ask("load", tab=st, url="seek://passwords")
    time.sleep(0.5)
    back, forward = s.one(tip="Back"), s.one(tip="Forward")
    check("a page opened from Settings takes its tab, with the way back", s.tab().id == st and len(s.tabs()) == n and s.tab().url == "seek://passwords"
          and back.live and not forward.live and s.find(css="plate-way"), (s.tab().url, back.live, forward.live))
    s.key("h", C)
    time.sleep(0.4)
    check("the next one too", s.tab().id == st and len(s.tabs()) == n and s.tab().url == "seek://history", s.tab().url)
    s.press(s.one(tip="Back"))
    time.sleep(0.4)
    check("Back goes to the one before", s.tab().url == "seek://passwords" and s.one(tip="Forward").live, s.tab().url)
    s.press(s.one(css="plate-way"))
    time.sleep(0.4)
    check("the way to Settings goes to the section it was in", s.tab().url == "seek://settings/privacy" and s.texts(body()).count("Privacy") == 2,
          (s.tab().url, s.texts(body())[:14]))
    s.key("Right", A)
    time.sleep(0.4)
    check("Forward goes on again", s.tab().url == "seek://passwords", s.tab().url)
    s.ask("load", tab=st, url=f"{BASE}/page2.html?from-settings")
    s.loaded(st, "from-settings")
    check("a website after it has the way back", s.one(tip="Back").live and not s.tab().native)
    s.press(s.one(tip="Back"))
    time.sleep(0.5)
    check("from a website back to Seek's page", s.tab().url == "seek://passwords" and s.tab().native, s.tab().url)
    s.ask("load", tab=st, url="seek://settings")
    time.sleep(0.4)
    section("Tabs")
    lists = max(s.find(type="GtkScrolledWindow", of=body()), key=lambda x: x.box[2])
    s.ask("scroll", id=lists.id, to=120)
    time.sleep(0.2)
    s.ask("load", tab=st, url="seek://memory")
    time.sleep(0.5)
    s.ask("step", tab=st, back=True)
    check("Back returns to where it was scrolled", s.until(lambda: s.tab().depth == 120, 3) and s.tab().url == "seek://settings/tabs", (s.tab().depth, s.tab().url))
    look("cookies")
    check("settings: finds by a word", s.says("Block third-party cookies", body()) and not s.says("Theme", body()), s.texts(body()))
    s.snap("22-settings-search")
    look("update filter")
    before = s.texts(body())
    s.set("block_ads", False)
    look("update filte")
    check("settings: a row that depends on another says why it's off", s.texts(body()) != before and s.says("Only while ads are blocked", body()), s.texts(body()))
    s.set("block_ads", True)
    look("")
    section("Appearance")
    s.press("Dark")
    check("settings: dark theme", s.until(lambda: s.state().settings.theme == "dark" and "dark" in s.tree()[0].css, 3), s.state().settings.theme)
    s.snap("23-settings-dark")
    s.press("Light")

    # Downloads, into a throwaway folder.
    folder = Path(s.state().settings.downloads_folder)
    s.js(one, f"window.open('{BASE}/files.zip'); 1")
    ok = s.until(lambda: (folder / "files.zip").exists(), 10)
    s.key("j", C)
    time.sleep(0.6)
    check("a download is listed, in the chosen folder", ok and s.says("files.zip", body()) and s.says("Completed", body()), s.texts(body()))
    check("and the tab that only downloaded goes", not any("zip" in t.url for t in s.tabs()), s.tabs())
    s.snap("24-downloads")
    (folder / "files.zip").unlink()
    s.key("h", C)
    s.key("j", C)
    time.sleep(0.5)
    s.press("Retry" if s.says("Retry", body()) or s.find(tip="Retry", of=body()) else "Download Again")
    check("a file that went is downloaded again, once in the list", s.until(lambda: (folder / "files.zip").exists(), 10)
          and s.until(lambda: s.texts(body()).count("files.zip") == 1, 3), s.texts(body()))

    # Closed and back, and remembered.
    t = s.tab()
    s.ask("close", tab=t.id)
    time.sleep(0.4)
    s.key("t", C | S)
    time.sleep(0.5)
    check("Ctrl+Shift+T brings a page back", s.tab().native and s.tab().url == t.url, s.tab())
    # The mouse's own buttons: once, and last, as this screen's pointer stays stuck after one (Python's Seek too).
    s.ask("load", tab=s.tab().id, url="seek://memory")
    time.sleep(0.5)
    s.click(body(), 8)
    check("the mouse's own button goes back", s.until(lambda: s.tab().url == t.url, 3), s.tab().url)
    s.set("seen_version", "0.1")
    time.sleep(0.5)
    code = s.quit()
    urls = [x.get("url") for w in s.file("data/session.json").get("windows", [s.file("data/session.json")]) for x in w.get("tabs", [])]
    check("the session remembers it by its address", code == 0 and t.url in urls, (code, urls))
    s.start()
    check("what's new, after an update", s.until(lambda: s.says("What's new in Seek"), 6), s.texts())
    s.snap("25-news")
    s.press("Continue")
    s.until(lambda: not s.win().dialog, 3)
    s.quit()
    s.start()
    time.sleep(1.5)
    check("and only once", not s.win().dialog and not s.says("What's new in Seek"))


# -- the address field, the bar, bookmarks, bringing things over, the welcome -------------------------

def fake_brave():
    home = Path(tempfile.mkdtemp(prefix="seek-home-"))
    p = home / ".config/BraveSoftware/Brave-Browser/Default"
    p.mkdir(parents=True)
    (p / "Bookmarks").write_text(json.dumps({"roots": {"bookmark_bar": {"children": [
        {"type": "url", "name": "Brought", "url": "https://brought.example/"}]}}}))
    db = sqlite3.connect(p / "History")
    db.execute("CREATE TABLE urls(url, title, visit_count, last_visit_time, hidden)")
    db.execute("INSERT INTO urls VALUES('https://visited.example/','Visited',3,?,0)", (int((time.time() - 60 + 11644473600) * 1e6),))
    db.commit()
    db.close()
    return {"HOME": str(home)}


def near(a, b, by=3):
    return all(abs(p - q) <= by for p, q in zip(a, b))


@phase(env=fake_brave)
def field_bar(s):
    s.key("Escape")
    for url, title, n in (("https://github.com/WebKit/WebKit", "WebKit", 9), ("https://news.example.com/", "Example News", 5),
                          ("https://www.youtube.com/results?search_query=lofi", "lofi - YouTube", 1)):
        s.ask("visit", url=url, title=title, n=n)
    t = s.open(f"{BASE}/article.html")
    s.until(lambda: s.tab(t).title)

    def entry():
        return s.one(css="field-entry").text

    def typed(text):
        s.text(field(s), "")
        time.sleep(0.1)
        s.pointer.enter()
        s.type(text)
        time.sleep(0.35)

    def notes():
        return [" ".join(s.texts(r)) for r in s.find(css="field-row")]

    s.key("t", C)
    time.sleep(0.4)
    typed("g")
    check("one letter is finished to a site's front door", entry() == "github.com" and "github.com" in notes()[0], (entry(), notes()))
    s.pointer.key("BackSpace")
    time.sleep(0.3)
    check("Backspace isn't undone by the ending", entry() == "g", entry())
    typed("gihtub")
    check("a slip of the finger is forgiven", any("github" in n.lower() for n in notes()), notes())
    typed("set")
    check("Seek's own pages are offered, at the end", "Settings" in rows(s) and rows(s)[0] != "Settings", rows(s))
    typed("settings")
    check("a command named in full comes first", rows(s)[0] == "Settings", rows(s))
    typed("yt cats")
    check("yt cats searches YouTube", "YouTube" in notes()[0] and "cats" in notes()[0], notes())
    typed("youtu")
    hint = s.texts(s.one(css="field-hint"))
    s.pointer.key("Tab")
    time.sleep(0.4)
    check("Tab searches a site, with past searches", hint == ["Tab to search YouTube"] and s.one(css="field-chip").shown and "lofi" in rows(s), (hint, notes()))
    s.snap("30-field-site")
    s.text(field(s), "")
    s.pointer.key("BackSpace")
    time.sleep(0.3)
    check("Backspace takes the chip away", not s.one(css="field-chip", shown=False).shown)
    s.key("Escape")
    s.until(lambda: not s.win().field, 3)

    u = s.open(f"{BASE}/page2.html?k1")
    v = s.open(f"{BASE}/page2.html?k2")
    s.ask("select", tab=t)
    s.ask("select", tab=u)
    s.key("k", C)
    time.sleep(0.4)
    order = notes()
    check("Ctrl+K lists the last used first", "Quiet" in order[0] and "Second" in order[1], order)
    s.key("k", C)
    time.sleep(0.2)
    lines = s.find(type="GtkListBoxRow", of=s.one(css="field"))
    check("Ctrl+K again goes one down", [x.chosen for x in lines[:2]] == [False, True], lines[:2])
    s.pointer.key("Return")
    check("and Enter takes it", s.until(lambda: s.win().active == v, 3), s.win().active)

    # Bookmarks.
    s.ask("select", tab=t)
    s.key("d", C | S)
    s.key("d", C | S)
    time.sleep(0.4)
    check("Ctrl+Shift+D keeps the page, once", s.until(lambda: names(marks_of(s)) == ["The Quiet Article"], 3), marks_of(s))
    s.ask("folder", name="Home", items=[[n, f"https://{n.split()[0].lower()}.example/"] for n in ("Wikipedia", "GitHub", "BBC News", "Weather", "Maps")])
    s.key("o", C | S)
    time.sleep(0.6)
    seen = s.texts(s.one(css="plate"))
    check("the bookmarks page lists them", all(x in seen for x in ("Not in a folder", "The Quiet Article", "Home", "Weather")), seen)
    s.snap("31-bookmarks")
    order = s.tree()
    at = next(i for i, x in enumerate(order) if x.text == "Weather" and x.shown)
    edit = next(x for x in order[at:] if x.tip == "Edit" and x.type == "GtkMenuButton")
    s.press(edit)
    time.sleep(0.6)
    pop = [x for x in s.find(type="GtkPopover") if s.find(type="GtkEntry", of=x)][-1]
    boxes = s.find(type="GtkEntry", of=pop)
    s.text(boxes[0], "Forecast")
    s.text(boxes[1], "not an address")
    s.ask("enter", id=s.one(type="GtkText", of=boxes[0]).id)
    time.sleep(0.3)
    refused = "error" in s.find(type="GtkEntry", of=pop)[1].css and "Forecast" not in json.dumps(marks_of(s))
    s.text(boxes[1], "https://forecast.example/")
    s.ask("pick", id=s.one(type="GtkDropDown", of=pop).id, value=0)
    s.ask("enter", id=s.one(type="GtkText", of=boxes[0]).id)
    top = s.until(lambda: "Forecast" in [m["title"] for m in marks_of(s)], 3)
    check("a bookmark is edited and moved", refused and top and "Weather" not in json.dumps(marks_of(s)), (refused, marks_of(s)))
    s.key("t", C)
    time.sleep(0.5)
    tiles = s.find(css="home-tile")
    check("Home fills the new tab's grid", len(tiles) == 4, len(tiles))
    s.snap("32-home")
    typed("quiet")
    check("bookmarks are found in the field", "The Quiet Article" in rows(s) and not s.find(css="home-tile"), rows(s))
    s.pointer.key("Escape")
    s.until(lambda: not s.win().field, 3)

    # The bar above the page.
    s.ask("select", tab=t)
    address = s.one(css="address")
    check("the bar shows the address", any("127.0.0.1" in x for x in s.texts(address)) and not s.one(tip="Back").live and s.one(tip="Reload").live, s.texts(address))
    s.ask("load", tab=t, url=f"{BASE}/page2.html?bar")
    s.loaded(t, "?bar")
    check("back wakes up with somewhere to go", s.until(lambda: s.one(tip="Back").live, 3) and not s.one(tip="Forward").live)
    s.press(s.one(tip="Back"))
    check("and goes there", s.loaded(t, "article") and s.until(lambda: s.one(tip="Forward").live, 3), s.tab(t).url)
    s.key("l", C)
    check("Ctrl+L edits the address in its place", s.until(lambda: near(s.one(css="address").box[:3], field(s).box[:3]), 5),
          (s.find(css="address", shown=False)[0].box, field(s).box))
    typed("exam")
    s.snap("34-bar-editing")
    s.pointer.key("Escape")
    s.until(lambda: not s.win().field, 3)
    s.ask("pagefull", tab=t)
    time.sleep(0.5)
    hidden = not s.find(css="address-bar")
    s.ask("pagefull")
    time.sleep(0.5)
    check("it goes in a page's full screen, and comes back", hidden and s.find(css="address-bar"))
    s.set("show_address", False)
    time.sleep(0.4)
    s.key("l", C)
    time.sleep(0.4)
    check("switched off, it's away and the field is in the middle", not s.find(css="address-bar") and not s.find(css="in-bar") and s.win().field)
    s.pointer.key("Escape")
    s.set("show_address", True)
    time.sleep(0.4)
    check("and it comes back", s.find(css="address-bar"))

    # From a made-up Brave: this Seek's home folder is a throwaway one.
    s.page("import")

    def panel():
        return s.one(css="plate")

    s.until(lambda: s.says("1 bookmark", panel()), 10)
    seen = s.texts(panel())
    check("import counts first and takes nothing", "1 bookmark" in seen and "1 page" in seen and "brought" not in json.dumps(marks_of(s)), seen)
    s.snap("36-import")
    s.press("Bring Them In")
    s.until(lambda: any("new bookmark" in x for x in s.texts(panel())), 5)
    check("then brings them in", "brought.example" in json.dumps(marks_of(s)) and s.until(lambda: any("visited.example" in x for x in visits(s)), 3)
          and any("1 new bookmark" in x for x in s.texts(panel())), s.texts(panel()))
    s.press("Bring Them In")
    check("twice brings nothing twice", s.until(lambda: any("0 new bookmarks, 1 already here" in x for x in s.texts(panel())), 5)
          and json.dumps(marks_of(s)).count("brought.example") == 1, s.texts(panel()))

    # The welcome.
    (Path(s.data) / "imports.json").rename(Path(s.data) / "imports.away")
    s.page("welcome")
    n = len(s.tabs())

    def foot():
        return [x for x in s.texts(s.one(css="welcome-foot"))]

    for i, name in enumerate(("what", "bring", "look", "links")):
        time.sleep(0.6)
        said = foot()
        s.snap(f"37-welcome-{name}")
        want = {1: "Not Now", 3: "Start Browsing"}.get(i, "Continue")
        check(f"welcome: {name}", want in said and ("Skip" in " ".join(said)) == (i in (0, 2)), said)
        s.press(want)
    check("the welcome closes itself", s.until(lambda: len(s.tabs()) == n - 1 and not any("welcome" in x.url for x in s.tabs()), 3), [x.url for x in s.tabs()])


# -- many tabs ---------------------------------------------------------------------------------------

def saved(s):
    """The windows in the session, as Python's Seek reads them."""
    sys.path.insert(0, os.environ.get("SEEK_PYTHON", str(Path(__file__).resolve().parents[2] / "linux-python")))
    from seek.session import parse_session
    s.ask("save")
    time.sleep(0.2)
    return parse_session(s.file("data/session.json"))


TONE = """
(() => { const n = 8000 * 30, b = new ArrayBuffer(44 + n * 2), d = new DataView(b);
  const w = (o, s) => [...s].forEach((c, i) => d.setUint8(o + i, c.charCodeAt(0)));
  w(0, 'RIFF'); d.setUint32(4, 36 + n * 2, true); w(8, 'WAVEfmt '); d.setUint32(16, 16, true); d.setUint16(20, 1, true); d.setUint16(22, 1, true);
  d.setUint32(24, 8000, true); d.setUint32(28, 16000, true); d.setUint16(32, 2, true); d.setUint16(34, 16, true); w(36, 'data'); d.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) d.setInt16(44 + i * 2, i % 40 < 20 ? 1 : -1, true);
  window.a = document.createElement('audio'); a.src = URL.createObjectURL(new Blob([b], {type: 'audio/wav'})); a.loop = true;
  document.body.append(a); a.play().catch(e => window.no = String(e)); })(); 1
"""  # a sound nobody could hear: one step of 32768


@phase()
def many(s):
    s.key("Escape")
    s.ask("size", w=1280, h=820)
    a, b, c = s.open(f"{BASE}/article.html?a"), s.open(f"{BASE}/page2.html?b"), s.open(f"{BASE}/article.html?c")
    d = s.open(f"{BASE}/page2.html?d", select=False)
    s.until(lambda: all(t.title for t in s.tabs()))

    # Ctrl+Tab.
    s.key("Tab", C)
    quiet = not s.find(css="switcher")
    s.ask("letgo")
    check("a quick Ctrl+Tab goes to the tab before", quiet and s.win().active == b, s.win().active)
    s.key("Tab", C)
    s.ask("letgo")
    check("and again comes back", s.win().active == c)
    check("a tab is pictured once it's left", s.until(lambda: s.tab(b).picture, 5))
    s.key("Tab", C)
    time.sleep(0.5)
    cards = s.find(css="switcher-card")
    check("held, the cards show, last used first", len(cards) == 4 and all(k.box[2] <= 180 for k in cards)
          and [s.texts(k)[-1] for k in cards][:3] == ["The Quiet Article", "Second Page", "The Quiet Article"], [s.texts(k) for k in cards])
    s.snap("40-switcher")
    s.key("Right", C)
    s.key("ISO_Left_Tab", C | S)
    s.key("Tab", C)
    s.ask("letgo")
    check("the arrows and Shift move, letting go takes the card", s.win().active == a and not s.find(css="switcher"), s.win().active)
    s.key("Tab", C)
    s.key("Tab", C)
    s.key("Escape", C)
    s.ask("letgo")
    check("Escape changes nothing", s.win().active == a)

    # Side by side.
    s.js(a, "window.kept = 7; scrollTo(0, 300); 1")
    s.ask("join", tab=a, **{"with": b})
    even = s.until(lambda: s.tab(b).box[2] > 0 and abs(s.tab(a).box[2] - s.tab(b).box[2]) <= 1, 5)
    pa, pb = s.tab(a), s.tab(b)
    check("two tabs side by side", even and pa.seen and pb.seen and abs(pb.box[0] - pa.box[0] - pa.box[2] - 7) <= 1, (pa.box, pb.box))
    check("neither page loaded again", s.js(a, "window.kept") == 7 and s.js(a, "scrollY") > 0)
    check("together in the column", [t.id for t in s.tabs()][:2] == [a, b], [t.id for t in s.tabs()])
    s.snap("41-split")
    s.ask("sleep", tab=b, early=True)
    check("both count as on screen: neither sleeps", not s.tab(a).asleep and not s.tab(b).asleep)
    whole = s.one(css="split-divider").box
    s.click([whole[0] + 60, whole[1] + 200, 4, 4])
    check("a press in a page makes it the one in use", s.until(lambda: s.win().active == b, 3))
    divider, before = s.one(css="split-divider"), s.tab(a).box[2]
    middle = s.centre(divider)
    s.drag(divider, (middle[0] + 100, middle[1]))
    moved = s.tab(a).box[2]
    s.drag(s.one(css="split-divider"), (middle[0] + 6, middle[1]))
    check("the divider moves, and catches at even", abs(moved - before - 100) <= 3 and s.tab(a).ratio == 0.5, (before, moved, s.tab(a).ratio))
    s.ask("move", tab=b, to=0)
    ids = [t.id for t in s.tabs()]
    s.ask("move", tab=c, to=1)
    two = [t.id for t in s.tabs()]
    s.ask("select", tab=a)
    s.key("Page_Down", C | S)
    three = [t.id for t in s.tabs()]
    check("the two move as one, and nothing comes between", all(x.index(b) == x.index(a) + 1 for x in (ids, two, three)) and ids[0] == a, (ids, two, three))
    at = [t.id for t in s.tabs()].index(a)
    check("the split is in the session", saved(s)[0]["splits"] == [(at, at + 1, 0.5)], saved(s)[0]["splits"])
    s.js(a, "document.documentElement.requestFullscreen().catch(e => window.no = String(e)); 1")
    alone = s.until(lambda: s.tab(a).seen and not s.tab(b).seen, 4)
    s.js(a, "document.exitFullscreen(); 1")
    check("a video in full screen has it all", alone and s.until(lambda: s.tab(a).seen and s.tab(b).seen, 4), (s.tab(a).seen, s.tab(b).seen))
    s.ask("select", tab=c)
    check("another tab hides both", s.until(lambda: s.tab(c).seen and not s.tab(a).seen and not s.tab(b).seen, 4))
    s.ask("select", tab=b)
    check("and one brings both back", s.until(lambda: s.tab(a).seen and s.tab(b).seen, 4))
    s.ask("close", tab=b)
    check("closing one leaves the other", s.until(lambda: s.win().active == a and not s.tab(a).paired and s.tab(a).seen, 3))
    s.key("t", C | S)
    time.sleep(0.5)
    b = s.win().active
    s.loaded(b)
    s.key("n", C | A)
    time.sleep(0.3)
    go(s, f"{BASE}/page2.html?beside")
    s.until(lambda: s.win().active != b, 3)
    e = s.win().active
    s.loaded(e, "beside")
    check("Ctrl+Alt+N opens a page beside this one", s.tab(e)["with"] == [b, e], s.tab(e))
    s.ask("split", tab=e)
    check("Separate makes two tabs again", s.until(lambda: not s.tab(b).paired and not s.tab(e).paired and s.tab(e).seen and not s.tab(b).seen, 3))

    def drop(tab, x, over=True, win=0):
        card = s.win(win).page_card
        s.ask("dragging", tab=tab, win=next(i for i, w in enumerate(s.state().windows) if any(t.id == tab for t in w.tabs)))
        hint = over and s.ask("drop", id=card, over=True, x=x, y=100)
        s.ask("drop", id=card, what=tab, x=x, y=100)
        for i, _ in enumerate(s.state().windows):
            s.ask("dragging", win=i)
        time.sleep(0.8)
        return hint

    wide = s.ask("tree", id=s.win().page_card)[0].box[2]
    hint = drop(c, wide - 30)
    check("a tab dropped at the page's side opens there", hint and s.tab(e)["with"] == [e, c], (hint, s.tab(e)["with"]))
    s.ask("split", tab=c)
    s.ask("select", tab=c)
    s.ask("select", tab=e)
    drop(e, 20)
    check("the tab in front, dropped there, opens beside the one before it", s.tab(e)["with"] == [e, c], s.tab(e)["with"])
    s.ask("split", tab=c)
    drop(c, wide / 2)
    check("dropped in the middle, it gets its own window", len(s.state().windows) == 2 and [t.id for t in s.tabs(1)] == [c], s.state().windows)
    drop(c, wide / 2)
    check("over another window's page, it goes there and the empty one closes", s.until(lambda: len(s.state().windows) == 1, 3) and s.tab(c) and s.win().active == c)

    s.js(a, "window.kept = 8; 1")
    s.ask("tear", tab=a)
    time.sleep(0.8)
    check("a tab moves to a new window with its page", len(s.state().windows) == 2 and [t.id for t in s.tabs(1)] == [a] and s.js(a, "window.kept") == 8)
    onto = s.tabs()[-1]
    s.ask("dragging", tab=a, win=1)
    took = s.ask("drop", id=onto.row, what=a)
    time.sleep(0.9)
    ids = [t.id for t in s.tabs()]
    check("a tab goes back to another window with its page", took and len(s.state().windows) == 1 and s.win().active == a
          and ids.index(a) == ids.index(onto.id) - 1 and s.js(a, "window.kept") == 8, (took, ids, onto.id))

    # A pin's preview, with the pointer itself.
    s.ask("select", tab=b)
    s.key("d", C)
    s.ask("select", tab=e)
    time.sleep(1.4)
    s.move(*s.centre(s.ask("tree", id=s.tab(b).row)[0]))
    time.sleep(0.25)
    early = s.find(css="preview")
    shown = s.until(lambda: s.find(css="preview"), 3)
    check("resting on a pin shows its page", not early and shown and shown[0].box[2] < 270 and s.says("Second Page", shown[0]), (early, shown))
    s.snap("42-preview")
    s.move(700, 500)
    check("and leaving puts it away", s.until(lambda: not s.find(css="preview"), 3))
    s.ask("close", tab=b)  # a pin is only put down
    s.until(lambda: s.tab(b).asleep, 5)
    s.move(*s.centre(s.ask("tree", id=s.tab(b).row)[0]))
    shown = s.until(lambda: s.find(css="preview"), 3)
    check("a sleeping pin says so, and sleeps on", shown and s.says("Asleep", shown[0]) and s.tab(b).asleep, shown and s.texts(shown[0]))
    s.move(700, 500)

    # What plays out of sight.
    s.js(c, TONE)
    plays = s.until(lambda: s.tab(c).sounding, 6)
    if plays:
        row = s.until(lambda: s.find(css="play-pause"), 3)
        check("a tab playing out of sight gets a row", row and len(row) == 1)
        s.press(row[0])
        ok = s.until(lambda: s.js(c, "a.paused"), 3)
        check("pause pauses it, and the row stays", ok and s.tab(c).halted and s.find(css="play-pause") and not s.tab(c).hushed, s.tab(c))
        s.press(s.one(css="play-pause"))
        check("play goes on with it", s.until(lambda: s.js(c, "a.paused") is False and not s.tab(c).halted, 3), s.tab(c))
        s.js(c, "a.muted = true; 1")
        s.ask("select", tab=c)
        s.ask("select", tab=e)
        check("muted by the page, it isn't one that plays", s.until(lambda: not s.find(css="play-pause"), 6), s.tab(c))
        s.js(c, "a.pause(); 1")
    else:
        print("INFO nothing plays here:", s.js(c, "String(window.no) + a.paused + a.error + a.readyState"))

    # Tabs that close themselves.
    s.ask("select", tab=e)
    for t in (b, c, d):
        s.ask("aged", tab=t, hours=13)
    s.ask("closeold")
    check("no tab closes by itself unless asked to", s.tab(c) and s.tab(d))
    s.set("close_after_hours", 12)
    for _ in range(3):
        s.ask("closeold")
        time.sleep(0.5)
    kept = s.file("data/archive.json")
    check("then old ones do, pins don't", s.tab(c) is None and s.tab(d) is None and s.tab(b) and "?c" in json.dumps(kept) and "?d" in json.dumps(kept), kept)
    s.set("close_after_hours", 0)
    s.page("closed")
    check("they're listed", s.says("article.html?c", s.one(css="plate")), s.texts(s.one(css="plate")))
    s.snap("44-closed")

    # The little window.
    n = len(s.tabs())
    s.ask("little", url=f"{BASE}/article.html?link")
    s.until(lambda: s.win(1).tabs[0].title, 10)
    w = s.win(1)
    t = w.active
    check("a link from another app opens in a little window", w.little and len(s.tabs()) == n and w.size[0] == 900 and s.find("Keep in Seek", win=1), w)
    s.snap("45-little", win=1)
    s.key("d", C, win=1)
    check("no pins in it", s.until(lambda: s.says("Keep the page first", win=1), 2) and not s.tab(t).pinned)
    s.js(t, f"window.open('{BASE}/page2.html?from-little'); window.kept = 9; 1")
    check("what it opens goes to the main window", s.until(lambda: "from-little" in s.tab(s.win().active).url, 4) and len(s.tabs(1)) == 1, [x.url for x in s.tabs()])
    s.key("comma", C, win=1)
    check("Seek's pages too", s.until(lambda: "settings" in s.tab(s.win().active).url, 3) and len(s.tabs(1)) == 1)
    s.key("Return", C, win=1)
    check("Keep moves its page to the main window", s.until(lambda: len(s.state().windows) == 1 and s.win().active == t, 4) and s.js(t, "window.kept") == 9)
    s.ask("little", url=f"{BASE}/article.html?two")
    s.until(lambda: s.win(1).tabs[0].title, 10)
    s.key("w", C, win=1)
    check("Ctrl+W closes it", s.until(lambda: len(s.state().windows) == 1, 4))


# -- spaces ------------------------------------------------------------------------------------------

@phase()
def spaces(s):
    s.key("Escape")
    page = f"{BASE}/article.html"
    a = s.open(page)
    check("one space is there with the way to a second", s.find(css="spaces") and s.win().space == "home" and s.find(tip="New Space…"))
    s.js(a, "document.cookie = 'who=home; max-age=999'; localStorage.who = 'home'; window.kept = 7; 1")
    s.ask("mark", title="Mine", url="https://mine.example/")
    s.press(s.one(tip="New Space…"))
    s.until(lambda: s.win().dialog, 3)
    time.sleep(0.4)
    s.snap("50-space-edit")
    form = s.one(css="space-edit")
    s.text(s.one(type="GtkEntry", of=form), "Work")
    marks = [x for x in s.find(type="GtkToggleButton", of=form) + s.find(type="GtkCheckButton", of=form)]
    s.press("Create")
    s.until(lambda: s.win().space != "home", 4)
    time.sleep(0.4)
    home, work = s.state().spaces
    work = work[0]
    check("a new space: empty, in front, of its own", s.win().space == work and not s.tabs() and s.state().spaces[1][1] == "Work" and s.win().field, (s.state().spaces, len(marks)))
    s.key("Escape")
    b = s.open(page)
    check("it is signed out of the first", s.js(b, "document.cookie + (localStorage.who ?? '')") == "", s.js(b, "document.cookie"))
    s.js(b, "document.cookie = 'who=work; max-age=999'; 1")
    key = s.win().profile
    own = Path(s.data) / "profiles" / key if key else None
    check("its history and bookmarks are its own", key and "Mine" not in json.dumps(s.file(str(next(Path(s.profile).rglob(f"*{key}*/bookmarks.json"), "none"))) or []),
          (key, own))
    s.snap("51-work")
    check("the first is as it was, awake", s.js(a, "document.cookie") == "who=home" and a in [t.id for t in s.win().parked["home"]])
    s.key("1", C | A)
    time.sleep(0.6)
    check("Ctrl+Alt+1 goes back, to the same page", s.win().space == "home" and [t.id for t in s.tabs()] == [a] and s.win().active == a
          and s.tab(a).seen and s.js(a, "window.kept") == 7)
    s.key("k", C | A)
    time.sleep(0.4)
    on = s.win().space == work and s.win().active == b
    s.key("k", C | A)
    time.sleep(0.3)
    check("Ctrl+Alt+K goes on, and stops at the last", on and s.win().space == work)

    s.ask("swipe", by=[[1, 9], [-70, 2]])
    time.sleep(0.5)
    check("up and down scrolls the tabs", s.win().space == work)
    s.ask("swipe", by=[[-10, 1]] * 4)
    time.sleep(0.7)
    check("a short swipe goes back", s.win().space == work)
    s.ask("swipe", by=[[-10, 1]] * 12)
    check("a longer one brings the one before, once", s.until(lambda: s.win().space == "home", 3))
    time.sleep(0.6)

    shared = s.ask("addspace", name="Shared", profile="")
    c = s.open(f"{BASE}/page2.html")
    s.js(c, "window.kept = 3; 1")
    s.ask("tospace", tab=c, name=shared)
    check("moved with its page where the sign-ins are the same", s.until(lambda: c in [t.id for t in s.win().parked[shared]], 3)
          and s.js(c, "window.kept") == 3 and s.win().active == a)
    d = s.open(f"{BASE}/page2.html?x")
    s.ask("tospace", tab=d, name=work)
    new = s.win().parked[work][-1]
    check("opened anew where they aren't", new.id != d and new.url.endswith("?x") and s.tab(d) is None, new)
    pop = s.ask("after", tab=b, url=f"{BASE}/page2.html?pop", select=False)
    s.until(lambda: any(t.id == pop and t.title for t in s.win().parked[work]), 10)
    check("a tab from another space opens there, out of sight", pop in [t.id for t in s.win().parked[work]] and s.win().active == a)
    s.ask("showtab", tab=pop)
    check("going to it goes to its space", s.until(lambda: s.win().space == work and s.win().active == pop, 3))
    s.ask("close", tab=pop)
    s.ask("space", name="home")
    time.sleep(0.4)
    s.key("t", C | S)
    check("a closed tab comes back in its own space", s.until(lambda: s.win().space == work and s.tab().url.endswith("?pop"), 4), s.win())
    s.ask("space", name="home")
    time.sleep(0.4)
    s.ask("close", tab=c)
    check("a page out of sight can be closed", s.until(lambda: not s.win().parked.get(shared), 3), s.win().parked.get(shared))

    wd = saved(s)[0]
    kept = {p["space"]: [t["url"] for t in p["tabs"]] for p in wd["parked"]}
    check("every row is in the session", wd["space"] == "home" and len(wd["tabs"]) == 1 and len(kept.get(work, [])) == 3, kept)
    s.quit()
    s.start()
    s.until(lambda: s.tabs(), 5)
    rows_ = s.win().parked.get(work) or []
    check("and comes back from it", s.win().space == "home" and len(s.tabs()) == 1 and len(rows_) == 3 and all(t.asleep for t in rows_), s.win())
    s.ask("space", name=work)
    check("asleep until its space is shown", s.until(lambda: s.tab().title and sum(not t.asleep for t in s.tabs()) == 1, 8), s.tabs())
    s.until(lambda: s.js(s.win().active, "document.cookie"), 5)
    t = next(t.id for t in s.tabs() if "article" in t.url)
    s.ask("select", tab=t)
    s.loaded(t)
    check("still signed in as itself", s.js(t, "document.cookie") == "who=work", s.js(t, "document.cookie"))

    s.ask("space", name="home")
    s.page("spaces")
    seen = s.texts(s.one(css="plate"))
    check("the page lists them", [n for n in seen if n in ("Home", "Work", "Shared")][:3] == ["Home", "Work", "Shared"] and any("Shares its sign-ins with Shared" in x for x in seen), seen)
    s.snap("52-spaces")
    s.ask("dropspace", name=work)
    time.sleep(1)
    check("deleting one closes its tabs", work not in [x[0] for x in s.state().spaces] and not s.win().parked.get(work) and s.tab(t) is None)
    left = [str(p) for p in Path(s.profile).rglob("history.sqlite") if key in str(p)]
    check("and erases what was only its own", not left or not count(left[0]), left)
    a = next(t.id for t in s.tabs() if "article" in t.url)
    s.ask("select", tab=a)
    s.loaded(a)
    check("the first is untouched", s.js(a, "document.cookie") == "who=home" and names(marks_of(s)) == ["Mine"])


# -- groups and folders ---------------------------------------------------------------------------------

@phase()
def groups(s):
    s.key("Escape")

    def rows_(win=0):
        everything = s.tree(win=win)
        tails = {t.row: t.url.rsplit("?", 1)[-1] for t in s.tabs(win)}
        names_ = {t.group.name for t in s.tabs(win) if t.group}
        out = []
        for i, x in enumerate(everything):
            if "tab-row" not in x.css or "new-tab" in x.css or not x.shown:
                continue
            up = x
            while up.up is not None and up.id not in tails:
                up = everything[up.up]
            title = next((y.text for y in everything[i:] if "title" in y.css), "")
            if up.id in tails:
                out.append((x.box[1], tails[up.id]))
            elif title in names_:
                out.append((x.box[1], title.upper()))
        return " ".join(n for _y, n in sorted(out))

    def now(want, seconds=3):
        return s.until(lambda: rows_() == want, seconds)

    def drop(what, onto, group=False, group_onto=False):
        """`onto`: a tab, a tab in the group whose heading it is, or None for the end."""
        order = s.tree()
        if onto is None:
            target = next(x for x in order if "new-tab" in x.css)
            target = order[target.up]
        elif group_onto:
            name = s.tab(onto).group.name
            target = next(x for x in order if x.shown and "title" in x.css and x.text == name)
            while target.type != "SeekScaleBin":
                target = order[target.up]
        else:
            target = Bag(id=s.tab(onto).row)
        said = s.ask("drop", id=target.id, what=what, group=group)
        time.sleep(0.3)
        return said

    t = {n: s.open(f"{BASE}/page2.html?{n}", select=n == "a") for n in "abcdef"}
    a, b, c, d, e, f = t.values()
    s.until(lambda: all(x.title for x in s.tabs()))
    check("no groups at first", now("a b c d e f"), rows_())
    s.ask("select", tab=b)
    s.key("g", C | A)
    s.until(lambda: s.win().dialog, 3)
    time.sleep(0.4)
    s.snap("60-group-new")
    s.text(s.one(type="GtkEntry", of=s.one(css="space-edit")), "Trip")
    s.press("Create")
    check("Ctrl+Alt+G groups the tab in front", now("a TRIP b c d e f"), rows_())
    time.sleep(0.5)
    light, row = s.one(css="highlight").box, s.ask("tree", id=s.tab(b).row)[0].box
    check("the highlight is on its row", abs(light[1] - row[1]) <= 2, (light, row))
    drop(d, b, group_onto=True)
    check("a tab dropped on the heading goes last in it", now("a TRIP b d c e f"), rows_())
    drop(f, b)
    check("one dropped on a tab in it takes its place", now("a TRIP f b d c e"), rows_())
    n = s.ask("after", tab=b, url=f"{BASE}/page2.html?n", select=False)
    s.loaded(n, "n")
    check("a link's tab opens in the group", now("a TRIP f b n d c e") and s.tab(n).group.name == "Trip", rows_())
    drop(b, c)
    check("one dropped outside leaves it", now("a TRIP f n d b c e") and not s.tab(b).group, rows_())
    time.sleep(0.5)
    s.snap("61-group")

    s.ask("select", tab=a)
    s.ask("group", tab=f, name="fold")
    check("folded, its tabs have no rows", now("a TRIP b c e", 5) and [x.text for x in s.find(css="count")] == ["3"], (rows_(), s.find(css="count")))
    s.key("Page_Down", C)
    check("the tab in front still has its row", now("a TRIP f b c e", 5) and s.win().active == f, rows_())
    s.ask("select", tab=c)
    check("until another is", now("a TRIP b c e", 5), rows_())

    s.ask("select", tab=b)
    s.key("Page_Up", C | S)
    check("the keys go past a folded group", now("a b TRIP c e"), rows_())
    s.ask("group", tab=f, name="fold")
    s.key("Page_Down", C | S)
    check("into an open one", now("a TRIP b f n d c e") and s.tab(b).group, rows_())
    for _ in range(3):
        s.key("Page_Down", C | S)
    check("along it", now("a TRIP f n d b c e") and s.tab(b).group, rows_())
    s.key("Page_Down", C | S)
    check("and out at its end", now("a TRIP f n d b c e") and not s.tab(b).group, rows_())

    s.ask("gather", tab=e, name="Work", colour=2)
    check("a second group", now("a TRIP f n d b c WORK e"), rows_())
    drop(e, a, group=True)
    check("a heading takes its group along, up", now("WORK e a TRIP f n d b c"), rows_())
    drop(e, f, group=True, group_onto=True)
    check("down past another", now("a TRIP f n d WORK e b c") or now("a WORK e TRIP f n d b c", 0.2), rows_())
    where = rows_()
    drop(e, None, group=True)
    check("and to the end", now("a TRIP f n d b c WORK e"), rows_())
    print("INFO onto a heading it went:", where)
    s.ask("join", tab=f, **{"with": a})
    check("a split is in one group", now("TRIP f a n d b c WORK e") and s.tab(a).group.name == "Trip", rows_())
    s.ask("split", tab=a)
    s.ask("act", tab=a, name="group-out")
    check("taken out, to just after it", now("TRIP f n d a b c WORK e"), rows_())

    s.ask("act", tab=a, name="pin")
    check("a pin is a square", now("TRIP f n d b c WORK e") and "pin" in " ".join(s.ask("tree", id=s.tab(a).row)[0].css + s.ask("tree", id=s.tab(a).row)[-1].css + [z for y in s.ask("tree", id=s.tab(a).row) for z in y.css]), rows_())
    s.ask("gather", tab=a, name="Daily", colour=3)
    check("in a folder it's a row, above the rest", now("DAILY a TRIP f n d b c WORK e") and s.tab(a).group.pinned, rows_())
    drop(b, a, group_onto=True)
    check("a tab dropped on a folder is pinned", now("DAILY a b TRIP f n d c WORK e") and s.tab(b).pinned and s.tab(b).home == s.tab(b).url, rows_())
    no = drop(b, f, group_onto=True), drop(b, c)
    check("a pin can't go in a group of tabs", no == (False, False) and s.tab(b).group.name == "Daily", no)
    drop(a, c, group=True)
    check("nor a folder among them", rows_().startswith("DAILY a b"), rows_())
    drop(b, a)
    check("pins change places in it", s.until(lambda: rows_().startswith("DAILY b a TRIP"), 3), rows_())
    s.ask("select", tab=b)
    s.ask("close", tab=b)
    check("closing one puts it down", s.until(lambda: s.tab(b).asleep, 4) and s.tab(b).title and s.win().active != b)
    time.sleep(0.4)
    s.snap("63-folder")
    m = s.ask("menuof", tab=c)
    check("a tab's menu names the groups", all(x in m for x in ("Move to Group", "Trip", "Work")) and "Daily" not in m and "Take Out of Group" not in m, m)
    m = s.ask("menuof", tab=a)
    check("a pin's the folders", "Move to Folder" in m and "Take Out of Folder" in m and "Trip" not in m, m)
    s.ask("act", tab=c, name=f"group:{s.tab(e).group.id}")
    check("and puts it in one", s.until(lambda: s.tab(c).group.name == "Work", 3), rows_())
    s.ask("act", tab=c, name="group-out")

    s.ask("select", tab=n)
    s.ask("group", tab=n, name="close")
    time.sleep(0.8)
    check("a group closes whole", "TRIP" not in rows_() and s.tab(n) is None and s.tab() and s.win().closed >= 3, rows_())
    s.key("t", C | S)
    s.key("t", C | S)
    time.sleep(0.6)
    trip = [x for x in s.tabs() if x.group and x.group.name == "Trip"]
    check("its tabs come back into it", rows_().count("TRIP") == 1 and len(trip) == 2, rows_())
    s.ask("group", tab=trip[0].id, name="fold")
    s.ask("select", tab=c)
    time.sleep(0.6)
    before = rows_()
    kept = {g["name"] for g in saved(s)[0]["groups"].values()}
    check("groups are in the session", kept == {"Trip", "Work", "Daily"}, kept)
    s.quit()
    s.start()
    time.sleep(0.8)
    check("and come back from it as they were", now(before) and next(x for x in s.tabs() if x.group and x.group.name == "Trip").group.collapsed, (rows_(), before))
    other = s.ask("addspace", name="Other")
    s.ask("space", name=other)
    time.sleep(0.5)
    none = rows_()
    parked = saved(s)[-1]["parked"]
    s.ask("space", name="home")
    check("another space has none, and they're there on the way back", none == "" and now(before), (none, rows_()))
    check("a parked row keeps its groups in the session", parked and len(parked[0]["groups"]) == 3, str(parked)[:300])
    by = {x.url.rsplit("?", 1)[-1]: x.id for x in s.tabs()}
    s.ask("group", tab=by["a"], name="ungroup")
    check("a deleted folder leaves its pins as squares", s.until(lambda: "DAILY" not in rows_() and s.tab(by["a"]).pinned and not s.tab(by["a"]).group, 3), rows_())
    s.ask("group", tab=by["e"], name="edit")
    s.until(lambda: s.win().dialog, 3)
    s.text(s.one(type="GtkEntry", of=s.one(css="space-edit")), "Office")
    s.press("Save")
    check("a group is renamed", s.until(lambda: "OFFICE" in rows_(), 3), rows_())
    s.snap("64-end")
    s.ask("tear", tab=by["e"])
    time.sleep(0.8)
    check("a tab in another window is in no group", len(s.state().windows) == 2 and not s.tabs(1)[0].group and "OFFICE" not in rows_(), rows_())
    s.ask("watch", win=1)
    s.ask("shut", win=1)
    check("a closed window is freed", s.until(lambda: not s.ask("watched"), 6), s.ask("watched"))


# -- what was open last time ------------------------------------------------------------------------------

@phase()
def restore(s):
    s.key("Escape")
    a = s.open(f"{BASE}/article.html")
    s.key("d", C)
    b = s.open(f"{BASE}/article.html?two")
    s.ask("load", tab=b, url=f"{BASE}/page2.html")
    s.loaded(b, "page2")
    c = s.open(f"{BASE}/video.html")
    s.until(lambda: all(t.title for t in s.tabs()))
    s.key("s", C)
    time.sleep(0.6)
    s.ask("select", tab=b)
    s.quit()
    s.start()
    s.until(lambda: s.tab() and s.tab().title and not s.tab().loading, 10)
    tabs = s.tabs()
    check("session restored", [t.url.rsplit("/", 1)[-1] for t in tabs] == ["article.html", "page2.html", "video.html"], tabs)
    check("pin restored as a pin", tabs[0].pinned and not tabs[1].pinned)
    check("folded tabs stay folded", s.win().folded and not s.win().field)
    check("only the front tab loads at launch", [t.asleep for t in tabs] == [True, False, True], [t.asleep for t in tabs])
    check("restored tab keeps its history", s.tab().back)
    s.ask("step", tab=s.tab().id, back=True)
    check("and goes back in it", s.loaded(s.tab().id, "two"), s.tab().url)
    s.app.kill()  # as a crash, or the power going
    s.app.wait()
    s.start()
    check("after being killed, the tabs are there too", len(s.tabs()) == 3, s.tabs())


def old_session():
    """tests/site/gtk3-session.json, for a site at an address as long as the one in it."""
    import base64
    import functools
    from rust_drive import Quiet
    old, new = b"127.0.0.1:8765", b"127.0.0.1:8769"
    server = ThreadingHTTPServer(("127.0.0.1", 8769), functools.partial(Quiet, directory=os.path.join(os.path.dirname(__file__), "site")))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    d = json.loads(Path(__file__).with_name("site").joinpath("gtk3-session.json").read_text().replace(old.decode(), new.decode()))
    for t in (t for w in d["windows"] for t in w["tabs"] if t.get("state")):
        t["state"] = base64.b64encode(base64.b64decode(t["state"]).replace(old, new)).decode()
    return {"data/session.json": d}


@phase(files=old_session)
def gtk3(s):
    ok = s.until(lambda: s.tab().title and not s.tab().loading and "article.html" in s.tab().url, 15)
    tabs = s.tabs()
    check("a session of Seek's first days opens", ok and len(tabs) == 6 and tabs[0].pinned and tabs[0].title == "The Quiet Article"
          and s.win().active == tabs[0].id and [t.asleep for t in tabs] == [False] + [True] * 5, tabs)
    check("with where its pages had been", tabs[0].back or tabs[0].forward, tabs[0])


# -- reading mode -----------------------------------------------------------------------------------------------

@phase()
def reader(s):
    s.key("Escape")

    def ask(tab, script):
        return s.js(tab, "(() => { const q = (s) => document.querySelector('#seek-reader ' + s); const css = (s, p) => "
                         "getComputedStyle(typeof s === 'string' ? q(s) : s)[p]; const text = document.body.innerText; " + script + " })()")

    def read(name):
        tab = s.open(f"{BASE}/reader/{name}.html")
        time.sleep(0.3)
        t0 = time.monotonic()
        s.key("r", C | S)
        s.until(lambda: s.tab(tab).reading, 4)
        return tab, time.monotonic() - t0

    def one(name, words, script, want):
        tab, _t = read(name)
        s.until(lambda: ask(tab, script) == want, 5)
        got = ask(tab, script)
        check(words, got == want, got)

    one("comments", "the article, without its comments or the links beside it",
        "return [text.includes('article 7'), text.includes('Nice, thanks'), text.includes('Rail'), q('h1').textContent]", [True, False, False, "With comments"])
    one("cited", "an article full of sources is still the article", "return [text.includes('cited 7'), text.includes('stray')]", [True, False])
    one("plain", "a page that is all text", "return [text.includes('bare 3'), document.querySelectorAll('h1').length]", [True, 1])
    one("breaks", "an old page with line breaks for paragraphs", "return [text.includes('broken 0'), text.includes('broken 8'), text.includes('Essays')]", [True, True, False])
    one("docs", "first paragraphs outside the box come, a site's own buttons don't", "return [text.includes('opening.'), text.includes('noted.'), "
        "!!q('copy-button, my-note'), text.includes('all link'), q('p:not([class])').innerText.slice(0, 8)]", [True, True, False, False, "opening."])
    tab, _t = read("none")
    check("a page of links has no article, and is left alone", not s.tab(tab).reading)
    tab, took = read("deep")
    check("a deep page is quick", s.tab(tab).reading and took < 1.5, f"{took:.2f} s")
    tab, _t = read("news")
    time.sleep(0.5)
    r = ask(tab, """return {
        order: [...document.querySelectorAll('#seek-reader > *')].slice(0, 5).map((e) => e.className || e.tagName),
        lead: !!q('#lead') && q('#lead').naturalWidth, h1: document.querySelectorAll('h1').length,
        has: ['A. Writer', 'comes down to', 'A caption', 'story 2', 'rest of it', 'boxed 1', 'last.'].filter((x) => !text.includes(x)),
        not: ['The Paper', 'Not shown', 'screen reader', 'Skip this', 'Sign up', 'aside', 'Foot'].filter((x) => document.body.textContent.includes(x)),
        list: css('#list', 'listStyleType'), size: css('p:not([class])', 'fontSize'), ground: css(document.body, 'backgroundColor'),
        wide: document.documentElement.scrollWidth <= innerWidth, pressed: !!q('#pressed') && !q('button'), late: q('#late').naturalWidth,
        gone: ['#broken', '#ad', '#fake', 'form', 'input', 'style'].filter((s) => q(s)), film: q('#film') && q('#film').src,
        table: q('#t').parentNode.className, link: q('#link').href}""")
    check("the title, byline, subheading, then the picture", r.order[:2] == ["H1", "seek-from"] and "seek-above" in r.order[2] and r.lead > 100 and r.h1 == 1, r)
    check("nothing of the article is missing, and nothing around it is there", r.has == [] and r["not"] == [], r)
    check("the site's styles are gone and Seek's apply, where the site allows no others",
          r.list == "disc" and r.size == "18px" and r.ground in ("rgb(255, 255, 255)", "rgb(28, 28, 28)") and r.wide, r)
    check("pictures: in a button, not loaded yet, broken", r.pressed and r.late > 100 and r.gone == [], r)
    check("a film stays, an ad's frame doesn't", (r.film or "").endswith("/embed/none") and r.table == "seek-wide" and r.link.endswith("page2.html"), r)
    s.snap("70-reader")
    for theme, ground in (("dark", "rgb(28, 28, 28)"), ("light", "rgb(255, 255, 255)")):
        s.set("theme", theme)
        check(f"it follows the window: {theme}", s.until(lambda: ask(tab, "return css(document.body, 'backgroundColor')") == ground, 5))
        s.snap(f"71-reader-{theme}")
    s.key("r", C | S)
    s.until(lambda: not s.tab(tab).reading, 4)
    s.loaded(tab, "news")
    check("and the page is back as it was", s.until(lambda: ask(tab, "return [!!document.getElementById('seek-reader'), !!document.querySelector('aside')]") == [False, True], 5))


# -- what a page can't do ------------------------------------------------------------------------------------------

def an_app():
    """An app for testapp: links, in a folder of its own: it only writes that it was opened."""
    share = Path(tempfile.mkdtemp(prefix="seek-app-"))
    (share / "applications").mkdir()
    (share / "applications/testapp.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName=Test App\nExec=sh -c \"echo $0 >> {share}/opened\" %u\nMimeType=x-scheme-handler/testapp;\n")
    (share / "applications/mimeapps.list").write_text("[Default Applications]\nx-scheme-handler/testapp=testapp.desktop\n")
    (share / "applications/mimeinfo.cache").write_text("[MIME Cache]\nx-scheme-handler/testapp=testapp.desktop;\n")
    return {"XDG_DATA_HOME": str(share)}


@phase(env=an_app)
def guard(s):
    import signal
    import socket
    s.key("Escape")
    dead = socket.create_server(("127.0.0.1", 0))  # takes a connection and never answers
    slow = f"http://localhost:{dead.getsockname()[1]}/bank"
    page = f"{BASE}/page2.html"

    def shown():
        return (s.find(css="host") or [{"text": ""}])[0]["text"]

    a = s.open(page)
    s.js(a, f"location.href = '{slow}'; 1")
    s.until(lambda: s.tab(a).loading, 5)
    time.sleep(0.5)
    s.js(a, "navigator.geolocation.getCurrentPosition(() => {}, () => {}); 1")
    asked = s.until(lambda: [t for t in s.texts() if "wants to know your location" in t], 4)
    s.ask("answer", value="dismiss")
    check("a page going to a slow site keeps its own name", s.tab(a).url == page and s.says("127.0.0.1", s.one(css="address")) and not s.says("localhost"),
          (s.tab(a).url, s.texts(s.one(css="address"))))
    check("and asks for the location in its own", asked == ["127.0.0.1 wants to know your location"], asked)
    s.until(lambda: not s.win().dialog, 3)
    s.key("Escape")
    time.sleep(0.4)
    check("stopped, it is still there", s.tab(a).url == page and not s.tab(a).loading, s.tab(a).url)
    s.ask("load", tab=a, url=slow)
    time.sleep(0.5)
    typed = s.tab(a).url
    s.js(a, f"location.href = '{BASE}/article.html'; 1")
    s.loaded(a, "article")
    check("an address you typed shows at once", typed == slow and s.tab(a).url.endswith("article.html"), (typed, s.tab(a).url))
    s.js(a, "history.pushState({}, '', '/elsewhere'); 1")
    time.sleep(0.4)
    check("a page's own steps show", s.tab(a).url == f"{BASE}/elsewhere", s.tab(a).url)
    gone = socket.create_server(("127.0.0.1", 0))
    nowhere = f"http://127.0.0.1:{gone.getsockname()[1]}/"
    gone.close()  # nothing listens there
    s.ask("load", tab=a, url=nowhere)
    time.sleep(1.2)
    check("a page that can't be had says its own address", s.tab(a).url == nowhere and s.tab(a).failed, s.tab(a))
    s.ask("load", tab=a, url=page)
    s.loaded(a, "page2")

    s.js(a, f"window.pop = window.open('{slow}'); 1")
    s.until(lambda: len(s.tabs()) == 2, 5)
    time.sleep(0.5)
    pop = s.tab()
    check("a popup has no name before its page", pop.id != a and pop.url == "about:blank" and not s.says("localhost"), (pop, s.texts()))
    s.ask("close", tab=pop.id)
    s.ask("select", tab=a)

    # Links other apps open.
    opened = Path(s.env["XDG_DATA_HOME"]) / "opened"
    s.ask("load", tab=a, url=f"{BASE}/guard.html")  # by itself, not clicked: smb, then twice an app
    s.loaded(a, "guard")
    time.sleep(0.6)
    quiet = not s.win().dialog
    s.until(lambda: s.win().dialog, 5)
    time.sleep(0.3)
    words = s.texts()
    s.ask("answer", value="no")
    time.sleep(5)
    check("another app opens only when you say so", quiet and "Open Test App?" in words and any("127.0.0.1 wants to open a link in it" in x for x in words)
          and not opened.exists() and not s.win().dialog, (quiet, words[-6:], opened.exists(), s.win().dialog))
    # A page that stops as often as it's loaded: its process is ended, really.
    s.ask("load", tab=a, url=page)
    s.loaded(a, "page2")
    for _ in range(5):
        # Only those that have started: one killed in its first instant takes the whole
        # browser with it, by WebKitGTK's own g_error.
        for pid in web_pids(s):
            try:
                began = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")
                if time.clock_gettime(time.CLOCK_BOOTTIME) - began > 0.7:
                    os.kill(int(pid), signal.SIGKILL)
            except (ProcessLookupError, FileNotFoundError):
                pass
        time.sleep(1.2)
        if s.tab(a).title == "This page keeps stopping":
            break
    check("a page that keeps stopping isn't loaded for ever", s.until(lambda: s.tab(a).title == "This page keeps stopping", 5) and s.tab(a).url == page, s.tab(a))

    # A page that hangs: the window goes on, and offers to stop it.
    s.ask("load", tab=a, url=page)
    s.loaded(a, "page2")
    b = s.open(f"{BASE}/article.html")
    s.ask("select", tab=a)
    s.js(a, "setTimeout(() => { for (;;) {} }, 50); 1")
    time.sleep(0.4)
    s.key("r", C)
    s.until(lambda: s.win().dialog, 20)
    time.sleep(0.3)
    said = s.texts()
    waits = []
    for _ in range(40):
        t0 = time.monotonic()
        s.state()
        waits.append(time.monotonic() - t0)
        time.sleep(0.02)
    s.ask("answer", value="yes")
    check("a page that hangs can be stopped, and holds nothing else up", "This page isn't responding" in said and max(waits) < 0.2
          and s.until(lambda: s.tab(a).title == "You stopped this page", 8) and not s.tab(b).asleep, (said[-5:], max(waits), s.tab(a).title))
    dead.close()
    s.ask("load", tab=a, url=page)
    s.loaded(a, "page2")
    s.js(a, "window.ice = []; (async () => { try { const p = new RTCPeerConnection(); p.createDataChannel('x');"
            "p.onicecandidate = (e) => e.candidate && ice.push(e.candidate.candidate); await p.setLocalDescription(await p.createOffer()); }"
            "catch (e) { ice.push('error ' + e) } })(); 1")
    time.sleep(2)
    print("INFO WebRTC candidates:", s.js(a, "window.ice"))


# -- asleep: nothing is lost by it ------------------------------------------------------------------------------------

@phase()
def asleep(s):
    import socket
    s.key("Escape")
    page = f"{BASE}/sleeper.html"
    front = s.open(f"{BASE}/article.html")

    def opened(n):
        t = s.open(f"{page}?{n}")
        s.until(lambda: s.tab(t).title.startswith("token"), 10)
        return t

    def slept(t, early=True):
        s.ask("select", tab=front)
        s.ask("sleep", tab=t, early=early)
        return s.tab(t).asleep

    # The page's sessionStorage is there again before the page's own scripts.
    word = "it's \"mine\" </script> \u00e9"
    a = opened("a")
    s.js(a, f"sessionStorage.setItem('token', {json.dumps(word)}); 1")
    time.sleep(2.2)
    gone = slept(a)
    other = opened("other")
    s.ask("select", tab=a)
    s.until(lambda: s.tab(a).title.startswith("token it"), 10)
    check("a sleeping page keeps its session", gone and s.tab(a).title == "token " + word, (gone, s.tab(a).title))
    check("and no other tab gets it", s.tab(other).title == "token null", s.tab(other).title)
    s.loaded(a)
    s.ask("load", tab=a, url=f"{page}?again")
    s.loaded(a, "again")
    check("still in its next page", s.until(lambda: s.tab(a).title == "token " + word, 5))
    s.js(a, "sessionStorage.clear(); 1")
    s.ask("reload", tab=a)
    check("handed over once", s.until(lambda: s.tab(a).title == "token null", 5), s.tab(a).title)

    # At something: it stays for now, and sleeps when its time has come.
    b = opened("b")
    s.js(b, "setInterval(() => { document.getElementById('log').append(' more'); }, 200); 1")
    time.sleep(2.2)
    early = slept(b)
    check("a page still being written to isn't put to sleep early", not early and slept(b, early=False), early)
    c = opened("c")
    s.js(c, "const i = document.createElement('iframe'); i.src = 'page2.html'; document.body.append(i); i.onload = () => { i.contentWindow.focus(); }; 1")
    time.sleep(2.5)
    was = s.js(c, "[document.activeElement.tagName, document.hasFocus()]")
    check("nor one with a frame you were in", not slept(c), was)
    d = opened("d")
    s.js(d, "const h = document.createElement('div'); document.body.append(h); const s = h.attachShadow({mode: 'open'});"
            "s.innerHTML = '<textarea></textarea>'; s.firstChild.focus(); document.execCommand('insertText', false, 'draft'); 1")
    check("a draft in a shadow tree keeps its tab awake", not slept(d, early=False))

    p = s.open(f"{BASE}/panels.html")
    s.until(lambda: s.tab(p).title == "Panels ready", 10)
    s.js(p, "const at = (q, y) => { document.querySelector(q).scrollTop = y; }; sessionStorage.more = 1;"
            "at('#list', 500); at('section .p:nth-of-type(2)', 700); at('#chat', 99999); at('#still', 300); 1")
    gone = slept(p, early=False)
    s.ask("select", tab=p)
    s.until(lambda: s.tab(p).title == "Panels ready" and not s.tab(p).loading, 10)
    time.sleep(0.8)
    now = s.js(p, "[...document.querySelectorAll('.p')].map((e) => Math.round(e.scrollTop))")
    check("a page's own panels keep their place", gone and now == [500, 0, 700, 3800, 0], (gone, now))

    # A pop-up its page can still talk to; a plain link's new tab has no such tie.
    t = s.open(f"{BASE}/tied.html")
    s.js(t, "window.up = window.open('page2.html?up'); 1")
    up = s.until(lambda: next(x for x in s.tabs() if x.url.endswith("?up")), 5).id
    s.loaded(up, "up")
    s.ask("select", tab=front)
    time.sleep(0.6)
    why = [s.tab(t).awake, s.tab(up).awake]
    still = not slept(t, early=False)
    s.js(up, "opener.postMessage('the answer', '*'); 1")
    check("a page and the pop-up that answers it stay awake", why == [True, True] and still and s.until(lambda: s.tab(t).title == "got the answer", 5), (why, still, s.tab(t).title))
    s.ask("close", tab=up)
    check("until the pop-up is closed", s.until(lambda: not s.tab(t).awake, 3))
    s.ask("select", tab=t)
    n = {x.id for x in s.tabs()}
    s.js(t, "document.getElementById('link').click(); 1")
    plain = s.until(lambda: next(x for x in s.tabs() if x.id not in n), 5).id
    s.loaded(plain, "page2")
    s.ask("select", tab=front)
    time.sleep(0.6)
    why = [s.tab(t).awake, s.tab(plain).awake]
    check("a plain link's new tab lets it sleep", why == [False, False] and slept(t, early=False) and not s.tab(plain).asleep, why)

    dead = socket.create_server(("127.0.0.1", 0))
    e = opened("e")
    s.until(lambda: not s.tab(e).sending, 5)
    s.js(e, f"window.up = new AbortController(); fetch('http://127.0.0.1:{dead.getsockname()[1]}/', "
            "{method: 'POST', mode: 'no-cors', body: 'x', signal: up.signal}).catch(() => {}); 1")
    s.until(lambda: s.tab(e).sending, 5)
    s.ask("select", tab=front)
    during = s.tab(e).awake
    s.js(e, "up.abort(); 1")
    s.until(lambda: not s.tab(e).sending, 5)
    check("an upload keeps its tab awake until it's over", during and not s.tab(e).awake, (during, s.tab(e)))
    dead.close()

    # Only as many as it takes, the longest left first; never the last one left.
    s.ask("select", tab=front)
    for x in s.tabs():
        if x.id != front:
            s.ask("close", tab=x.id)
    tabs = [opened(f"f{i}") for i in range(4)]
    for t in tabs:
        s.js(t, "window.held = Array.from({length: 40}, () => new Uint8Array(1 << 20).fill(7)); 1")
    s.ask("select", tab=front)
    for i, t in enumerate(tabs):
        s.ask("aged", tab=t, hours=(300 - i) / 3600)
    time.sleep(3)

    def round_(mb):
        s.set("pages_recent_mb", mb)
        s.ask("round")
        s.until(lambda: not s.state().working, 40)
        return [s.tab(t).asleep for t in tabs]

    some = round_(s.ask("memory").pages - 30)
    most = round_(1)
    s.set("pages_recent_mb", 0)
    check("the recent pages stay, the others make room", some == [True, False, False, False] and most == [True, True, True, False]
          and not s.tab(front).asleep, (some, most))

    # A site told to stay awake stays, whatever memory says.
    for t in tabs:
        s.ask("select", tab=t)
        s.loaded(t)
    s.ask("select", tab=tabs[0])
    s.key("i", C)
    s.until(lambda: s.win().card, 3)
    switch = s.one(type="GtkSwitch", of=s.one(css="card-awake"))
    s.press(switch)
    s.key("Escape")
    s.ask("select", tab=front)
    for t in tabs:
        s.ask("aged", tab=t, hours=3)
    host, kept = s.state().settings.awake_sites, [s.tab(t).awake for t in tabs]
    s.ask("short", critical=True)
    s.until(lambda: not s.state().working, 20)
    check("the site card keeps a site awake", not switch.on and host == ["127.0.0.1"] and kept == [True] * 4 and not any(s.tab(t).asleep for t in tabs), (host, kept))
    s.set("awake_sites", [])
    check("and lets it sleep again", not s.tab(tabs[0]).awake)
    s.js(tabs[3], "document.body.insertAdjacentHTML('beforeend', '<textarea id=t></textarea>'); document.getElementById('t').focus();"
                  "document.execCommand('insertText', false, 'words'); 1")
    s.ask("short", critical=True)
    s.until(lambda: not s.state().working, 30)
    check("short of memory, every idle tab sleeps but one with words typed in it", [s.tab(t).asleep for t in tabs] == [True] * 3 + [False], [s.tab(t).asleep for t in tabs])

    # Many opened at once: a few load, the rest wait for room, or for you.
    for t in tabs:
        s.ask("close", tab=t)
    s.set("pages_recent_mb", 1)
    many_ = [s.open(f"{page}?many{i}", select=False, wait=False) for i in range(8)]
    s.until(lambda: all(s.tab(t).title.startswith("token") for t in many_[:4]), 15)
    time.sleep(1.5)
    at_first = [not s.tab(t).asleep for t in many_]
    s.ask("select", tab=many_[7])
    s.loaded(many_[7], "many7")
    chosen = [not s.tab(t).asleep for t in many_]
    s.ask("select", tab=front)
    s.set("pages_recent_mb", 5000)
    s.ask("select", tab=many_[0])
    s.ask("reload", tab=many_[0])
    check("many opened at once load a few at a time", at_first == [True] * 4 + [False] * 4 and chosen == [True] * 4 + [False] * 3 + [True], (at_first, chosen))
    check("and the rest once there's room", s.until(lambda: not any(s.tab(t).asleep for t in many_), 30), [s.tab(t).asleep for t in many_])


# -- its memory ----------------------------------------------------------------------------------------------------------

@phase(lists=True)
def memory(s):
    s.key("Escape")
    s.open("about:blank", wait=False)
    time.sleep(8)
    m = s.ask("memory")
    everything = sum(rss_own(p) for p in family(s))
    check("memory at rest", m.seek <= 90, f"window process {m.seek:.0f} MB (at most 90)")
    print(f"INFO at rest: Seek itself {m.seek:.0f} MB, everything {everything:.0f} MB")


def family(s):
    parent = {}
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            parent[int(p)] = int(open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()[1])
        except OSError:
            pass
    ours = {s.app.pid}
    while more := {p for p, up in parent.items() if up in ours} - ours:
        ours |= more
    return ours


def rss_own(pid):
    """What a process holds, pages it shares split between those that do."""
    try:
        return next(int(line.split()[1]) for line in open(f"/proc/{pid}/smaps_rollup") if line.startswith("Pss:")) / 1024
    except (OSError, StopIteration):
        return 0


# -- sign-ins kept from one day to the next -------------------------------------------------------------------------------

@phase()
def signins(s):
    seen = {}

    class Site(BaseHTTPRequestHandler):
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

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site = f"http://localhost:{server.server_port}"

    def jars():
        return sorted(Path(s.profile).rglob("session-cookies.json"), key=lambda p: len(p.parts))

    def kept(jar):
        try:
            return {c["name"]: c["value"] for c in json.loads(jar.read_text())["cookies"]}
        except (OSError, ValueError, KeyError):
            return {}

    s.key("Escape")
    a = s.open(f"{site}/in")
    home = s.until(lambda: jars() and jars()[0], 12)
    s.until(lambda: kept(home), 5)
    check("a sign-in without an expiry is written down, and only that", kept(home) == {"sid": "secret"}, kept(home))
    check("in a file only you can read", home.stat().st_mode & 0o777 == 0o600, oct(home.stat().st_mode))
    s.js(a, "document.cookie = 'script=1'")
    check("one set by a script too", s.until(lambda: "script" in kept(home), 12), kept(home))
    s.ask("window", private=True)
    time.sleep(0.6)
    b = s.open(f"{site}/in?private", win=1)
    s.until(lambda: "/in?private" in seen, 5)
    time.sleep(3)
    check("a private window keeps none", seen["/in?private"] == "" and len(jars()) == 1, (seen, jars()))
    s.ask("shut", win=1)
    work = s.ask("addspace", name="Work")
    s.ask("space", name=work)
    s.key("Escape")
    c = s.open(f"{site}/in?work")
    check("a space with sign-ins of its own starts without", seen["/in?work"] == "", seen["/in?work"])
    s.js(c, "document.cookie = 'where=work'")
    s.until(lambda: len(jars()) == 2 and "where" in kept(jars()[1]), 12)
    own = jars()[-1]
    check("and keeps its own apart", "where" in kept(own) and "where" not in kept(home), (kept(own), kept(home)))
    s.ask("space", name="home")
    time.sleep(0.4)
    s.ask("select", tab=a)
    s.js(a, "document.cookie = 'late=1'")
    time.sleep(0.2)
    s.quit()
    check("one set just before quitting is kept", "late" in kept(home), kept(home))
    seen.clear()
    s.start()
    s.until(lambda: seen, 10)
    s.open(f"{site}/who")  # a restored page goes without SameSite=Strict ones: WebKit's way, in Python's Seek too
    sent = dict(x.split("=", 1) for x in seen["/who"].split("; ") if x)
    check("after a restart the first page is signed in", sent == {"sid": "secret", "script": "1", "late": "1", "lasts": "1"}, seen)
    t = s.tab().id
    s.loaded(t)
    r = s.js(t, "document.cookie")
    check("a cookie scripts couldn't read still can't be", "sid" not in r and "script" in r, r)
    s.ask("space", name=work)
    s.open(f"{site}/who?work")
    s.until(lambda: "/who?work" in seen, 5)
    check("each space has its own back", "where=work" in seen["/who?work"] and "late" not in seen["/who?work"], seen["/who?work"])
    s.ask("space", name="home")
    s.page("settings")
    s.text(s.one(type="GtkSearchEntry", of=s.one(css="plate")), "clear site data")
    time.sleep(0.5)
    s.press("Clear…" if s.says("Clear…") or s.find("Clear…") else "Clear")
    s.until(lambda: s.win().dialog, 3)
    if s.win().dialog:
        s.ask("answer", value="yes")
    check("clearing the site data takes the file", s.until(lambda: not home.exists(), 10), s.texts()[-12:])
    time.sleep(6)
    s.open(f"{site}/who?cleared")
    s.until(lambda: "/who?cleared" in seen, 5)
    check("and it stays away, the other space's stays", not home.exists() and seen["/who?cleared"] == "" and "where" in kept(own), (seen.get("/who?cleared"), kept(own)))
    s.set("restore_session", False)
    s.ask("space", name=work)
    s.js(s.open(f"{site}/who?last"), "document.cookie = 'more=1'")
    check("without last time's tabs nothing is kept", s.until(lambda: not own.exists(), 14))


# -- bookmarks ---------------------------------------------------------------------------------------------------------------

def titles(nodes):
    return [n.title for n in nodes]


@phase()
def marks(s):
    s.key("Escape")
    t = s.open(f"{BASE}/article.html")
    s.until(lambda: s.tab(t).title)
    s.ask("folder", name="News")

    def all_():
        said = s.ask("marks")
        return said if isinstance(said, list) else next(v for v in said.values() if isinstance(v, list))

    def into(name):
        return next(n for n in all_() if n.title == name).children

    # -- the card
    s.key("d", C | S)
    s.until(lambda: s.says("Bookmarked"), 3)
    card = s.one(css="plate-edit")
    entry = s.find(type="GtkEntry", of=card)
    check("Ctrl+Shift+D keeps the page and shows its card", s.says("Bookmarked") and entry[0].text == "The Quiet Article" and "The Quiet Article" in titles(all_()), all_())
    s.snap("80-card", s.one(css="plate-edit"))
    s.text(entry[0], "Quiet")
    s.ask("pick", id=s.one(type="GtkDropDown", of=card).id, value=1)
    s.press("Save")
    time.sleep(0.4)
    check("its name and folder are kept", titles(into("News")) == ["Quiet"] and not s.find(css="plate-edit"), all_())
    p2 = s.open(f"{BASE}/page2.html")
    s.until(lambda: s.tab(p2).title)
    s.key("d", C | S)
    time.sleep(0.4)
    check("the next page goes in the same folder", len(into("News")) == 2, all_())
    card = s.one(css="plate-edit")
    s.ask("pick", id=s.one(type="GtkDropDown", of=card).id, value=2)
    s.text(next(x for x in reversed(s.find(type="GtkEntry", of=card))), "Later")
    s.press("Save")
    time.sleep(0.4)
    check("or in a new one, made there", len(into("Later")) == 1 and len(into("News")) == 1, all_())
    s.key("d", C | S)
    s.until(lambda: s.says("In your bookmarks"), 3)
    check("a page that is kept shows its card", s.says("In your bookmarks"))
    s.press("Remove")
    time.sleep(0.4)
    check("Remove takes it out", into("Later") == [], all_())

    # -- the page: put in order by dragging
    news = next(n for n in all_() if n.title == "News")
    s.ask("folder", name="More", items=[[f"M{i}", f"https://m{i}.example/"] for i in range(3)])
    more = next(n for n in all_() if n.title == "More")
    for m in more.children:
        s.ask("markshift", what=m.id, into=news.id)
    check("moved to another folder", titles(into("News")) == ["Quiet", "M0", "M1", "M2"], all_())
    s.key("o", C | S)
    s.until(lambda: s.tab().native and s.says("M1"), 5)
    time.sleep(0.4)

    def takes(title, of=None):
        """The row on the page that says so, or what is around it: what a drop is let go on."""
        order = s.tree()
        x = next(x for x in order if x.text == title and x.shown and x.type == "GtkLabel" and x.box[0] > s.one(css="plate").box[0])
        while x:
            yield x
            x = order[x.up] if x.up is not None else None

    def let_go(what, title, low):
        node = next(n for f in all_() for n in [f, *(f.children or [])] if n.title == what)
        for x in takes(title):
            try:
                s.ask("drop", id=x.id, what=f"mark:{node.id}", x=5, y=x.box[3] * (0.9 if low else 0.1))
                time.sleep(0.3)
                return
            except RuntimeError:
                continue

    let_go("M2", "Quiet", False)
    first = titles(into("News"))
    let_go("M2", "M1", True)
    check("bookmarks are put in order", first == ["M2", "Quiet", "M0", "M1"] and titles(into("News")) == ["Quiet", "M0", "M1", "M2"], (first, titles(into("News"))))
    let_go("M0", "Later", False)
    check("and dropped in a folder", titles(into("Later")) == ["M0"] and titles(into("News")) == ["Quiet", "M1", "M2"], all_())
    s.snap("81-page")

    # -- a folder as a group
    n = len(s.tabs())
    s.press(s.find(tip="Open them all in a group")[0])
    time.sleep(0.6)
    got = [x for x in s.tabs() if x.group and x.group.name == "News"]
    check("a folder opens as a group, only its first page loaded", len(got) == 3 and len(s.tabs()) == n + 3 and s.win().active == got[0].id
          and all(x.asleep for x in got[1:]), got)
    s.ask("group", tab=got[0].id, name="close")
    time.sleep(0.4)

    # -- the bar
    s.key("b", C | S)
    s.ask("mark", title="Example", url=f"{BASE}/page2.html?bar")
    time.sleep(0.6)
    bar = s.one(css="marks-bar")

    def buttons():
        order = s.tree(s.one(css="marks-bar"))
        top = next(i for i, x in enumerate(order) if "Line" in x.type)
        return [x for x in order if x.up == top and x.shown]

    names_ = [(s.texts(b) or [""])[-1] for b in buttons()]
    page = s.tab().box or [0, 0, 0, 0]
    check("the bar shows the top level", s.state().settings.bookmarks_bar and names_[:4] == ["News", "Later", "More", "Example"] and bar.box[1] < 60, (names_, bar.box, page))
    s.snap("82-bar")
    s.ask("select", tab=t)
    count = len(s.tabs())
    s.press(buttons()[3])
    check("a click opens it here", s.loaded(t, "bar") and len(s.tabs()) == count, s.tab(t).url)
    news_button = buttons()[0]
    s.press(news_button)
    time.sleep(0.4)
    seen = s.texts(news_button)
    check("a folder drops its list", "Quiet" in seen and "Open All in a Group" in seen, seen)
    s.ask("popdown", id=news_button.id)
    for i in range(30):
        s.ask("mark", title=f"Number {i}", url=f"https://n{i}.example/")
    time.sleep(0.8)
    fit, more_ = len(buttons()) - 1, s.one(tip="More bookmarks")
    s.press(more_)
    time.sleep(0.5)
    listed = [x for x in s.texts(more_) if x.startswith("Number")]
    check("what doesn't fit is behind », and listed there", 4 < fit < 34 and len(listed) == 34 - fit, (fit, len(listed), listed[:3]))
    s.ask("popdown", id=more_.id)
    s.press(next(b for b in buttons() if s.texts(b)[-1:] == ["Example"]), button=3)
    time.sleep(0.4)
    seen = [x.text for x in s.tree() if x.shown and x.text]
    check("a right click has its menu", "Edit…" in seen and "Hide This Bar" in seen, seen[-12:])
    s.press("Hide This Bar")
    time.sleep(0.4)
    check("Hide This Bar puts it away", not s.find(css="marks-bar") and not s.state().settings.bookmarks_bar)

    # -- all tabs
    pages_ = [x.url for x in s.tabs() if x.url.startswith("http")]
    s.ask("bookmarkall")
    s.until(lambda: s.win().dialog, 3)
    time.sleep(0.4)
    s.text(s.find(type="AdwEntryRow")[-1] if s.find(type="AdwEntryRow") else s.find(type="GtkText")[-1], "Session")
    s.press("Save")
    time.sleep(0.5)
    check("all tabs are kept in a folder", [x.url for x in into("Session")] == pages_, into("Session"))
    s.ask("undialog")

    # -- groups by site
    a, b1, c1, d1 = (s.ask("lazy", url=u, title=u) for u in ("https://www.example.com/a", "https://two.test/", "https://mail.example.com/b", "https://three.test/"))
    s.ask("bysite")
    time.sleep(0.6)
    of = lambda x: s.tab(x).group and s.tab(x).group.name  # noqa: E731
    at = [x.id for x in s.tabs()]
    check("tabs are grouped by site", of(a) == of(c1) == "example.com" and of(b1) is None and of(d1) is None and at.index(c1) == at.index(a) + 1, [(x.url, x.group and x.group.name) for x in s.tabs()])
    e = s.ask("lazy", url="https://example.com/late", title="late")
    s.ask("bysite")
    check("a later one joins its site's group", s.tab(e).group and s.tab(e).group.id == s.tab(a).group.id)
    s.snap("84-by-site")
    s.ask("apart")
    check("and all come apart again", not any(x.group for x in s.tabs()))
    s.set("group_links", True)
    s.ask("select", tab=p2)
    link = s.ask("openfrom", tab=p2, url=f"{BASE}/article.html?link")
    check("a link opened behind its page is grouped with it", s.tab(link).group and s.tab(link).group.id == s.tab(p2).group.id and s.win().active == p2)


# -- the tabs on each side of the window ----------------------------------------------------------------------------------------

@phase()
def strip(s):
    s.key("Escape")
    tabs = [s.open(f"{BASE}/{'article' if i % 2 else 'page2'}.html?s{i}", select=i == 0, wait=i == 0) for i in range(6)]
    pin = s.open(f"{BASE}/article.html?pin", select=False, wait=False)
    s.ask("act", tab=pin, name="pin")
    s.ask("gather", tab=tabs[2], name="Trip", colour=2, more=[tabs[3]])
    time.sleep(0.6)

    def on(t):
        h, r = s.one(css="highlight").box, s.ask("tree", id=s.tab(t).row)[0].box
        return near(h, r, 5), (h, r)

    def column():
        return next(x for x in s.tree() if "column" in x.css and x.shown).box

    # As icons only: under each other, 52 wide, the page beside them.
    s.key("s", C)
    time.sleep(0.5)
    check("Ctrl+S leaves the icons", s.win().folded and column()[2] == 52 and not [x for x in s.find(css="title") if x.shown] and not s.win().out, column())
    check("the highlight is on the tab in front", on(s.win().active)[0], on(s.win().active)[1])
    s.key("s", C)
    time.sleep(0.5)
    check("and brings the titles back", not s.win().folded and column()[2] == 232 and [x for x in s.find(css="title") if x.shown], column())
    s.set("fold_to_icons", False)
    for side in ("top", "bottom", "right", "left"):
        s.set("sidebar_side", side)
        s.ask("select", tab=tabs[3])
        time.sleep(1)
        (W, H), c, card = s.win().size, column(), s.ask("tree", id=s.win().page_card)[0].box
        placed = {"left": c[0] == 0 and card[0] >= c[2], "right": abs(c[0] + c[2] - W) < 1 and card[0] + card[2] <= c[0],
                  "top": c[1] == 0 and c[3] < 60 and card[1] >= c[3] and c[2] == W,
                  "bottom": abs(c[1] + c[3] - H) < 1 and c[3] < 60 and card[1] + card[3] <= c[1]}[side]
        ok, said = on(tabs[3])
        check(f"{side}: placed, the highlight on the tab", placed and ok, (c, card, said))
        s.snap(f"7-strip-{side}")
        buttons = [x.box for x in s.tree() if x.type == "GtkWindowControls" and x.shown and x.box[2] > 20]
        check(f"{side}: the window's buttons are there", buttons and all(b[1] < 60 for b in buttons), buttons)
        s.ask("select", tab=tabs[5])
        time.sleep(0.8)
        ok, said = on(tabs[5])
        check(f"{side}: the highlight glides along", ok, said)
        s.key("Page_Up", C | S)
        time.sleep(0.8)
        ok, said = on(tabs[5])
        moved = [t.id for t in s.tabs()].index(tabs[5])
        check(f"{side}: a tab moved, the highlight with it", ok and moved < 6, (said, moved))
        s.key("Page_Down", C | S)
        time.sleep(0.5)
        s.ask("card", tab=tabs[5])
        check(f"{side}: the site card opens from the tab", s.until(lambda: s.win().card, 2))
        s.key("Escape")
        time.sleep(0.3)
        s.move(W / 2, H / 2)
        s.press(s.one(css="fold"))
        time.sleep(0.7)
        card = s.ask("tree", id=s.win().page_card)[0].box
        check(f"{side}: collapsed, the page has the window", s.win().folded and card[2] >= W - 20 and card[3] >= H - 60, card)
        across = side in ("top", "bottom")
        spot = lambda d: {"left": (d, 300), "right": (W - d, 300), "top": (300, d), "bottom": (300, H - d)}[side]  # noqa: E731, B023
        s.move(W / 2, H / 2)
        time.sleep(0.2)
        s.move(*spot(20 if across else 10))
        quick = s.win().out
        time.sleep(0.5)
        check(f"{side}: near the edge, it comes once the pointer stays", s.win().out, (quick, s.win().out))
        s.move(W / 2, H / 2)
        check(f"{side}: and it goes again", s.until(lambda: not s.win().out, 3))
        time.sleep(0.4)
        if across:
            s.move(*spot(118))
            time.sleep(0.2)
            s.move(*spot(100))
            time.sleep(0.3)
            check(f"{side}: a slow move that near leaves the page alone", not s.win().out)
            s.move(W / 2, H / 2)
        s.move(*spot(1))
        time.sleep(0.6)
        c = column()
        check(f"{side}: the edge brings it out", s.win().out and {"left": c[0] == 0, "right": abs(c[0] + c[2] - W) < 1, "top": c[1] == 0, "bottom": abs(c[1] + c[3] - H) < 1}[side], c)
        s.move(W / 2, H / 2)
        s.until(lambda: not s.win().out, 3)
        time.sleep(0.4)
        s.press(s.one(css="fold", shown=False))
        time.sleep(0.7)
        check(f"{side}: kept open again", not s.win().folded)

    s.set("sidebar_side", "top")
    more = [s.ask("lazy", url="", title=f"Tab {i}") for i in range(24)]
    time.sleep(0.8)
    s.ask("select", tab=more[-1])
    time.sleep(1)
    ok, said = on(more[-1])
    r = said[1]
    check("top: thirty tabs, the last one in sight", ok and s.win().pitch == 104 and r[0] >= 0 and r[0] + r[2] <= s.win().size[0], (s.win().pitch, said))
    s.snap("75-top-many")
    for t in more:
        s.ask("close", tab=t)
    time.sleep(1)
    check("top: room again as they close", s.win().pitch > 100, s.win().pitch)
    s.set("sidebar_side", "left")


# -- boards -----------------------------------------------------------------------------------------------------------------------

def png(wide, tall, colour):
    import zlib
    raw = b"".join(b"\0" + bytes(colour) * wide for _ in range(tall))
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", wide, tall, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")


@phase()
def boards(s):
    import base64
    s.key("Escape")
    t = s.open(f"{BASE}/article.html")
    s.until(lambda: s.tab(t).title)

    def all_():
        said = s.ask("boards")
        return said if isinstance(said, list) else next(v for v in said.values() if isinstance(v, list))

    s.key("e", C | S)
    s.until(lambda: s.tab().native, 5)
    time.sleep(0.4)
    bt = s.tab().id
    check("Ctrl+Shift+E opens the boards, empty, saying how", s.says("Ctrl+Shift+S") and s.tab().title == "Boards", s.texts())
    s.ask("select", tab=t)
    s.key("s", C | S)
    s.until(lambda: s.says("Save page to"), 3)
    card = s.one(css="save-to")
    check("Ctrl+Shift+S asks for a first board", s.says("Save page to", card))
    new, note = s.find(type="GtkEntry", of=card)
    s.text(note, "Nice type")
    s.text(new, "Shoes")
    s.press("Create")
    time.sleep(0.6)
    one = all_()[0]["items"][0]
    check("the page is on it, with its note", (one.kind, one.title, one.note) == ("link", "The Quiet Article", "Nice type"), one)
    s.key("s", C | S)
    s.until(lambda: s.find(css="save-row"), 3)
    s.press(s.one(css="save-row"))
    time.sleep(0.5)
    check("the same page isn't there twice", len(all_()[0]["items"]) == 1 and s.says("on Shoes already"), s.texts()[-4:])
    data = "data:image/png;base64," + base64.b64encode(png(600, 400, (0xCC, 0x55, 0x44))).decode()
    s.ask("board", tab=t, picture=data)
    s.until(lambda: s.find(css="save-row"), 3)
    s.press(s.one(css="save-row"))
    s.until(lambda: len(all_()[0]["items"]) == 2, 8)
    pic = all_()[0]["items"][0]
    check("a picture of a page, with where it came from", (pic.kind, pic.url, pic.w) == ("picture", s.tab(t).url, 480), pic)
    s.ask("select", tab=bt)
    time.sleep(0.6)
    check("a tile for the board", s.says("2 items"), s.texts())
    shoes = all_()[0]["id"]
    s.press(s.one(css="board-button"))
    s.until(lambda: s.tab(bt).url.endswith(shoes), 5)
    time.sleep(0.6)
    check("it opens in the same tab, by its name", s.tab(bt).title == "Shoes" and s.win().active == bt, s.tab(bt))
    entry = next(x for x in s.find(type="GtkEntry") if x.shown)

    def put(text):
        s.text(entry, text)
        s.ask("enter", id=s.one(type="GtkText", of=entry).id)
        time.sleep(0.3)
    put("Soles in cork, not rubber")
    put(f"{BASE}/video.html")
    s.until(lambda: all_()[0]["items"][0].title, 8)
    check("a note and a link typed on the board", [i.kind for i in all_()[0]["items"]] == ["link", "note", "picture", "link"], all_()[0]["items"][:2])
    video = s.ask("item", board=shoes, kind="video", url="https://www.youtube.com/watch?v=aaaaaaaaaaa", title="A made-up film")
    folder = Path(tempfile.mkdtemp(prefix="seek-pics-"))
    for i in range(40):
        (folder / f"P{i}.png").write_bytes(png(300, 200 + i * 9, (0x22 + i * 5, 0x44, 0x66)))
        s.ask("boardfile", tab=bt, path=str(folder / f"P{i}.png"))
    s.until(lambda: len(all_()[0]["items"]) == 45, 20)
    time.sleep(2)
    shapes = lambda: [x for x in s.tree() if x.type.endswith("Shape")]  # noqa: E731
    lit = lambda: [x.painted for x in shapes()]  # noqa: E731
    seen = lit()
    check("only the pictures in sight are in memory", len(seen) == 41 and 0 < seen.count(True) < 30, (seen.count(True), len(seen)))
    boxes = [x.box for x in s.find(css="board-pin", shown=False)]
    hits = [(x, y) for i, x in enumerate(boxes) for y in boxes[i + 1:]
            if x[0] < y[0] + y[2] - 1 and y[0] < x[0] + x[2] - 1 and x[1] < y[1] + y[3] - 1 and y[1] < x[1] + x[3] - 1]
    check("no card lies over another", len(boxes) == 45 and not hits and len({round(x[0]) for x in boxes}) >= 2, (len(boxes), len(hits)))
    scroller = next(x for x in s.tree() if x.type == "GtkScrolledWindow" and x.shown and any("board-pin" in y.css for y in s.tree(x)))
    s.ask("scroll", id=scroller.id, to=1e9)
    time.sleep(2)
    after = lit()
    check("and they change with scrolling", not after[next(i for i, x in enumerate(seen) if x)] and after[-1], (seen, after))
    s.text(next(x for x in s.find(type="GtkSearchEntry") if x.shown), "cork")
    check("finding on the board", s.until(lambda: len(s.find(css="board-pin", shown=False)) == 1 and s.says("Soles in cork"), 5))
    s.press(s.one(css="board-button"))
    s.until(lambda: s.find(css="board-note-edit"), 3)
    s.text(s.one(type="GtkTextView", of=s.one(css="board-note-edit")), "Soles in cork")
    s.press("Save")
    time.sleep(0.6)
    check("a note is edited in place", "Soles in cork" in s.texts() and any(i.note == "Soles in cork" for i in all_()[0]["items"]), s.texts())
    s.text(next(x for x in s.find(type="GtkSearchEntry") if x.shown), "")
    pics = [i for i in all_()[0]["items"] if i.kind == "picture" and i.id != pic.id]
    for i in pics[:34]:
        s.ask("itemout", item=i.id)
    s.ask("itemurl", item=video, url=f"{BASE}/video.html?2")
    time.sleep(1)
    s.ask("scroll", id=scroller.id, to=0)
    time.sleep(0.5)
    s.snap("95-board")
    n = len(s.tabs())
    order = s.tree()
    play = next(i for i, x in enumerate(order) if x.text == "A made-up film")
    x = order[play]
    while "board-button" not in x.css:
        x = order[x.up]
    s.press(x)
    check("a video plays over the board", s.until(lambda: s.win().peek and not s.win().peek.asleep, 8) and len(s.tabs()) == n and s.win().active == bt)
    s.key("Escape")
    s.until(lambda: not s.win().peek, 3)
    s.ask("menu", id=s.one(css="board-more", shown=False).id)
    time.sleep(0.4)
    said = [x.text for x in s.tree() if x.shown and x.text]
    check("a card's own menu", "Edit…" in said and "Remove" in said, said[-14:])
    s.ask("popdown", id=s.one(css="board-more", shown=False).id)
    other = s.ask("newboard", name="Lamps")
    s.ask("itemto", item=video, board=other)
    s.ask("itemto", item=pic.id, board=other)
    s.press(s.one(tip="All boards"))
    s.until(lambda: s.tab(bt).title == "Boards", 5)
    time.sleep(0.6)
    s.snap("96-boards")
    lamps = next(b for b in all_() if b.title == "Lamps")
    check("moved to another board", len(lamps["items"]) == 2 and s.says("Lamps") and s.says("Shoes"), s.texts())
    folders_ = [x for x in s.tree() if x.type.endswith("Folder")]
    check("two folders, in Seek's grey", len(folders_) == 2 and all(b.skin == ["", ""] for b in all_()), [x.css for x in folders_])
    s.press(s.find(css="board-button")[0], button=3)
    time.sleep(0.5)
    blue = next((x for x in s.tree() if x.tip == "Blue"), None)
    dots = next((x for x in s.tree() if (x.tip or "") == "Dots"), None)
    check("a right click has the skins", blue and dots, [x.tip for x in s.tree() if x.tip][-30:])
    if blue and dots:
        s.press(blue)
        time.sleep(0.3)
        dots = next((x for x in s.tree() if (x.tip or "") == "Dots"), dots)
        s.press(dots)
        time.sleep(0.5)
        worn = next((b for b in all_() if any(b.skin)), None)
        check("a skin chosen, and worn", worn and worn.skin == ["blue", "dots"] and s.find(css="on-colour"), worn)
    s.set("glass", True)
    for theme in ("light", "dark"):
        s.set("theme", theme)
        time.sleep(0.5)
        s.snap(f"96-boards-glass-{theme}")
    s.set("theme", "system")
    s.set("glass", False)
    s.ask("select", tab=t)
    s.key("s", C | S)
    s.until(lambda: s.find(css="save-row"), 3)
    said = s.texts(s.one(css="save-to"))
    check("the board used last is offered first", said.index("Lamps") < said.index("Shoes"), said)
    s.key("Escape")
    time.sleep(0.3)
    files = {f.name for f in Path(s.data, "boards").iterdir()}
    kept = {i.pic for b in all_() for i in b["items"] if i.pic}
    check("no picture is left behind", files == kept | {k + ".small" for k in kept}, (len(files), len(kept)))
    was = all_()
    s.quit()
    s.start()
    check("it is all there after a restart", all_() == was)


# -- downloads in a folder of their site's, or their kind's ------------------------------------------------------------------------

@phase(files=lambda: {"config/settings.json": {"seen_version": "0.4.0", "downloads_folder": tempfile.mkdtemp(prefix="seek-down-")}})
def folders(s):
    s.key("Escape")
    home, code = Path(s.state().settings.downloads_folder), Path(tempfile.mkdtemp(prefix="seek-code-"))
    t = s.open(f"http://localhost:{PORT}/article.html")  # the page's site; the files are on 127.0.0.1

    def get(link=False):
        s.js(t, f"const a = document.createElement('a'); a.href = '{BASE}/files.zip'; a.target = '_blank'; document.body.append(a); a.click(); 1" if link
             else f"location.href = '{BASE}/files.zip'; 1")

    get()
    check("nothing chosen: in Downloads", s.until((home / "files.zip").exists, 10))
    s.set("downloads_by_kind", True)
    time.sleep(0.4)
    get()
    check("sorted by type", s.until((home / "Archives/files.zip").exists, 10), list(home.rglob("*")))
    s.set("downloads_sites", {"localhost": str(code)})
    time.sleep(0.4)
    get()
    check("the page's site has a folder, wherever the file is", s.until((code / "files.zip").exists, 10), list(code.iterdir()))
    n = len(s.tabs())
    time.sleep(0.4)
    get(link=True)
    check("so has a link that opens a tab", s.until((code / "files (2).zip").exists, 10), list(code.iterdir()))
    time.sleep(0.6)
    check("and leaves no empty tab", len(s.tabs()) == n and s.win().active == t, s.tabs())
    (code / "files (2).zip").unlink()
    s.page("downloads")
    s.press(s.find(tip="Download Again")[0] if s.find(tip="Download Again") else "Download Again")
    check("downloaded again, it goes to the same folder", s.until((code / "files (2).zip").exists, 10), list(code.iterdir()))
    s.ask("select", tab=t)
    s.ask("card", tab=t)
    s.until(lambda: s.win().card, 3)
    short = str(code)
    row = s.one(css="card-folder")
    check("the site card says where", s.says(short, row), s.texts(row))
    s.key("Escape")
    time.sleep(0.3)
    shutil.rmtree(code)
    (home / "Archives/files.zip").unlink()
    get()
    check("a folder that is gone isn't made anew", s.until((home / "Archives/files.zip").exists, 10) and not code.exists(), list(home.rglob("*")))
    s.page("settings")
    s.text(s.one(type="GtkSearchEntry", of=s.one(css="plate")), "folder")
    time.sleep(0.5)
    seen = s.texts()
    check("settings has both", "Sort them by type" in seen and "Folders for sites" in seen, seen)
    s.snap("99-folder-settings")
    s.press("Manage…" if s.says("Manage…") or s.find("Manage…") else "Folders for sites")
    s.until(lambda: s.win().dialog, 3)
    check("and the dialog", s.says("localhost") and s.says(short), s.texts()[-8:])
    s.press(s.one(tip="Save downloads from localhost as usual"))
    check("a site's folder is let go there", s.until(lambda: not s.state().settings.downloads_sites, 3), s.state().settings.downloads_sites)
    s.ask("undialog")


# -- the frosted look -----------------------------------------------------------------------------------------------------------------

@phase()
def glass(s):
    s.key("Escape")
    s.open(f"{BASE}/article.html")
    before, file = s.ask("memory").seek, next(iter(Path(s.profile).rglob("glass.json")), None)
    check("off, nothing of it is made", file is None)
    s.set("glass", True)
    check("on, it is drawn and kept for next time", s.until(lambda: next(iter(Path(s.profile).rglob("glass.json")), None), 5))
    time.sleep(0.5)
    grew = s.ask("memory").seek - before
    check("it costs next to nothing", grew < 12, f"{grew:.1f} MB")
    for theme in ("light", "dark"):
        s.set("theme", theme)
        for strength in (30, 100):
            s.set("glass_strength", strength)
            time.sleep(0.5)
            s.snap(f"93-glass-{theme}-{strength}")
        s.key("t", C)
        time.sleep(0.5)
        s.snap(f"93-glass-{theme}-field")
        s.key("Escape")
    s.set("theme", "system")
    s.set("glass", False)
    time.sleep(0.4)
    s.snap("93-glass-off")


# -- what the lists hide on every site ------------------------------------------------------------------------------------------------------

PLACED = ["div:nth-of-type(2)"]


@phase(files=lambda: {"data/hidden.json": {"old.localhost": PLACED, "new.localhost": ["body > div:nth-of-type(2)"]}}, lists=True)
def hides(s):
    s.key("Escape")
    s.until(lambda: s.state().shield.startswith("On"), 240)

    def page(host, path="hides/index.html"):
        t = s.open(f"http://{host}.localhost:{PORT}/{path}")
        s.until(lambda: s.js(t, "document.readyState") == "complete", 8)
        return t

    t = page("shop")
    s.until(lambda: s.js(t, "!!window.done"), 5)
    got = s.js(t, "atOnce")
    check("an ad is hidden before the page is drawn", got.first == got.added == "none", got)
    check("and nothing else is", got.plain == got.inside == got.turned == "block", got)
    got = s.until(lambda: (g := s.js(t, "shown()")).turned == "none" and g, 3) or s.js(t, "shown()")
    check("one that gets its class later too, and a page's own sheets don't bring them back", got.turned == got.first == got.added == "none", got)
    check("the page can't see who did it", s.js(t, "typeof look") == "undefined")
    s.ask("blocking", host="shop.localhost", on=False)
    t = page("shop")
    check("not where blocking is off", s.js(t, "shown()").first == "block")
    t = page("outer", "scripts/frames.html")
    check("a page with frames comes whole", s.js(t, "frames.length") > 0)

    second = "getComputedStyle(document.querySelectorAll('div')[1]).display"
    for host, path, shows in [("new", "place.html", "none"), ("old", "place.html", "block"), ("old", "search/", "none")]:
        check(f"what was hidden by its place is {shows} in {path}", s.js(page(host, path), second) == shows)


# -- the filter lists' scripts ----------------------------------------------------------------------------------------------------------

@phase(lists=True)
def scripts(s):
    s.key("Escape")
    here = Path(__file__).parent
    made = Path(s.profile, "made")
    made.mkdir()
    shutil.copy(here / "site/scripts/list.txt", made / "ublock-test.txt")
    subprocess.run([here.parent / "adblock-compiler/target/release/seek-adblock", made, made / "ublock-test.txt"], check=True, capture_output=True)
    shutil.copy(made / "pages/pages.bin", Path(s.data, "adblock/pages/pages.bin"))

    def got(host, page="page", ready="got.done"):
        t = s.open(f"http://{host}.localhost:{PORT}/scripts/{page}.html")
        s.until(lambda: s.js(t, f"!!(window.got && {ready})"), 8)
        return s.js(t, "got") or Bag()

    native = "function {}() {{\n    [native code]\n}}"
    plain = {
        "set": [True, 5, False], "aopr": 1, "aopw": 1, "aost": 2, "aost other": 3, "nowoif": "open",
        "native": [native.format("setTimeout"), native.format("eval"), "fetch"], "tooFar": "undefined",
        "eval": [2, 2], "json": '{"player":{"ads":[1],"id":2},"list":[{"isAd":1},{"id":3}]}',
        "acs": "ran", "acs other": "ran", "rmnt": "ran", "rpnt": 30,
        "fetch": '{"ads": 1, "title": "real"}', "fetch pruned": '{"ads": 1, "title": "real"}',
        "xhr": [200, '{"ads": 1, "title": "real"}'], "xhr pruned": [200, '{"ads": 1, "title": "real"}'],
        "click": ["popUnder", "menu"], "onclick": 1, "popup": False, "body": "no-scroll wide"}
    changed = {
        "set": [False, 5, True], "aopr": "stopped", "aopw": "stopped", "aost": "stopped",
        "popup": True, "eval": [None, 2], "json": '{"player":{"id":2},"list":[{"id":3}]}',
        "acs": None, "rmnt": None, "rpnt": 0, "fetch": "", "fetch pruned": '{"title":"real"}',
        "xhr": [200, "{}"], "xhr pruned": [200, '{"title":"real"}'],
        "click": ["menu"], "onclick": 0, "body": "wide", "timers": ["goodEvery", "goodTimer", "waited"]}
    found = got("shop")
    wrong = {k: found.get(k) for k, v in {**plain, **changed}.items() if found.get(k) != v}
    check("on the site they are for, every script does its work", not wrong, wrong)
    found = got("other")
    wrong = {k: found.get(k) for k, v in plain.items() if found.get(k) != v}
    check("another site is left alone", found and not wrong, wrong)
    found = got("outer", "frames", "got && got.frame && got.other && got.srcdoc")
    check("a frame gets its own site's", found.get("frame") == ["boolean", "boolean"] and found.get("other") == ["undefined", "boolean"], found)
    check("one written by the page gets the page's", found.get("srcdoc") == ["undefined", "boolean"], found)
    s.ask("blocking", host="shop.localhost", on=False)
    time.sleep(0.4)
    found = got("shop")
    check("not where blocking is off", found.get("set") == plain["set"] and found.get("rmnt") == "ran", found.get("set"))
    s.ask("blocking", host="shop.localhost", on=True)
    s.set("block_ads", False)
    time.sleep(0.4)
    check("nor with the blocker off", got("shop").get("set") == plain["set"])
    s.set("block_ads", True)
    time.sleep(0.4)
    check("and on again", got("shop").get("set") == changed["set"])


# -- what each tab holds ------------------------------------------------------------------------------------------------------------------

@phase()
def weigh(s):
    s.key("Escape")
    tabs = [s.open(f"{BASE}/article.html?{n}") for n in (0, 60, 200)]
    for t, n in zip(tabs, (0, 60, 200)):
        s.js(t, f"window.held = new Uint8Array({n} << 20).fill(7); 0")
    time.sleep(1.5)
    title = lambda t: s.texts(s.tab(t).row)[1]  # noqa: E731
    heavy = tabs[2]
    row = s.ask("tree", id=s.tab(heavy).row)[0]
    s.move(row.box[0] + 60, row.box[1] + row.box[3] / 2)
    ok = s.until(lambda: any(x.endswith(" MB") for x in s.texts(s.tab(heavy).row)), 5)
    check("resting on a tab shows what it holds", ok and 200 < int(next(x for x in s.texts(s.tab(heavy).row) if x.endswith(" MB")).split()[0]) < 420, s.texts(s.tab(heavy).row))
    s.snap("98-tab")
    s.move(700, 500)
    check("leaving brings the title back", s.until(lambda: title(heavy) == "The Quiet Article", 3), s.texts(s.tab(heavy).row))
    s.set("tab_memory", False)
    s.move(row.box[0] + 60, row.box[1] + row.box[3] / 2)
    time.sleep(1.8)
    check("not with the setting off", title(heavy) == "The Quiet Article")
    s.move(700, 500)
    s.set("tab_memory", True)
    s.ask("window", private=True)
    time.sleep(0.5)
    s.open(f"{BASE}/video.html", win=1)
    m = s.page("memory")

    def figures():
        """What the page lists: (name, figure) in its order."""
        out, order = [], s.tree(s.one(css="plate"))
        for f in [x for x in order if "memory-figure" in x.css and x.shown]:
            x = f
            while x and not [y for y in s.tree(x) if "plate-title" in y.css]:
                x = order[x.up] if x.up is not None else None
            out.append((s.texts(x)[0] if x else "", f.text))
        return out

    def rows_():
        return [r for r in s.find(tip="Go to this tab")]

    s.until(lambda: len(rows_()) == 4 and all(f[1] for f in figures()), 8)
    got = [int(f[1].split()[0]) for f in figures()]
    check("the page lists them, heaviest first", len(got) == 4 and got == sorted(got, reverse=True) and got[0] > 200, figures())
    s.js(tabs[0], "window.held = new Uint8Array(420 << 20).fill(7); 0")
    check("one that grows goes up", s.until(lambda: any(x.endswith("?0") for x in s.texts(rows_()[0])), 10), s.texts(rows_()[0]))
    said = s.texts(s.one(css="plate"))
    check("a private tab isn't named", "A private tab" in said and not any("Video" in x or "video.html" in x for x in said), said)
    s.snap("98-memory")
    op = s.open(f"{BASE}/opener.html?to=page2.html&weigh")
    s.js(op, "document.getElementById('link').click(); 1")
    s.until(lambda: len(s.tabs()) == 6, 5)
    s.ask("select", tab=m.id)
    check("a popup shares its opener's", s.until(lambda: any(f[1] == "shared" for f in figures()), 9), figures())
    moon = lambda t: next(x for r in rows_() if any(f"?{t}" in w for w in s.texts(r)) for x in s.find(tip="Put to sleep") if abs(x.box[1] + x.box[3] / 2 - r.box[1] - r.box[3] / 2) < 8)  # noqa: E731
    s.press(moon(200))
    check("put to sleep from there", s.until(lambda: s.tab(heavy).asleep and s.says("1 tab asleep"), 8), s.texts(s.one(css="plate"))[:4])
    x = next(x for r in rows_() if any("?60" in w for w in s.texts(r)) for x in s.find(tip="Close this tab") if abs(x.box[1] + x.box[3] / 2 - r.box[1] - r.box[3] / 2) < 8)
    s.press(x)
    check("and closed", s.until(lambda: not s.tab(tabs[1]), 8))
    s.press(next(r for r in rows_() if any(w.endswith("?0") for w in s.texts(r))))
    check("a click goes to it", s.until(lambda: s.win().active == tabs[0], 3))


# -- small touches ------------------------------------------------------------------------------------------------------------------------------

@phase()
def touches(s):
    s.key("Escape")
    a = s.open(f"{BASE}/article.html?cover")
    s.loaded(a, "cover")
    time.sleep(0.5)  # drawn once: a page never shown has no picture
    b = s.open(f"{BASE}/page2.html")
    time.sleep(1)
    covers = lambda: list(Path(s.profile, "cache/covers").glob("*.jpg"))  # noqa: E731
    s.ask("sleep", tab=a)
    check("a tab is pictured as it falls asleep", s.until(covers, 5) and s.tab(a).asleep)
    s.ask("select", tab=a)
    shown = s.win().covered
    s.loaded(a, "cover")
    check("the picture covers it as it wakes, then goes", shown and s.until(lambda: not s.win().covered and not covers(), 4), (shown, s.win().covered, covers()))
    s.ask("select", tab=b)
    s.ask("sleep", tab=a)
    s.ask("select", tab=a)
    s.ask("select", tab=b)
    check("it never covers another tab", not s.win().covered)

    card = s.ask("tree", id=s.win().page_card)[0].box
    s.ask("link", url="https://example.com/somewhere")
    time.sleep(0.3)
    says = lambda: [x for x in s.tree(s.win().page_card) if x.shown and x.text == "example.com/somewhere"]  # noqa: E731
    at = s.ask("tree", id=says()[0].id)[0].box
    s.move(at[0] + 5, at[1] + 5)
    time.sleep(0.4)
    moved = s.ask("tree", id=says()[0].id)[0].box if says() else None
    check("the link's address steps aside", moved is None or moved[0] > at[0] + at[2], (at, moved, card))
    s.move(700, 300)
    s.ask("link", url="https://example.com/somewhere")
    s.ask("link")
    still = bool(says())
    time.sleep(0.5)
    check("and goes a moment after", still and not says())
    s.ask("link", url="https://example.com/somewhere")
    s.ask("select", tab=a)
    check("another tab in front takes it away at once", not says())
    s.ask("offer", text="Downloaded film.webm")
    toast = s.ask("tree", id=s.win().toast)
    s.press(next(x for x in toast if x.text == "Open" and x.type == "GtkButton"))
    check("a notice can be acted on, and goes", not s.ask("tree", id=s.win().toast)[0].shown)
    s.ask("window")
    time.sleep(0.5)
    check("a new window is as big as this one", s.win(1).size == s.win().size, (s.win(1).size, s.win().size))
    s.ask("shut", win=1)
    s.ask("present")
    s.ask("folder", name="Undo", items=[[x, f"https://{x}.example/"] for x in ("one", "two", "three")])
    into = lambda: next(n for n in (s.ask("marks") if isinstance(s.ask("marks"), list) else next(v for v in s.ask("marks").values() if isinstance(v, list))) if n.title == "Undo").children  # noqa: E731
    s.ask("letgomark", what=into()[1].id)
    gone = titles(into())
    s.press("Undo")
    check("a bookmark let go comes back where it was", gone == ["one", "three"] and titles(into()) == ["one", "two", "three"], titles(into()))
    s.ask("present")
    s.ask("restart", title="The camera is switched on")
    s.until(lambda: s.says("The camera is switched on"), 3)
    check("a switch that needs a new start offers it", s.says("The camera is switched on") and s._button("Restart Now", 0) and s._button("Later", 0))
    s.ask("answer", value="no")
    time.sleep(0.4)
    s.ask("clean", url="https://example.com/a?id=3&utm_source=x&fbclid=y")
    check("a clean link is copied", s.ask("clip").text == "https://example.com/a?id=3", s.ask("clip"))
    s.ask("news")
    time.sleep(0.5)
    check("this version has its news", s.says("What's new in Seek") and len(s.texts(s.one(css="news"))) > 4, s.texts()[-6:])
    s.ask("undialog")
    s.ask("restart", title="Again")
    time.sleep(0.3)
    before = [t.url for t in s.tabs()]
    with contextlib.suppress(RuntimeError, OSError):
        s.ask("answer", value="yes")
    time.sleep(2)
    s.meet()  # in the same process
    check("Restart Now starts it again, with its tabs", [t.url for t in s.tabs()] == before and s.app.poll() is None, s.tabs())


# -- dark pages ----------------------------------------------------------------------------------------------------------------------------------------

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


@phase()
def dark(s):
    s.key("Escape")
    s.set("theme", "dark")
    at = lambda name: f"http://{name}.localhost:{PORT}/dusk/{name}.html"  # noqa: E731
    ask = lambda t, what: s.js(t, f"(() => {{ {DUSK_EYES} return {what}; }})()", world="seek")  # noqa: E731
    light = s.open(at("light"))
    time.sleep(0.5)
    check("off, a page gets nothing", not s.tab(light).darkened and ask(light, "typeof window.__seekDusk") == "undefined")
    s.set("darken_pages", True)
    s.until(lambda: s.tab(light).darkened, 5)
    time.sleep(1.5)
    looks = "({" + ",".join(f"{json.dumps(k)}: (() => {{ try {{ return {v}; }} catch (e) {{ return String(e); }} }})()" for k, v in DUSK_LOOKS.items()) + "})"
    said = ask(light, looks)
    wrong = {k: said.get(k) for k in DUSK_LOOKS if said.get(k) is not True}
    check("darkened: " + ", ".join(DUSK_LOOKS), not wrong, wrong)
    s.snap("60-dark-light-page")
    dark_ = s.open(at("dark"))
    s.until(lambda: s.tab(dark_).itself is not None, 10)
    check("a dark page is left alone", s.tab(dark_).itself and not s.tab(dark_).darkened)
    answers = s.open(at("answers"))
    s.until(lambda: s.tab(answers).itself is not None, 10)
    check("so is one that goes dark when asked", s.tab(answers).itself and not s.tab(answers).darkened)
    claims = s.open(at("claims"))
    check("one that only says it does is darkened", s.until(lambda: s.tab(claims).darkened, 10))
    huge = s.open(at("huge"))
    s.until(lambda: s.tab(huge).darkened, 10)
    time.sleep(1.5)
    said = ask(huge, "[window.__seekDusk.state().mode, getComputedStyle(document.documentElement).filter]")
    check("too many styles: the filter does it", said[0] == "filter" and "invert" in said[1], said)
    s.ask("select", tab=light)
    s.ask("dusk", tab=light)
    s.until(lambda: not s.tab(light).darkened, 5)
    ground = lambda t: ask(t, "lum('body','backgroundColor')")  # noqa: E731
    check("a site switched off is as it was made", s.until(lambda: ground(light) > 0.9, 3) and s.state().settings.darken_sites == {"light.localhost": False}, s.state().settings.darken_sites)
    s.ask("reload", tab=light)
    time.sleep(0.3)
    s.loaded(light)
    time.sleep(0.4)
    check("and stays so", not s.tab(light).darkened)
    s.key("i", C)
    s.until(lambda: s.win().card, 3)
    switch = next((x for x in s.tree(s.one(css="card-dusk")) if x.type == "GtkSwitch"), None) if s.find(css="card-dusk") else None
    check("the site card has the switch", switch and not switch.on, [x.css for x in s.tree() if any("card" in c for c in x.css)][:30])
    if switch:
        s.press(switch)
    s.key("Escape")
    check("switched back, nothing is kept", s.until(lambda: s.tab(light).darkened, 5) and s.state().settings.darken_sites == {}, s.state().settings.darken_sites)
    check("what a site measured isn't written down", "claims" not in json.dumps(s.state().settings))
    s.ask("window", private=True)
    time.sleep(0.5)
    t = s.open(at("light").replace("light.localhost", "shy.localhost"), win=1)
    s.until(lambda: s.tab(t).darkened, 10)
    s.ask("dusk", tab=t)
    s.until(lambda: not s.tab(t).darkened, 5)
    check("a private window keeps nothing", not s.tab(t).darkened and s.state().settings.darken_sites == {}, s.state().settings.darken_sites)
    s.ask("shut", win=1)
    article = s.open(f"{BASE}/article.html")
    s.until(lambda: s.tab(article).darkened, 10)
    s.key("r", C | S)
    s.until(lambda: s.tab(article).reading, 5)
    time.sleep(0.5)
    said = ask(article, "[lum('body','backgroundColor'), getComputedStyle(document.documentElement).filter]")
    check("reading mode keeps its own dark look", said[0] < 0.05 and said[1] == "none", said)
    s.set("theme", "light")
    s.until(lambda: not s.tab(claims).darkened, 5)
    check("Seek turned light: so are the pages", s.until(lambda: ground(claims) > 0.9, 3))


# -- passwords: made-up accounts, in a keyring of the test's own ----------------------------------------------------------------------------------------

def brave_with_passwords():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    def wrapped(text):  # as Brave keeps one where there is no keyring
        pad = 16 - len(text) % 16
        key = PBKDF2HMAC(hashes.SHA1(), 16, b"saltysalt", 1).derive(b"peanuts")
        e = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).encryptor()
        return b"v10" + e.update(text.encode() + bytes([pad]) * pad) + e.finalize()

    env = fake_brave()
    db = sqlite3.connect(Path(env["HOME"], ".config/BraveSoftware/Brave-Browser/Default/Login Data"))
    db.execute("CREATE TABLE logins(origin_url, username_value, password_value, blacklisted_by_user, date_created)")
    db.executemany("INSERT INTO logins VALUES(?,?,?,0,0)", [("https://brave.example/", "b", wrapped("from Brave")),
                                                            ("https://bad.example/", "b", b"v10short")])
    db.commit()
    db.close()
    return env


@phase(env=brave_with_passwords)
def passwords(s):
    s.key("Escape")
    at = lambda name, page="": f"http://{name}.localhost:{PORT}/signin/{page}"  # noqa: E731
    do = lambda t, script: s.js(t, f"(() => {{ {script} }})() ?? null")  # noqa: E731
    typed = lambda box, text: (f"var b = document.getElementById('{box}'); b.focus(); b.value = {json.dumps(text)};"  # noqa: E731
                               "b.dispatchEvent(new Event('input', {bubbles: true}));")
    offer = lambda: s.texts(s.one(css="save-offer")) if s.find(css="save-offer") else []  # noqa: E731
    hung = lambda: s.find(css="accounts")  # noqa: E731
    listed = lambda: s.texts(hung()[0]) if hung() else []  # noqa: E731
    kept = lambda: s.ask("accounts")  # noqa: E731

    def to(t, url, part):
        s.ask("load", tab=t, url=url)
        s.loaded(t, part)
        s.ask("grab", tab=t)
        time.sleep(0.4)

    # Signing in, and the offer.
    t = s.open(at("shop"))
    s.ask("grab", tab=t)
    time.sleep(0.3)
    check("the page can't see the script", do(t, "return [typeof window.__seekForms, typeof window.__seekToken]") == ["undefined", "undefined"])
    do(t, typed("u", "me@made.up") + typed("p", "s3cret one"))
    check("no list with nothing kept", not hung())
    do(t, "document.getElementById('go').click()")
    check("a sign-in that took is offered", (s.until(offer, 10) or [])[:2] == ["Save the password for shop.localhost?", "me@made.up"], offer())
    time.sleep(0.3)
    s.snap("40-save-offer")
    s.press("Save")
    check("and kept", s.until(lambda: kept() == [["shop.localhost", "me@made.up", "s3cret one"]], 5) and not offer(), kept())

    # Coming back.
    to(t, at("shop"), "signin/")
    check("nothing is filled by itself", do(t, "return document.getElementById('p').value + document.getElementById('u').value") == "")
    do(t, "document.getElementById('u').focus()")
    check("the account hangs from the box", s.until(lambda: "me@made.up" in listed(), 5), listed())
    time.sleep(0.7)
    s.snap("41-accounts", hung()[0]) if hung() else None
    s.key("Down")
    s.key("Return")
    check("picked, it fills both", s.until(lambda: do(t, "return [document.getElementById('u').value, document.getElementById('p').value]") == ["me@made.up", "s3cret one"], 3) and not hung())
    do(t, "document.getElementById('go').click()")
    s.loaded(t, "in.html")
    time.sleep(2.4)
    check("a known one isn't offered again", not offer(), offer())

    # A changed one; then never.
    to(t, at("shop"), "signin/")
    do(t, typed("u", "me@made.up") + typed("p", "s3cret two") + "document.getElementById('go').click()")
    check("a changed one is an update", (s.until(offer, 10) or [""])[0] == "Update the password for shop.localhost?", offer())
    s.press("Update")
    check("which replaces the old", s.until(lambda: kept() == [["shop.localhost", "me@made.up", "s3cret two"]], 5), kept())
    to(t, at("shop"), "signin/")
    do(t, typed("u", "other") + typed("p", "x1") + "document.getElementById('go').click()")
    s.until(offer, 10)
    s.press("Never for This Site")
    check("never for this site", s.until(lambda: s.state().settings.passwords_never == ["shop.localhost"], 3) and len(kept()) == 1)

    # In two steps, with no page loaded: refused, then not.
    to(t, at("bank", "steps.html?bad"), "?bad")
    do(t, typed("u", "me@bank.made.up") + "document.getElementById('go').click()")
    time.sleep(0.4)
    do(t, typed("p", "wrong") + "document.getElementById('go2').click()")
    time.sleep(3.5)
    check("a refused one isn't offered", not offer(), offer())
    to(t, at("bank", "steps.html"), "steps.html")
    do(t, typed("u", "me@bank.made.up") + "document.getElementById('go').click()")
    time.sleep(0.4)
    do(t, typed("p", "right") + "document.getElementById('go2').click()")
    check("two steps are one account", "me@bank.made.up" in (s.until(offer, 8) or []), offer())
    s.press("Save")
    time.sleep(0.4)
    to(t, at("bank", "steps.html"), "steps.html")
    do(t, "document.getElementById('u').focus()")
    s.until(hung, 5)
    time.sleep(0.7)
    s.press(s.find(css="menu-item", of=hung()[0])[0])
    check("the first step takes the name alone", s.until(lambda: do(t, "return document.getElementById('u').value") == "me@bank.made.up", 3))

    # Where there is nothing to offer; and a new account: a password made here.
    to(t, at("bank", "signup.html"), "signup")
    do(t, "document.getElementById('q').focus()")
    time.sleep(0.6)
    check("nothing hangs from a search box", not hung())
    do(t, "document.getElementById('p').focus()")
    s.until(hung, 5)
    check("a new account is offered a password, and no old one", "Use a strong password" in listed() and len(s.find(css="menu-item", of=hung()[0])) == 1, listed())
    time.sleep(0.7)
    s.press(s.find(css="menu-item", of=hung()[0])[0])
    time.sleep(0.5)
    got = do(t, "return [...document.querySelectorAll('input[type=password]')].map(b => b.value)")
    check("it goes in both boxes", len(got[0]) == 20 and got[0] == got[1], [len(x) for x in got])
    before = len(kept())
    do(t, "document.getElementById('eye').click()")
    s.until(lambda: len(kept()) == before + 1, 5)
    do(t, typed("u", "new@made.up") + "document.getElementById('go').click()")
    s.until(lambda: any(r[1] == "new@made.up" for r in kept()), 5)
    new = [r for r in kept() if r[1] == "new@made.up"]
    check("kept as it goes out, once, under its name", len(new) == 1 and len(kept()) == before + 1 and new[0][2] == got[0], [r[:2] for r in kept()])
    time.sleep(2.4)
    if offer():
        s.press("Not Now")
    s.set("suggest_passwords", False)
    to(t, at("bank", "signup.html"), "signup")
    do(t, "document.getElementById('p').focus()")
    time.sleep(0.6)
    check("and none when that is off", "Use a strong password" not in listed(), listed())
    s.set("suggest_passwords", True)
    other = s.open(at("elsewhere"))
    s.ask("grab", tab=other)
    do(other, "document.getElementById('u').focus()")
    time.sleep(0.6)
    check("nor on another site", not hung(), listed())
    s.set("passwords_never", [])
    to(other, at("shop"), "shop")
    do(other, "document.getElementById('p').focus()")
    s.until(hung, 5)
    was = bool(hung())
    s.key("Escape")
    check("Escape puts the list away", was and s.until(lambda: not hung(), 2))
    do(other, "document.getElementById('u').focus()")
    s.until(hung, 5)
    was = bool(hung())
    s.ask("select", tab=t)
    check("and so does another tab", was and s.until(lambda: not hung(), 2))
    s.ask("window", private=True)
    time.sleep(0.6)
    pt = s.open(at("private"), win=1)
    do(pt, typed("u", "x") + typed("p", "y") + "document.getElementById('go').click()")
    s.loaded(pt, "in.html")
    time.sleep(2.4)
    check("a private window never offers", not s.find(css="save-offer", win=1) and not offer())
    s.ask("shut", win=1)
    s.ask("present")

    # The page.
    s.page("passwords")
    plate = lambda: s.one(css="plate")  # noqa: E731
    s.until(lambda: s.says("me@bank.made.up"), 5)
    seen = " ".join(s.texts(plate()))
    check("the page lists them, with no password", "me@bank.made.up" in seen and "me@made.up" in seen and "right" not in seen and "s3cret" not in seen, seen)
    s.snap("42-passwords")
    order = [x for x in s.tree(plate()) if x.shown]
    i = next(i for i, x in enumerate(order) if x.text == "me@bank.made.up")
    eye = next(x for x in order[i:] if (x.tip or "").startswith("Show for"))
    s.press(eye)
    check("shown when asked", s.until(lambda: s.says("right", plate()), 5))
    s.press(eye)
    check("and hidden", not s.says("right", plate()))
    s.press("Add")
    s.until(lambda: s.find(type="GtkPasswordEntry"), 3)
    form = s.one(css="plate-edit")
    site, user = s.find(type="GtkEntry", of=form)
    s.text(site, "added.example/login")
    s.text(user, "me")
    s.text(s.one(type="GtkPasswordEntry", of=form), " as typed ")
    s.press("Save")
    check("one added by hand", s.until(lambda: ["added.example", "me", " as typed "] in kept(), 5), [r[:2] for r in kept()])
    n = len(kept())
    s.ask("csv", value="url,username,password\nhttps://csv.example/,a,1\nhttps://added.example/,me, as typed \n")
    check("a file from another manager", s.until(lambda: s.says("1 new password, 1 already here"), 5) and len(kept()) == n + 1, s.texts()[-4:])
    find = s.one(type="GtkSearchEntry", of=plate())
    s.text(find, "csv")
    check("found by a word", s.until(lambda: s.says("csv.example", plate()) and not s.says("bank", plate()), 5))
    s.press(s.one(tip="Delete", of=plate()))
    s.until(lambda: s.win().dialog, 3)
    s.ask("answer", value="yes")
    check("deleted, once you say so", s.until(lambda: not any(r[0] == "csv.example" for r in kept()), 5) and len(kept()) == n)

    # Brave's, from a made-up profile.
    s.page("import")
    s.until(lambda: any("2 passwords" in x for x in s.texts()), 10)
    check("the import counts them", s.says("2 passwords") and len(kept()) == n, s.texts())
    s.snap("43-import-passwords")
    for expect in ("1 new password, 1 couldn't be read", "0 new passwords, 1 already here, 1 couldn't be read"):
        s.press("Bring Them In" if s._button("Bring Them In", 0) else "Bring Them In Again")
        check("brought: " + expect, s.until(lambda: any(expect in x for x in s.texts()), 10), s.texts()[-8:])
    check("Brave's is there too", ["brave.example", "b", "from Brave"] in kept(), [r[:2] for r in kept()])
    loose = [str(f) for f in Path(s.profile).rglob("*") if f.is_file() and f.name != "test.keyring" and any(w in f.read_bytes() for w in (b"s3cret", b"from Brave", b" as typed "))]
    check("none of it in Seek's own files", not loose, loose)


# -- video calls, with a made-up camera and microphone ----------------------------------------------------------------------------------------

@phase(files={"config/settings.json": {"camera": True, "seen_version": "9"}})
def calls(s):
    s.key("Escape")
    t = s.open(f"{BASE}/call.html")
    s.ask("mock", tab=t)
    check("a page finds what a call needs", s.js(t, "typeof RTCPeerConnection") == "function")
    check("nothing runs before a call", s.ask("helper") is None)

    # With no camera asked for, this computer's address stays here.
    s.js(t, "call(false).then(() => 1)")
    s.until(lambda: s.js(t, "a.iceGatheringState") == "complete", 5)
    first = s.ask("helper")
    check("the helper starts with it", first is not None)
    check("a page without the camera isn't told the address", s.js(t, "got.candidates") == 0 and "a=candidate" not in s.js(t, "a.localDescription.sdp"))
    from turn_server import Turn
    turn = Turn(outside=("203.0.113.9", 4000))
    port = turn.at.split(":")[1]
    s.js(t, """window.quiet = new RTCPeerConnection({iceServers: [{urls: "stun:localhost:%s"}]}); quiet.createDataChannel("x");
      quiet.onicegatheringstatechange = () => { window.still = quiet.iceGatheringState; }; quiet.setLocalDescription(); 1""" % port)
    s.until(lambda: s.js(t, "window.still") == "complete", 5)
    check("nor does its server hear of it", s.js(t, "window.still") == "complete" and turn.asked == 0, (s.js(t, "window.still"), turn.asked))
    s.js(t, "(a.close(), b.close(), quiet.close(), 1)")
    check("and stops with the last", s.until(lambda: s.ask("helper") is None and not Path(f"/proc/{first}").exists(), 4))

    # A call: asked for the camera first.
    s.js(t, "got.said = [], got.states = [], go.click(), 1")
    check("the site asks", s.until(lambda: s._button("Allow", 0), 5), s.texts())
    s.press("Allow")
    ok = s.until(lambda: "connected" in s.js(t, "got.states"), 10)
    check("connected", ok, s.js(t, "got"))
    check("the one who answers begins", s.js(t, "got.setup") == "active", s.js(t, "got.setup"))
    check("text both ways", s.until(lambda: s.js(t, "got.said") == ["back: नमस्ते"], 5), s.js(t, "got.said"))
    decoded = lambda kind: next((x.get("framesDecoded", 0) for x in s.js(t, "return await seen()", body=True)["stats"] if x.get("kind") == kind), 0)  # noqa: E731
    s.until(lambda: decoded("video") > 5, 8)
    v, a, at = decoded("video"), decoded("audio"), time.monotonic()
    time.sleep(3)
    took = time.monotonic() - at
    fps, sounds = (decoded("video") - v) / took, (decoded("audio") - a) / took
    check("pictures come", fps > 12, f"{fps:.1f} a second")
    check("sound comes", sounds > 30, f"{sounds:.1f} a second")
    check("and show", s.js(t, "far.videoWidth") > 0)
    s.snap("44-call")

    # Two homes: by way of the servers the page names, by name.
    s.js(t, """window.homes = {said: [], ways: [], ends: 0, whole: ""};
      (async () => {
        const config = {iceTransportPolicy: "relay", iceServers: [{urls: ["turn:localhost:%s?transport=udp", "turns:localhost:5349"], username: "seek", credential: "made-up"}]};
        const x = new RTCPeerConnection(config), y = new RTCPeerConnection(config), line = x.createDataChannel("chat");
        x.onicecandidate = (e) => { if (e.candidate) { homes.ways.push(e.candidate.candidate); y.addIceCandidate(e.candidate); } else { homes.ends++; homes.whole = x.localDescription.sdp; } };
        y.onicecandidate = (e) => { if (e.candidate) x.addIceCandidate(e.candidate); };
        y.ondatachannel = (e) => { e.channel.onmessage = (m) => homes.said.push(m.data); };
        line.onopen = () => line.send("from home");
        await x.setLocalDescription(); await y.setRemoteDescription(x.localDescription);
        await y.setLocalDescription(); await x.setRemoteDescription(y.localDescription);
        window.xy = [x, y];
      })(); 1""" % port)
    said = s.until(lambda: s.js(t, "homes.said.length"), 10)
    home = s.js(t, "homes")
    check("two homes reach each other by a relay", said and home["said"] == ["from home"] and turn.carried > 4, (home, turn.carried))
    check("the relay is the only way told, once", len(home["ways"]) == 1 and "typ relay" in home["ways"][0] and home["ends"] == 1 and "typ relay" in home["whole"], home)
    s.js(t, """xy.forEach((c) => c.close()); window.out = [];
      (async () => { const z = window.z = new RTCPeerConnection({iceServers: [{urls: "stun:localhost:%s"}]}); z.createDataChannel("x");
        z.onicecandidate = (e) => out.push(e.candidate ? e.candidate.type : "end"); await z.setLocalDescription(); })(); 1""" % port)
    s.until(lambda: "end" in s.js(t, "out"), 10)
    check("the address outside is told after the one at home", s.js(t, "out") == ["host", "srflx", "end"], s.js(t, "out"))
    s.js(t, "z.close(), 1")

    # Its end: the helper killed, then the tab closed on a new one.
    pid = s.ask("helper")
    os.kill(int(pid), 9)
    check("a helper that dies ends the call, not Seek", s.until(lambda: s.js(t, "a.connectionState") == "failed", 5), s.js(t, "a.connectionState"))
    s.js(t, "(a.close(), b.close(), got.states = [], go.click(), 1)")
    if s.until(lambda: s._button("Allow", 0), 1.5):
        s.press("Allow")
    check("another can start", s.until(lambda: "connected" in s.js(t, "got.states"), 10), s.js(t, "got"))
    pid = s.ask("helper")
    s.open(f"{BASE}/article.html")
    s.ask("close", tab=t)
    check("closing the tab hangs up", s.until(lambda: s.ask("helper") is None and not Path(f"/proc/{pid}").exists(), 6))

    # The setting.
    s.page("settings")
    s.text(s.one(type="GtkSearchEntry", of=s.one(css="plate")), "video call")
    check("calls elsewhere is a setting", s.until(lambda: s.says("Open video calls in your other browser"), 5))


# -- links pressed with keys held, certificates, loads put off ----------------------------------------------------------------------------------------

def bad_certificate():
    """A site of its own on https, whose certificate nobody vouches for."""
    folder = Path(tempfile.mkdtemp(prefix="seek-tls-"))
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost",
                    "-keyout", folder / "k", "-out", folder / "c"], check=True, capture_output=True)

    class Says(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<title>Unproven</title>here")

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Says)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "c", folder / "k")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"https://127.0.0.1:{server.server_port}/"


@phase()
def links(s):
    s.key("Escape")
    t = s.open(f"{BASE}/popup.html")
    time.sleep(0.5)

    def click(mods=0, button=1):
        s.ask("select", tab=t)
        time.sleep(0.3)
        x, y, w, h = s.js(t, "(r => [r.x, r.y, r.width, r.height])(document.getElementById('pop').getBoundingClientRect())")
        at = s.one(type="WebKitWebView").box
        dx, dy = s.win().shift
        s.pointer.move(at[0] + x + w / 2 + dx, at[1] + y + h / 2 + dy)
        time.sleep(0.2)
        before = {x.id for x in s.tabs()}
        s.pointer._mouse(3, mods, button)
        s.pointer._mouse(4, mods | 128 << button, button)
        time.sleep(1.2)
        return [x for x in s.tabs() if x.id not in before]

    new = click()
    check("a link to a new window opens in front", len(new) == 1 and s.win().active == new[0].id, new)
    new = click(4)
    check("with Ctrl, behind", len(new) == 1 and s.win().active == t, new)
    new = click(0, 2)
    check("the middle button too", len(new) == 1 and s.win().active == t, new)
    new = click(5)
    check("Ctrl+Shift, in front", len(new) == 1 and s.win().active == new[0].id, new)
    new = click(1)
    check("Shift peeks", not new and s.win().peek and "page2" in s.win().peek.url, (new, s.win().peek))
    s.key("Escape")
    s.until(lambda: not s.win().peek, 2)

    # A page from a Peek can reach the one that opened it, which stays as a tab.
    s.ask("peek", tab=t, url=f"{BASE}/popup.html?opener")
    s.until(lambda: s.win().peek and s.win().peek.title, 10)
    peeked, before = s.win().peek.id, {x.id for x in s.tabs()}
    s.js(peeked, "document.getElementById('open').click()")
    s.until(lambda: len(s.tabs()) == len(before) + 2, 5)
    new = [x for x in s.tabs() if x.id not in before and x.id != peeked]
    s.loaded(new[0].id, "opener")
    check("a page opened from a Peek keeps its opener", len(new) == 1 and s.js(new[0].id, "!!window.opener") and any(x.id == peeked for x in s.tabs()), new)

    # Escape as a page starts: it stops, says so, and comes when it is tried again.
    for name, stop in (("at once", lambda: s.pointer.key("Escape")), ("by its button", lambda: s.press(s.until(lambda: s.find(tip="Stop"), 1)[0]))):
        x = s.ask("open", url=f"{BASE}/page2.html?{name.replace(' ', '')}", select=True)
        stop()
        check(f"stopped {name}", s.until(lambda: s.tab(x).title == "Stopped" and not s.tab(x).loading, 4), s.tab(x))
        s.key("r", C)
        check("and reloaded, it comes", s.until(lambda: s.tab(x).title == "Second Page", 6), s.tab(x))

    # A certificate nobody vouches for.
    url = bad_certificate()
    bad = s.ask("open", url=url, select=True)
    check("a bad certificate asks", s.until(lambda: s.win().dialog and s.says("isn't proving who it is"), 8), s.texts())
    s.snap("45-certificate")
    check("nothing of it has loaded", "Unproven" not in (s.tab(bad).title or ""))
    s.ask("close", tab=bad)
    check("its question goes with the tab", s.until(lambda: not s.win().dialog, 3))
    bad = s.ask("open", url=url, select=True)
    s.until(lambda: s.win().dialog, 8)
    s.ask("answer", value="no")
    time.sleep(0.6)
    check("Go Back loads nothing", "Unproven" not in (s.tab(bad).title or "") if s.tab(bad) else True)
    bad = s.ask("open", url=url, select=True)
    s.until(lambda: s.win().dialog, 8)
    s.ask("answer", value="yes")
    check("Continue Anyway does", s.until(lambda: s.tab(bad).title == "Unproven", 8), s.tab(bad))
    check("and it is never called safe", s.until(lambda: any("unsafe" in x.css for x in s.tree() if x.shown), 3), [x.css for x in s.tree() if "lock" in " ".join(x.css)])


# -- every setting, changed and put back ----------------------------------------------------------------------------------------

@phase()
def settings(s):
    s.key("Escape")
    t = s.open(f"{BASE}/article.html")
    usual = json.loads(Path(__file__).parent.parent.joinpath("rust/core/src/settings.json").read_text())
    s.page("settings")
    plate = lambda: s.one(css="plate")  # noqa: E731
    sections = s.find(css="section", type="GtkButton", of=plate())
    names = [s.texts(x)[0] for x in sections if s.texts(x)]
    check("the rail has its sections", len(names) >= 5, (names, [(x.type, x.css) for x in s.tree(plate()) if x.type == "GtkButton"][:12]))
    n = 0
    for name in names:
        s.press(name)
        time.sleep(0.3)
        for x in s.find(type="GtkSwitch", of=plate()):
            s.press(x)
            time.sleep(0.08)
            s.press(x)
            n += 1
    check("every switch goes there and back", n >= 20, n)
    now = s.state().settings
    odd = {k: (v, now.get(k)) for k, v in usual.items() if isinstance(v, bool) and now.get(k) is not None and now.get(k) != v}
    check("and leaves its setting as it was", not odd, odd)
    s.ask("select", tab=t)
    s.ask("undialog")
    s.until(lambda: not s.win().dialog, 3)
    for key, values in {"theme": ("dark", "light", "system"), "colour_help": ("red", "green", "blue", "grey", "off"), "sidebar_side": ("top", "right", "bottom", "left")}.items():
        for v in values:
            s.set(key, v)
            time.sleep(0.25)
            s.snap(f"46-{key}-{v}")
    check("the page is still there", s.js(t, "document.title") == s.tab(t).title)


@phase()
def collect(s):
    """The panel that collects what a page lists as a table."""
    answers, asked = [], []

    class Pretend(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"][-1]["content"])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": answers.pop(0)}}]}).encode() + b"\n\ndata: [DONE]\n\n")

    def panel():
        return s.one(css="collect")

    def got(as_="json"):
        said = s.ask("collected", **{"as": as_}) or ("[]" if as_ == "json" else "")
        return json.loads(said) if as_ == "json" else said

    def which():
        return s.one(type="GtkDropDown", of=panel())

    def foot():
        return s.texts(panel())[-1] if panel() else ""

    def more(name):
        s.press("More Pages")
        time.sleep(0.3)
        s.press(name)

    s.key("Escape")
    shop = f"{BASE}/shop.html"
    t = s.open(shop)
    s.key("x", C | S)
    s.until(lambda: len(got()) == 6)
    rows = got()
    check("Ctrl+Shift+X opens the panel with the page's main list", len(rows) == 6 and which().options["all"][0] == "Our teas · 6", which().options)
    check("its columns have names, and the whole name of a shortened one", rows and rows[0].get("Name") == "Tea number 1, a long name indeed"
          and rows[0].get("Price") == "£1.50" and rows[0].get("Link", "").endswith("?tea=1"), rows[:1])
    check("a price that is missing stays empty, in its own row", rows[1].get("Price") in ("", None) and rows[2].get("Price") == "£3.50", rows[1:3])
    check("the page's menu isn't taken for a list", not any("Home" in x for x in which().options["all"]), which().options)
    csv = got("csv")
    check("as a spreadsheet: marked as UTF-8, a comma kept inside its field", csv.startswith("\ufeffName,Price") and '"Tea number 1, a long name indeed",£1.50' in csv, csv[:160])
    check("as Markdown", got("md").startswith("| Name | Price |"), got("md")[:80])
    s.snap("collect-shop")

    # Pointing at one thing, before any menu has been open: this screen gives the page no clicks after one.
    s.js(t, "document.getElementById('news').scrollIntoView({block: 'center'})")
    time.sleep(0.5)
    s.press("Pick on the Page")
    time.sleep(0.6)
    where = s.js(t, "const r = document.querySelector('#news > div:nth-child(2) a').getBoundingClientRect(); [r.x + 30, r.y + r.height / 2]")
    view = [x for x in s.find(type="WebKitWebView")][0].box
    s.move(view[0] + where[0] - 4, view[1] + where[1])
    time.sleep(0.2)
    s.move(view[0] + where[0], view[1] + where[1])
    time.sleep(0.4)
    s.snap("collect-pick")
    time.sleep(0.4)
    s.pointer.down()
    s.pointer.up()
    s.until(lambda: len(got()) == 3)
    rows = got()
    check("a click on one item collects those like it", len(rows) == 3 and any("larger shop" in str(r) for r in rows) and any("5 days ago" in str(r) for r in rows), rows)
    check("and doesn't follow its link", s.tab(t).url == shop, s.tab(t).url)
    s.press("Pick on the Page")
    time.sleep(0.4)
    s.pointer.key("Escape")
    time.sleep(0.4)
    check("Escape gives up pointing, and the table stays", len(got()) == 3 and not s.js(t, "document.querySelectorAll('[data-seek-own]').length"))
    s.js(t, "scrollTo(0, 0)")

    hours = next(i for i, x in enumerate(which().options["all"]) if x.startswith("Opening hours"))
    s.ask("pick", id=which().id, value=hours)
    s.until(lambda: len(got()) == 3 and "Day" in got()[0])
    rows = got()
    check("a table's merged cells are filled in", [list(r.values()) for r in rows] == [["Monday", "9:00", "17:00"], ["Tuesday", "9:00", "18:00"], ["Sunday", "closed", "closed"]], rows)

    s.ask("pick", id=which().id, value=next(i for i, x in enumerate(which().options["all"]) if x.startswith("Our teas")))
    s.until(lambda: len(got()) == 6)
    s.press("Columns")
    time.sleep(0.5)
    ticks = [x for x in s.find(type="GtkCheckButton")]
    names = [x for x in s.find(type="GtkEntry") if x.text in ("Name", "Price", "Stock", "Tag", "Link", "Picture")]
    check("Columns lists each with its name", len(ticks) >= 6 and len(names) >= 6, [x.text for x in names])
    s.press(ticks[2])
    s.text(names[1], "Cost")
    s.ask("enter", id=s.one(type="GtkText", of=names[1]).id)
    time.sleep(0.4)
    check("one unticked is out, one renamed has its new name", "Stock" not in got()[0] and got()[0].get("Cost") == "£1.50", got()[:1])
    s.snap("collect-columns")
    s.press(s.find(type="GtkSwitch")[-1])
    time.sleep(0.3)
    kept = s.file("data/collect.json")
    check("Remember keeps it for the site", kept and len(kept) == 1 and kept[0]["host"] == "127.0.0.1" and "£" not in json.dumps(kept, ensure_ascii=False), kept)
    s.pointer.key("Escape")
    time.sleep(0.4)
    s.key("x", C | S)
    s.until(lambda: not s.find(css="collect"))
    check("the key puts it away again", not s.find(css="collect"))
    s.key("x", C | S)
    s.until(lambda: len(got()) == 6 and "Cost" in got()[0])
    check("the next time the site's own columns are there", got() and "Cost" in got()[0] and "Stock" not in got()[0], got()[:1])

    more("The Next Page")
    s.until(lambda: len(got()) == 12 and not s.find("Stop", type="GtkButton", of=panel()), 20)
    check("The Next Page presses the site's Next and adds its rows", len(got()) == 12 and "p=2" in s.tab(t).url, (len(got()), s.tab(t).url, foot()))
    more("Up to 10 Pages")
    s.until(lambda: foot().count("·") == 2, 25)
    rows = got()
    check("more pages go on to the last, and it says so", len(rows) == 18 and "no more" in foot() and rows[-1]["Cost"] == "£18.50", (len(rows), foot()))

    s.key("x", C | S)
    os.remove(f"{s.data}/collect.json")
    for how, name in (("more", "Load more"), ("scroll", "endless scrolling")):
        t = s.open(f"{shop}?how={how}")
        s.key("x", C | S)
        s.until(lambda: len(got()) == 6)
        more("Up to 10 Pages")
        s.until(lambda: foot().count("·") == 2 and "row" in foot() and not s.find("Stop", type="GtkButton", of=panel()), 40)
        rows = got()
        check(f"{name}: every row once", len(rows) == 18 and len({r["Link"] for r in rows}) == 18, (len(rows), foot()))
        s.key("x", C | S)

    t = s.open(f"{shop}?how=away")
    s.key("x", C | S)
    s.until(lambda: len(got()) == 6)
    more("Up to 10 Pages")
    s.until(lambda: foot().count("·") == 2, 25)
    check("a Next that leads to another site isn't followed", s.tab(t).url.startswith(shop) and len(got()) == 6, (foot(), len(got())))
    s.key("x", C | S)

    t = s.open(f"{shop}?how=next")
    s.key("x", C | S)
    s.until(lambda: len(got()) == 6)
    more("Up to 50 Pages")
    time.sleep(0.3)
    s.press("Stop")
    time.sleep(0.4)
    n = len(got())
    time.sleep(3)
    check("Stop stops it, and keeps what it has", foot() == "Stopped" and len(got()) == n >= 6, (foot(), n, len(got())))

    t = s.open(shop)
    s.until(lambda: len(got()) == 6)

    # A model chooses.
    check("no line to ask in without a model", not s.find(type="GtkEntry", of=panel()))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Pretend)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    s.set("models", {"use": "other", "services": {"other": {"model": "big", "base": f"http://127.0.0.1:{server.server_port}/v1"}}})
    line = s.until(lambda: s.one(type="GtkEntry", of=panel()), 4)
    check("with one there is, and it says where the words go", bool(line) and "on this computer" in (line.tip or ""), line)
    answers.append('Sure: {"table": 0, "columns": [{"column": 1, "name": "Preis"}, {"column": 0, "name": "Tee"}, {"column": 99, "name": "x"}]}')
    s.ask("pick", id=which().id, value=next(i for i, x in enumerate(which().options["all"]) if x.startswith("Our teas")))
    s.until(lambda: len(got()) == 6)
    s.text(line, "prices and names, in German")
    s.ask("enter", id=s.one(type="GtkText", of=line).id)
    s.until(lambda: got() and "Preis" in got()[0], 10)
    check("its choice and order of columns are used", got() and list(got()[0]) == ["Preis", "Tee"], got()[:1])
    check("it is sent a few values, not the page", len(asked) == 1 and "prices and names" in asked[0] and "Tea number 6" not in asked[0], asked[:1])
    answers.append('{"table": null}')
    s.text(line, "the weather")
    s.ask("enter", id=s.one(type="GtkText", of=line).id)
    s.until(lambda: "nothing like that" in foot(), 8)
    check("nothing fitting is said, and the table stays", "nothing like that" in foot() and len(got()) == 6, foot())
    s.snap("collect-model")
    server.shutdown()

    s.page("settings")
    s.until(lambda: s.says("Open a page with a list", panel()))
    check("on Seek's own pages it says what it is for", s.says("Open a page with a list", panel()) and not got())
    s.key("x", C | S)
    s.ask("window", private=True)
    time.sleep(1)
    p = s.open(shop, win=0) if s.win(0).private else s.open(shop, win=1)
    at = 0 if s.win(0).private else 1
    s.key("x", C | S, win=at)
    s.until(lambda: s.find("Columns", win=at))
    time.sleep(1.5)
    s.press("Columns", win=at)
    time.sleep(0.5)
    check("a private window remembers nothing", p and s.find(type="GtkCheckButton", win=at) and not s.says("Remember for", win=at))


def a_release():
    """GitHub's place for releases, with a key of its own. What is in the package is this Seek, told it is another version."""
    import hashlib
    import tarfile

    from rust_seek import SEEK
    root = Path(tempfile.mkdtemp(prefix="seek-release-"))
    site = root / "site"
    site.mkdir()

    def openssl(*words):
        return subprocess.run(["openssl", *words], check=True, capture_output=True).stdout

    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(root / "key.pem"))

    def put(version, script, key="key.pem", harm=b""):
        (root / "seek").write_text(script)
        (root / "seek").chmod(0o755)
        name = f"seek-{version}-{os.uname().machine}.tar.gz"
        with tarfile.open(site / name, "w:gz") as t:
            t.add(root / "seek", "seek")
        data = (site / name).read_bytes()
        about = {"version": version, "packages": {os.uname().machine: {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}}}
        (site / "seek-update.json").write_text(json.dumps(about))
        openssl("dgst", "-sha256", "-sign", str(root / key), "-out", str(site / "seek-update.json.sig"), str(site / "seek-update.json"))
        (site / name).write_bytes(data + harm)

    asked = []

    class Site(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            asked.append((self.path, dict(self.headers)))
            there = site / self.path.strip("/")
            self.send_response(200 if there.is_file() else 404)
            self.end_headers()
            if there.is_file():
                self.wfile.write(there.read_bytes())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    public = openssl("ec", "-in", str(root / "key.pem"), "-pubout", "-outform", "DER")[-65:].hex()
    a_release.put, a_release.asked, a_release.openssl, a_release.root = put, asked, openssl, root
    a_release.works = lambda v: f'#!/bin/sh\nexport SEEK_VERSION={v}\nexec "{SEEK}" "$@"\n'
    return {"SEEK_UPDATE_FROM": f"http://127.0.0.1:{server.server_port}", "SEEK_UPDATE_KEY": public, "SEEK_UPDATE_FIRST": "1500"}


@phase(env=a_release)
def updates(s):
    """A newer Seek comes by itself, signed, and the old one is there where it fails."""
    put, asked, works = a_release.put, a_release.asked, a_release.works
    there = Path(s.data, "updates")

    def about():
        s.ask("page", name="settings")
        s.until(lambda: s.tab().native)
        time.sleep(0.4)
        s.text(s.one(type="GtkText", of=s.one(type="GtkSearchEntry")), "check newest version")
        time.sleep(0.8)

    def check_now(said, seconds=12):
        s.press("Check Now")
        return s.until(lambda: s.says(said), seconds)

    def card():
        return s.find(css="update-card")

    s.key("Escape")
    s.until(lambda: asked, 8)
    check("it asks by itself after the start", asked and asked[0][0] == "/seek-update.json", asked)
    heads = {k.lower(): v for k, v in asked[0][1].items()}
    check("without a word of who or which version", heads.get("user-agent") == "Seek" and not {"cookie", "referer"} & set(heads) and "0.3" not in str(asked), heads)
    time.sleep(0.5)
    check("with no release there is nothing to say", not card())
    t = s.open(f"{BASE}/article.html")
    about()
    check("Settings says it is the newest", s.says("This is the newest version"), s.texts()[-12:])
    put("0.2.9", works("0.2.9"))
    check("an older one isn't wanted", check_now("This is the newest version") and not [x for x in there.iterdir() if x.is_dir()])
    a_release.openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(a_release.root / "other.pem"))
    put("0.9.1", works("0.9.1"), key="other.pem")
    check("one signed with another key isn't used", check_now("isn't signed with Seek's key") and not (there / "0.9.1").exists(), s.texts()[-8:])
    put("0.9.2", works("0.9.2"), harm=b"x")
    check("one that was changed on the way isn't", check_now("") and s.until(lambda: s.says("too large") or s.says("damaged"), 8) and not (there / "0.9.2").exists(), s.texts()[-8:])
    put("0.9.3", "#!/no/such/shell\n")
    check("one that can't run here is said", check_now("doesn't run on this system") and (there / "0.9.3" / "bad").exists() and not card())
    before = len([a for a in asked if a[0].endswith(".gz")])
    check_now("doesn't run on this system")
    time.sleep(0.5)
    check("it isn't fetched a second time", len([a for a in asked if a[0].endswith(".gz")]) == before)
    put("0.9.4", works("0.9.4"))
    check("a good one comes, and a card says so", check_now("Seek 0.9.4 is here") and card() and s.says("A new version is ready"), s.texts()[-8:])
    s.snap("update-card")
    s.press("Not Now")
    time.sleep(0.4)
    check("Not Now puts the card away", not card())
    check_now("Seek 0.9.4 is here")
    s.until(card)
    pid = s.app.pid
    s.press("Update")
    time.sleep(1.5)
    s.meet()
    s.until(lambda: s.tabs(), 10)
    check("Update starts the new one in its place, with the tabs", s.app.poll() is None and s.app.pid == pid and any("article.html" in x.url for x in s.tabs()), s.tabs())
    check("it is the new one", s.ask("version") == "0.9.4", s.ask("version"))
    s.until(lambda: (there / "0.9.4" / "good").exists(), 8)
    check("once its window is there it is a good one", (there / "0.9.4" / "good").exists() and not (there / "0.9.4" / "trying").exists())

    put("0.9.5", f'#!/bin/sh\n[ "$1" = --version ] && echo "Seek 0.9.5" && exit\nexit 1\n')
    about()
    check("the next one comes to it too", check_now("Seek 0.9.5 is here") and s.until(card), s.texts()[-6:])
    s.quit()
    s.app = subprocess.run([s.app.args[0]], env=dict(os.environ, **s.env, SEEK_PROFILE=s.profile, GDK_BACKEND="broadway", BROADWAY_DISPLAY=":49"), timeout=20)
    check("it fails as it starts", s.app.returncode == 1 and (there / "0.9.5" / "trying").exists(), s.app)
    s.start()
    check("the start after that is the last one that worked", s.ask("version") == "0.9.4" and (there / "0.9.5" / "bad").exists(), s.ask("version"))
    check("with the tabs", any("article.html" in x.url for x in s.tabs()), s.tabs())
    about()
    s.text(s.one(type="GtkText", of=s.one(type="GtkSearchEntry")), "automatic updates")
    time.sleep(0.6)
    s.press(s.find(type="GtkSwitch", of=s.one(css="plate"))[0])
    time.sleep(0.3)
    check("it can be switched off", s.state().settings.updates is False)


@phase(files={"config/settings.json": {"seen_version": "0.4.0"}})
def translate(s):
    """Needs the French files (data/translate of a Seek that had them), which it doesn't download."""
    kept = os.path.expanduser("~/.cache/seek-dev/translate/data/translate")
    if not os.path.isdir(f"{kept}/fr_en"):
        return print("  left out: no French here")
    shutil.copytree(kept, f"{s.data}/translate")
    t = s.open(f"{BASE}/french.html")
    check("the page's language is known", s.until(lambda: s.tab(t).tongue == "fr"), s.tab(t).tongue)
    check("and offered", s.until(lambda: s.find(text="Translate", shown=True)))
    was = s.js(t, "document.body.innerHTML")
    s.press("Translate")
    check("it is translated", s.until(lambda: s.tab(t).turned == "done", 40), s.tab(t).turned)
    check("links stay with their words", "My father's <a" in s.js(t, "voi.innerHTML") and ">red</a> and <a" in s.js(t, "voi.innerHTML"), s.js(t, "voi.innerHTML"))
    check("code, what you typed and what says no stay", s.js(t, "[c.textContent, ta.value, p3.textContent].join('|')") == "npm install|Mon texte à moi|Ne pas traduire cette phrase.")
    s.js(t, "a1.click()")
    check("links still do what they did", s.js(t, "clicks") == 1)
    s.js(t, "{const p = document.createElement('p'); p.id = 'neu'; p.textContent = 'Une nouvelle phrase vient de paraître.'; document.body.prepend(p)}")
    check("what the page adds too", s.until(lambda: "new" in s.js(t, "neu.textContent").lower()), s.js(t, "neu.textContent"))
    s.js(t, "neu.remove()")
    s.press("Show Original")
    check("the original, as it was", s.until(lambda: s.js(t, "document.body.innerHTML") == was))
    s.ask("translate", tab=t)
    s.until(lambda: s.tab(t).turned == "done", 40)
    s.js(t, "location.href = 'french.html?2'")
    check("the site's next page by itself", s.until(lambda: s.tab(t).url.endswith("?2") and s.tab(t).turned == "done", 40), s.tab(t))
    check("no more than two processes", len(s.ask("translators")) <= 2, s.ask("translators"))
    s.set("show_address", False)
    u = s.open(f"{BASE}/french.html")
    check("without the bar, it is said", s.until(lambda: s.says("This page is in French")))
    s.until(lambda: s.tab(u).tongue)
    s.set("show_address", True)
    s.set("translate_never", ["fr"])
    s.ask("translate", tab=t)
    time.sleep(0.5)
    check("not offered where you said never", s.until(lambda: not s.find(text="Translate", of=s.find(css="address-bar")[0])))
    pids = s.ask("translators")
    check("the engine goes when it rests", s.until(lambda: not any(os.path.exists(f"/proc/{p}/maps") and open(f"/proc/{p}/stat").read().split()[2] != "Z" for p in pids), 60), pids)


@phase(files={"config/settings.json": {"seen_version": "0.4.0"}})
def sound(s):
    """A site you listen to may start with its sound on; another waits for a click."""
    def opened():
        t = s.open(f"{BASE}/loud.html")
        s.until(lambda: s.tab(t).title in ("plays", "NotAllowedError"))
        return t, s.tab(t).title
    t, title = opened()
    check("a site you haven't listened to waits for a click", title == "NotAllowedError", title)
    host = BASE.split("/")[2].split(":")[0]
    s.set("sound_sites", {host: True})
    t, title = opened()
    check("one you have starts by itself", title == "plays", title)
    s.key("i", C)
    row = s.until(lambda: s.find(css="card-sound"), 3)
    check("the site card says so", row)
    s.press(s.one(type="GtkSwitch", of=row[0]))
    kept = s.until(lambda: json.loads(Path(s.config, "settings.json").read_text()).get("sound_sites") == {host: False}, 5)
    check("switched off, it's remembered", kept)
    s.key("i", C)
    t, title = opened()
    check("and can stop it", title == "NotAllowedError", title)


@phase(files={"config/settings.json": {"seen_version": "0.4.0", "sound_sites": {BASE.split("/")[2].split(":")[0]: True}}})
def leaving(s):
    """A video plays on in its tab when you go to another; it floats only if that is asked for."""
    t = s.open(f"{BASE}/loud.html")
    s.until(lambda: s.tab(t).title == "plays")
    s.js(t, "document.getElementById('v').style.width = '900px'")
    time.sleep(1.5)
    other = s.open(f"{BASE}/page2.html")
    time.sleep(2)
    before = s.js(t, "document.getElementById('v').currentTime")
    time.sleep(0.5)
    now = s.js(t, "document.getElementById('v').currentTime")
    check("left, it stays in its tab and plays on", not s.tab(t).floating and now != before and not s.js(t, "document.getElementById('v').paused"), (before, now))
    check("and the column has its controls", s.find(css="play-pause"))
    s.ask("select", tab=t)
    time.sleep(1)
    s.set("float_by_itself", True)
    s.ask("select", tab=other)
    check("it comes along if you ask for that", s.until(lambda: s.tab(t).floating, 4))


@phase(files={"config/settings.json": {"seen_version": "0.4.0"}})
def steps(s):
    """Back, forward and reload are with the tabs while the address bar is hidden."""
    t = s.open(f"{BASE}/french.html")
    s.js(t, "location.href = 'french.html?2'")
    s.until(lambda: s.tab(t).url.endswith("?2") and s.tab(t).back)
    for side in ("left", "right", "top"):
        s.set("sidebar_side", side)
        s.set("show_address", False)
        s.until(lambda: s.find(tip="Back (Alt+←)"))
        column = s.find(css="column")[0]
        check(f"on the {side}, in the column", len(s.find(tip="Back (Alt+←)", of=column)) == 1)
        check(f"on the {side}, what the page offers and its menu too", s.until(lambda: s.find(text="Translate", of=s.find(css="acts")[0])) and len(s.find(tip="This Page", of=column)) == 1)
        s.press(s.one(tip="Back (Alt+←)"))
        check(f"on the {side}, back", s.until(lambda: not s.tab(t).url.endswith("?2")), s.tab(t).url)
        s.press(s.one(tip="Forward (Alt+→)"))
        check(f"on the {side}, forward", s.until(lambda: s.tab(t).url.endswith("?2")), s.tab(t).url)
    s.set("sidebar_side", "bottom")
    check("at the bottom the bar has them", s.until(lambda: len(s.find(tip="Back (Alt+←)")) == 1 and not s.find(tip="Back (Alt+←)", of=s.find(css="column")[0])))
    s.set("sidebar_side", "left")
    s.set("show_address", True)
    s.key("s", C)
    time.sleep(0.6)
    boxes = [s.one(tip=t).box for t in ("Back (Alt+←)", "Forward (Alt+→)", "Reload (Ctrl+R)")]
    check("folded to icons, they stay beside each other in the bar", len({b[1] for b in boxes}) == 1, boxes)
    lock = s.find(type="GtkImage", of=s.find(css="site")[0])[0].box
    column = s.find(css="column")[0].box
    check("and the lock is in the middle of the column", abs(lock[0] + lock[2] / 2 - column[2] / 2) < 2, (lock, column))
    s.set("show_address", False)
    check("with no bar, its offers are icons there", s.until(lambda: len([b for b in s.find(css="film", of=s.find(css="acts")[0]) if not s.texts(of=b)]) == 1))
    s.key("s", C)
    check("and words once it is wide", s.until(lambda: s.find(text="Translate", of=s.find(css="acts")[0])))
    s.set("show_address", True)
    check("shown again, the bar has them", s.until(lambda: not s.find(tip="Back (Alt+←)", of=s.find(css="column")[0]) and len(s.find(tip="Back (Alt+←)")) == 1))
