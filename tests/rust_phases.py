"""The phases of rust_drive.py."""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rust_drive import A, BASE, C, PORT, S, check, phase  # noqa: F401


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


def visits(s):
    import sqlite3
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
