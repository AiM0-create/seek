"""Asks the Python Seek and the Rust one the same questions, ordinary and nonsense: no answer may differ.

    cd rust && cargo build --release --example parity && cd .. && python3 tests/rust_parity.py [seed]"""

import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp())
os.environ["SEEK_PROFILE"] = str(TMP / "profile")
from seek import address, archive, downloads, folders, groups, history, loadqueue, memory, names, session, settings_index, sitecard, storage  # noqa: E402

R = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
rust = subprocess.Popen([ROOT / "rust/target/release/examples/parity"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                        stderr=subprocess.DEVNULL)
asked, bad = {}, {}


def ask(*q):
    rust.stdin.write(json.dumps(q) + "\n")
    rust.stdin.flush()
    line = rust.stdout.readline()
    if not line:
        sys.exit(f"the Rust side stopped at {q!r}")
    return json.loads(line)


def same(what, want, *q):
    got, want = ask(what, *q), json.loads(json.dumps(want))
    asked[what] = asked.get(what, 0) + 1
    if got != want or json.dumps(got) != json.dumps(want):
        bad.setdefault(what, []).append((q, want, got))


BITS = ["http", "https", "HTTP", "file", "ftp", "seek", "://", ":", "/", "//", "?", "#", "@", ".", "..", "-", "_", "&", "=", "+", "%",
        "%20", "%C3%A9", "%ff", "www.", "WWW.", "a", "b", "com", "Example", "example.com", "google.com", "search", "q", "localhost",
        "0.0.0.0", "127.0.0.1", "10.0.0.7", "172.16.0.1", "300.1.1.1", "[::1]", "[", "]", ":80", ":8080", ":99999", ":0", "xn--",
        "bücher", "東京", "аррӏе", "é", "ß", "İ", "utm_source=x", "fbclid=1", "si=2", "sig=3", "youtu.be", "youtube.com/results?search_query=cats",
        "www.google.com/search?q=two+words", "open.spotify.com/search/blue%20sky/x", "local", "home.arpa", "1", "23", " ", "data:", "about:",
        "view-source:", "nas", "co.uk", "\t", "٣"]


def mess(most=7):
    return "".join(R.choice(BITS) for _ in range(R.randrange(most)))


def slip(word):
    w = list(word)
    for _ in range(R.randrange(4)):
        i = R.randrange(len(w) + 1)
        match R.randrange(4):
            case 0: w.insert(i, R.choice("abcxyzé"))
            case 1 if w: w.pop(min(i, len(w) - 1))
            case 2 if w: w[min(i, len(w) - 1)] = R.choice("abcxyzé")
            case 3 if i + 1 < len(w): w[i], w[i + 1] = w[i + 1], w[i]
    return "".join(w)[:R.choice([3, 4, 6, 9, 20])]


def anything(deep=0):
    return R.choice([None, True, False, 0, 1, -3, 5.5, 0.4, 1e12, "", "x", "AAAA", "AA==", "A===", "AAAA====", "a b", [], {}, [0, 1, 0.5], [900, 600],
                     [anything(deep + 1) for _ in range(R.randrange(3))] if deep < 3 else 7])


def record(keys, deep=0):
    return {k: (make(deep) if R.random() < 0.8 else anything()) for k, make in keys.items() if R.random() < 0.8}


def a_group(_=0):
    return record({"id": lambda _: R.choice("gh"), "name": lambda _: R.choice(["Trip", " ", "é" * 60]), "colour": lambda _: R.randrange(-1, 8),
                   "pinned": lambda _: R.random() < 0.5, "collapsed": lambda _: R.random() < 0.5})


def a_tab(_=0):
    return record({"url": lambda _: "https://a.com/" + R.choice("abc"), "title": lambda _: "T", "pinned": lambda _: R.random() < 0.4,
                   "home": lambda _: "https://h.com/", "state": lambda _: R.choice(["AAAA", "QUJD", "!!", "QQ=="]),
                   "left": lambda _: R.choice([5, 1.5, 0, 1e12]), "group": lambda _: R.choice("ghx")})


def several(make):
    return lambda deep: [make(deep) for _ in range(R.randrange(5))]


def a_window(deep=0):
    keys = {"tabs": several(a_tab), "active": lambda _: R.randrange(-2, 9), "sidebar": lambda _: R.random() < 0.5, "folded": lambda _: True,
            "size": lambda _: [R.randrange(-1, 900), 700], "space": lambda _: "home", "groups": several(a_group),
            "splits": lambda _: [[R.randrange(5), R.randrange(5), R.random()] for _ in range(3)]}
    if deep < 2:
        keys["parked"] = lambda d: [a_window(d + 1) for _ in range(2)]
    return record(keys, deep)


def quietly(fn, *args):
    out, sys.stdout = sys.stdout, open(os.devnull, "w")
    try:
        return fn(*args)
    finally:
        sys.stdout.close()
        sys.stdout = out


# -- addresses and names
TYPED = ["example.com", "Example.com/A?b=c#d", "me@example.com", "note:this", "a.com:99999", "a.com:0080", "http://0.0.0.0:5/x", "3.14",
         "yt lo-fi & more", "claude monet", "mdn grid", "bücher.de", "http://[bad", "HTTPS://user:pw@Example.COM#top", "file:x", "file:///a//b?c"]
for t in TYPED + [mess() for _ in range(6000)]:
    same("parse", address.parse(t), t)
    same("is_local", address.is_local(t), t)
    same("clean", quietly(address.clean, t) if t.count("[") == t.count("]") == 0 else None, t) if "[" not in t and "]" not in t else None
    k = address.keyword(t)
    same("keyword", k and [k[0].name, k[0].url(k[1]), k[1]], t)
    same("page_key", history.page_key(t), t)
    same("trails", history.trails(t), t)
    same("quote", [address.quote(t, safe="-._~"), __import__("urllib.parse").parse.quote_plus(t)], t)
    same("shown", names.address(t), t)
    if "[" not in t and "]" not in t:
        same("query_of", [s.query_of(t) for s in address.SITES], t)
        same("display", names.display(t), t)
for s in address.SITES:
    for words in ("two words", "é & +", "a/b"):
        same("query_of", [x.query_of(s.url(words)) for x in address.SITES], s.url(words))
    for n in (s.name, s.host, *s.aliases):
        for i in range(len(n) + 1):
            for often in ({}, {s.host: 9}, {s.host: 40}, {x.host: R.randrange(60) for x in address.SITES}):
                hit = address.site_for(n[:i], lambda h: often.get(h, 0))
                same("site_for", hit and hit.name, n[:i], often)
WORDS = ["github", "wikipedia", "youtube", "stackoverflow", "münchen", "mail"]
for _ in range(20000):
    a, b = slip(R.choice(WORDS)), R.choice(WORDS)
    if a:
        same("nearly", address.nearly(a, b), a, b)
LETTERS = "abcz019-éüßþıкаррӏеελλά東京ー한국ไทยभारतعرب"
for _ in range(6000):
    label = "".join(R.choice(LETTERS) for _ in range(R.randrange(1, 9)))
    host = R.choice([label, "xn--" + label.encode("punycode").decode(), "xn--" + slip("80ak6aa92e")]) + ".com"
    same("display", names.display(host), host)

# -- history
now = time.time()
rows = [(f"https://{R.choice(['www.', ''])}{R.choice(WORDS)}{R.randrange(40)}.com/{R.choice(['', 'a', 'a/b', 'results?search_query=x'])}{i % 700}",
         R.choice(["", f"The Quiet Page {i}", "Ümlaut Straße", "Inbox"]), R.randrange(1, 50), now - R.randrange(90 * 86400)) for i in range(1900)]
rows += [(f"https://www.youtube.com/results?search_query=song+{i}", "", 1, now - i * 60) for i in range(9)]
py = history.History(TMP / "py.sqlite")
ask("open", str(TMP / "rs.sqlite"))
same("merge", py.merge(rows), rows)
same("merge", py.merge(rows[:50]), rows[:50])


def compare_history(times):
    same("table", [[u, t, c] for u, (t, c, _l) in sorted(py.table().items(), key=lambda r: -r[1][2])])
    for _ in range(times):
        typed = R.choice([slip(R.choice(WORDS)), R.choice(WORDS)[:R.randrange(1, 9)], "page 19", "quiet pa", "straße", "https://www.git", "a/b", " "])
        same("search", py.search(typed), typed)
        same("entries", [[u, t] for u, t, _l in py.entries(typed, 50)], typed)
    same("searches", py.searches(address.SITES[1], "song"), "song")


compare_history(400)
for i in range(400):  # past KEEP + SLACK, so the least used go
    u = f"https://new{i}.org/{'x' * (i % 5)}"
    py.visit(u, "New")
    ask("visit", u, "New")
py.set_title("https://new7.org/xx", "Renamed")
ask("title", "https://new7.org/xx", "Renamed")
gone = [r[0] for r in rows[::7]]
py.delete(gone, here=False)
ask("delete", gone)
compare_history(100)
py.clear(now - 86400)
ask("clear", now - 86400)
compare_history(20)
for _ in range(500):
    a, b = now - R.randrange(500 * 86400), now
    same("day", history.day_name(a, b), a, b)

# -- what is stored
for _ in range(8000):
    data = R.choice([anything(), {"windows": [a_window() for _ in range(2)]}, {"windows": anything()}])
    same("session", session.parse_session(data), data)
    data = R.choice([anything(), [a_group() for _ in range(4)]])
    same("groups", groups.parse(data), data)
D = storage.DEFAULT_SETTINGS
for _ in range(1500):
    stored = R.choice([anything(), {R.choice([*D, "unknown"]): anything() for _ in range(5)}])
    storage.SETTINGS_FILE.write_text(json.dumps(stored))
    same("settings", quietly(storage.Settings).values, stored)
same("settings", D, None)
for engine in (*storage.SEARCH_ENGINES, "https://x.org/?a={}", "nonsense"):
    s = storage.Settings()
    s.values["search_engine"] = engine
    for words in ("two words", "a+b&c é", ""):
        same("search_url", s.search_url(words), engine, words)
for _ in range(3000):
    path, raw = TMP / "zoom.json", R.choice([anything(), {"a.com": R.random() * 4, "b.com": anything()}])
    path.write_text(json.dumps(raw))
    z, host, to = storage.ZoomStore(path), R.choice(["a.com", "b.com", ""]), round(R.random() * 4, R.randrange(1, 6))
    same("zoom", [z.set(host, to), dict(sorted(z.levels.items()))], raw, host, to)
folder = TMP / "down"
folder.mkdir()
for n in ("a.pdf", "a (2).pdf", "x.tar.gz", "noend", "download", "dot."):
    (folder / n).touch()
for n in ["a.pdf", "x.tar.gz", "noend", "../../etc/passwd", "", ".hidden", "...", "dot.", "a/", "ph\u202efdp.desktop", "\u200b", " a.pdf ", "é.txt", "b\n.txt"]:
    same("download", str(storage.download_path(folder, n)), str(folder), n)

# -- files: the same bytes, and the same way out of trouble
for i in range(300):
    value, keep = {"é": anything(), "list": [anything() for _ in range(3)], "o": {"a": anything()}}, R.random() < 0.5
    p, r = TMP / "p.json", TMP / "r.json"
    same("write", storage.write_json(p, value, keep), str(r), value, keep)
    asked["bytes"] = asked.get("bytes", 0) + 1
    if p.read_bytes() != r.read_bytes() or (TMP / "p.json.bak").exists() != (TMP / "r.json.bak").exists():
        bad.setdefault("bytes", []).append((value, p.read_text(), r.read_text()))
for broken in ("", "{", '{"a":1}x', "[1,"):
    for p in (TMP / "p.json", TMP / "r.json"):
        p.write_text(broken)
    same("read", quietly(storage.read_json, TMP / "p.json", None), str(TMP / "r.json"))
    assert (TMP / "p.json.damaged").read_text() == (TMP / "r.json.damaged").read_text() == broken
same("read", None, str(TMP / "never.json"))

# -- whose turn it is to load
for _ in range(2000):
    at, most, pick = R.randrange(1, 5), R.randrange(1, 8), R.randrange(4)
    steps = [[R.choice(["ask", "ask", "ask", "see", "shown", "done", "done"]), R.randrange(9)] for _ in range(R.randrange(30))]
    started = []
    q = loadqueue.LoadQueue(at, room=lambda asked: pick % len(asked) if len(q.running) < most else None)
    for what, key in steps:
        def start(key=key):
            started.append(key)
        if what == "done":
            q.done(key)
        elif what == "shown":
            q.shown(key)
        else:
            q.ask(key, start, visible=what == "see")
    same("turns", [started, len(q.running)], at, most, pick, steps)
for percent in (1, 25, 60):
    same("allowed", memory.allowed_mb(percent), percent)

# -- finding a setting, by the words Settings really has
from seek import settings_page  # noqa: E402
TEXTS = [row.words(section, group) for section, _i, groups_ in settings_page.SECTIONS for group, rows_ in groups_ for row in rows_]
ASKED = ["how do i move the tabs to the bottom", "colour blind", "ram", "make text bigger", "a", "s", "", "  ", "é", "ctrl+i", "don't", "the", "ads youtube"]
SAID = sorted({w for t in TEXTS for w in t.split()})
for i in range(4000):
    asked_ = ASKED[i] if i < len(ASKED) else " ".join(slip(R.choice(SAID)) if R.random() < 0.3 else R.choice(SAID)[:R.randrange(1, 12)] for _ in range(R.randrange(4)))
    names_ = [(t.split(" ")[0], t) for t in TEXTS]
    same("find_setting", [settings_index.find(TEXTS, asked_), settings_index.named(names_, asked_), settings_index.core(asked_)], TEXTS, asked_)

# -- the closed tabs, downloads and their folders
for _ in range(2000):
    data = R.choice([anything(), [R.choice([["https://a.com", "A", now - R.randrange(60 * 86400)], anything()]) for _ in range(5)]])
    (TMP / "archive.json").write_text(json.dumps(data))
    same("archive", archive.Archive(TMP / "archive.json").items, data, time.time())
    data = R.choice([anything(), [record({"url": lambda _: "https://a.com/x", "name": lambda _: "x", "path": lambda _: "/x", "size": lambda _: 5,
                                          "state": lambda _: R.choice(["done", "failed", "underway"]), "when": lambda _: R.choice([1700000000.5, 7]),
                                          "profile": lambda _: "p", "site": lambda _: "a.com"}) for _ in range(5)]])
    odd = lambda r: isinstance(r, dict) and any(isinstance(r.get(k), bool) or r.get(k) in (0, 1e12) for k in ("size", "when"))  # nobody writes these
    data = [r for r in data if not odd(r)] if isinstance(data, list) else data
    same("downloads", [i.record() for i in downloads.parse(data)], data)
    n = R.randrange(10 ** R.randrange(1, 12))
    same("size", downloads.size_text(n), n)
    sites = R.choice([anything(), {R.choice(["google.com", "a.b.com", "b.com", ""]): R.choice([str(TMP), "/nowhere", "x", 5]) for _ in range(3)}])
    settings_ = {"downloads_sites": sites, "downloads_folder": R.choice(["", str(folder), "/nowhere"]), "downloads_by_kind": R.random() < 0.5}
    hosts, kind = [R.choice(["drive.google.com", "google.com", "a.b.com", "x.b.com", "c.org", ""]) for _ in range(R.randrange(3))], R.choice(folders.KINDS + ("",))
    folders.kind_of, was = lambda *_: kind, folders.kind_of
    where, missing = folders.place(settings_, hosts, "x")
    folders.kind_of = was
    host, after = hosts[0] if hosts else "", dict(settings_)
    folders.set_site(after, host, "/x")
    less = dict(settings_)
    folders.set_site(less, host, None)
    same("folders", [str(where), missing, folders.site_for(settings_, host), after["downloads_sites"], dict(sorted(less["downloads_sites"].items()))],
         settings_, hosts, kind, str(folders.general({"downloads_folder": ""})))

# -- the words on a site's card
CSS = ["div", "span", "h2", "x-ad", ".", "#", ".promo", "#top", " > ", " ", "+", "~", ":nth-of-type(2)", "[a='b c']", "[", "(", ")", "\\31 23", "\\:", "\\", "é", "*", "IMG", "_a", "-b"]
for i in range(6000):
    sel = "".join(R.choice(CSS) for _ in range(R.randrange(7)))
    same("describe", sitecard.describe_selector(sel), sel)
    t, title, bad_ = mess(), R.choice(["", " ", "A title "]), R.random() < 0.5
    same("connection", sitecard.connection(t, bad_), t, bad_)
    if "\t" not in t and t == t.strip() and not t.startswith("//"):  # as a page's address is
        same("heading", sitecard.heading(t, title), t, title)
for t in ("file:///a/b.txt", "file:///", "file:", "file:///a//b/", "file:///%20x/y", "file:a/b", "https://www.A.com:80/x", "https://u@h.com"):
    same("heading", sitecard.heading(t, ""), t, "")

# -- how fast
for i in range(2000):
    ask("visit", f"https://site{i % 300}.com/page/{i}", f"Page number {i}")
    py.visit(f"https://site{i % 300}.com/page/{i}", f"Page number {i}")
ask("search", "site")
py.search("site")
took = []
for fn in (py.search, lambda t: ask("search", t)):
    t = time.perf_counter()
    for _ in range(100):
        fn("page 19")
    took.append((time.perf_counter() - t) * 10)
rust.stdin.close()
for what, cases in bad.items():
    print(f"DIFFERS {what}: {len(cases)} of {asked[what]}")
    for c in cases[:4]:
        print("   ", *(repr(x)[:300] for x in c), sep="\n      ")
print(f"{sum(asked.values())} questions, {sum(map(len, bad.values()))} answered differently; "
      f"a search takes {took[0]:.2f} ms in Python, {took[1]:.2f} in Rust")
sys.exit(bool(bad))
