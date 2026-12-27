"""The phases of rust_drive.py."""
import json
import os
import sqlite3
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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
    settings = {f"set:{k}": now[k] for k in Y.SHARED}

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
    check("ad element hidden by cosmetic rule", got[1] == "none", got)
    check("cookie notice hidden by cookie list", got[2] == "none", got)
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
    s.pointer.key("Escape")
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
    s.pointer.key("Escape")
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
    check("the column is 232 wide, a row 28 high, a pin 30", col[2] == 232 and slot(b).box[3] == 28 and s.one(css="pin").box[2:] == [30, 30],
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
    s.pointer.key("Escape")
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
    check("a closed page stops", heard and heard > 3 and ticks() == start, (heard, start, ticks()))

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

@phase(files=lambda: {"config/settings.json": {"seen_version": "0.3.0", "downloads_folder": tempfile.mkdtemp(prefix="seek-down-")}})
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
    s.pointer.key("Escape")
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
