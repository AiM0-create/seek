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
