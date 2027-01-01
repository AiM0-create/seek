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
PYTHON = Path(os.environ.get("SEEK_PYTHON", ROOT.parent / "linux-python"))  # a checkout of the branch `python`
sys.path.insert(0, str(PYTHON))
TMP = Path(tempfile.mkdtemp())
os.environ["SEEK_PROFILE"] = str(TMP / "profile")
from seek import address, archive, boards, bookmarks, downloads, folders, groups, history, llm, loadqueue, memory, names, passwords, session, settings_index, sitecard, spaces, storage, sync, syncing  # noqa: E402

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

# -- bookmarks, boards, spaces
def a_bookmark(deep=0):
    if R.random() < 0.3 and deep < 4:
        return record({"id": lambda _: f"f{R.randrange(12)}", "title": lambda _: R.choice(["Home", "Work", "", "A & <b>"]),
                       "children": lambda d: [a_bookmark(d + 1) for _ in range(R.randrange(4))], "from": lambda _: R.choice("xy")}, deep)
    return record({"id": lambda _: f"b{R.randrange(40)}", "title": lambda _: R.choice(["News today", "Blue sky", "É't\"é", "", " x ", "a\nb"]),
                   "url": lambda _: R.choice(["https://", "http://www.", "ftp://"]) + R.choice(["a.com", "b.org/x?q=1&r='2'", "news.net/", "É.de"]),
                   "from": lambda _: R.choice("xy")})


def whole(nodes, seen):
    """As Seek keeps it: no id twice."""
    out = []
    for n in nodes:
        if n["id"] not in seen:
            seen.add(n["id"])
            out.append({**n, "children": whole(n["children"], seen)} if "children" in n else n)
    return out


def plain(nodes):
    return [[n["title"], plain(n["children"]) if "children" in n else n["url"], n.get("from")] for n in nodes]


def two(nodes):
    return [[n["title"], two(n["children"]) if "children" in n else n["url"]] for n in nodes]


def marks_of(tree):
    (TMP / "b.json").write_text(json.dumps(tree))
    return bookmarks.Bookmarks(TMP / "b.json")


bookmarks.time.time, clock = lambda: 7, bookmarks.time.time
for _ in range(2500):
    tree, more = ([a_bookmark() for _ in range(R.randrange(8))] for _ in range(2))
    b, text, url = marks_of(tree), R.choice(["ne", "a.com", "blue s", "É", "https://www.a", "x", "org b"]), R.choice(["http://a.com", "https://b.org/x?q=1&r='2'", ""])
    found, one = b.search(text, 9), b.find(url)
    first = [found, one and one["title"], [n["title"] for n in b.home()], b.merge(more, "x"), plain(b.tree), b.to_html()]
    first.append(plain(bookmarks.from_html(first[-1])))
    b.drop_from("x")
    same("marks", [*first, plain(b.tree)], tree, text, url, more)
    tree = whole(bookmarks._checked(tree), set())
    ids = [n["id"] for n, _p, _l in marks_of(tree).walk()] + ["none"]
    b, node, into, before = marks_of(tree), R.choice(ids), R.choice([None, *ids]), R.choice([None, *ids])
    n, i = b.by_id(node), b.by_id(into)
    if n is not None and (i is None or bookmarks.is_folder(i)):
        done, after = b.move(n, i, b.by_id(before)), json.loads(json.dumps(b.tree))
        back = b.remove(b.by_id(node))
        gone = json.loads(json.dumps(b.tree))
        back()
        same("shift", [done, after, gone, True, b.tree], tree, node, i and into, before if b.by_id(before) else None)
bookmarks.time.time = clock
HTML = ["<DL><p>", "</DL><p>", "<DT><H3 X='1'>", "</H3>", "Name", " & ", "&amp;", "&#39;", '<A HREF="https://a.com/?a=1&amp;b=2" ADD_DATE="1">', "</A>",
        "<a href=http://b.com>", "<!-- <a> -->", "<b>", "\n", "<A>", "<HR>", "<a href='ftp://x'>"]
for _ in range(4000):
    t = "".join(R.choice(HTML) for _ in range(R.randrange(20)))
    same("html", two(bookmarks.from_html(t)), t)
KEY = "0123456789abcdef" * 2


def a_board(_=0):
    return record({"id": lambda _: R.choice("ab"), "title": lambda _: R.choice(["", "T"]), "items": several(lambda _: record({
        "id": lambda _: R.choice("xyz"), "kind": lambda _: R.choice(["link", "video", "picture", "note", "?"]), "url": lambda _: R.choice(["https://a.com", "x", "file:///a"]),
        "title": lambda _: "t", "note": lambda _: "n", "pic": lambda _: R.choice([KEY, KEY + ".png", KEY + ".PNG", KEY + "/x", ""]),
        "w": lambda _: R.randrange(-1, 5), "h": lambda _: R.choice([5, 200000, 1.5]), "when": lambda _: R.choice([5, 5.5])})),
        "skin": lambda _: R.choice([["blue", "dots"], ["", "?"], ["x"]])})


for _ in range(2000):
    data = R.choice([anything(), [R.choice([a_board(), anything()]) for _ in range(R.randrange(4))]])
    same("boards", boards._checked(data), data)
    data = R.choice([anything(), record({"spaces": several(lambda _: record({"id": lambda _: R.choice("abc"), "name": lambda _: R.choice([" ", "Work", "é" * 60]),
                     "icon": lambda _: R.choice([*spaces.ICONS, "x"]), "colour": lambda _: R.randrange(-1, 8), "profile": lambda _: R.choice(["", KEY, KEY[::-1], "x"])})),
                     "gone": lambda _: [R.choice([KEY, KEY[::-1], "../x", 5]) for _ in range(3)]})])
    had, gone = spaces.parse(data)
    same("spaces", {"spaces": [x.record() for x in had], "gone": gone}, data)
    t = R.choice(["https://www.youtube.com/watch?v=", "https://youtu.be/", "https://m.youtube.com/shorts/", "https://music.youtube.com/watch?a=1&v=", "https://vimeo.com/",
                  "https://youtube.com/embed", "http://youtube-nocookie.com/live/"]) + R.choice(["dQw4w9WgXcQ", "12345", "", "abc", "1234567/x", "a b c d e", "_-_-_-_"])
    same("video", [boards.youtube(t), boards.kind_of(t)], t)

# -- what computers agree on
VALUES = [None, "a", "it's", 'say "a"', "é\u200b\u00a0", 1, 1.0, 0.5, 1e-7, 1e20, True, False, ["a", 2], {"title": "x", "in": "root"}, {"in": "root", "title": "x"}]


def an_item():
    return R.choice([[R.choice(VALUES), R.choice([0, 5, 5.0, 7.25, 1000, -1]), R.choice(["me", "you", ""])], anything()]) if R.random() < 0.2 else [
        R.choice(VALUES), R.choice([0, 5, 7.25, 1000]), R.choice(["me", "you"])]


KEYS = [f"{p}{n}" for p in ("bm:", "order:", "pw:", "set:", "new:") for n in range(7)]
for _ in range(5000):
    a, b = [syncing.valid({"k": an_item()}).get("k", ["a", 1, "me"]) for _ in range(2)]
    same("beats", syncing.beats(a, b), a, b)
    kinds = R.sample(list(syncing.KINDS), R.randrange(4))
    current = [[k, {x: R.choice(VALUES[1:]) for x in KEYS if x.startswith(syncing.KINDS[k]) and R.random() < R.choice([0, 0.8])}] for k in kinds]
    maps = [{k: an_item() for k in KEYS if R.random() < 0.6} for _ in range(R.randrange(1, 4))]
    joined, now_ = R.sample(list(syncing.KINDS), R.randrange(4)), R.choice([3.5, 900.5, 4e7 + 0.5])
    all_ = syncing.agree(dict(current), syncing.valid(maps[0]), joined, [syncing.valid(m) for m in maps[1:]], "me", now_)
    same("agree", [all_, [syncing.live(all_, k) for k in syncing.KINDS]], current, maps[0], joined, maps[1:], now_)
for _ in range(3000):
    items = {}
    for n in range(R.randrange(9)):
        items[f"bm:{n}"] = R.choice([{"title": f"T{n % 3}", "in": R.choice(["root", "9", *"01234567"])}, record({"title": lambda _: "x", "in": lambda _: "1",
                                    "url": lambda _: R.choice(["https://a.com", "https://b.com", "x"]), "from": lambda _: "z"})])
        items[f"order:{R.choice(['root', *'0123'])}"] = R.sample(["0", "1", "2", "3", "4", 5, "1"], 4)
    if any(isinstance(v, dict) and isinstance(v.get("in"), (list, dict)) for v in items.values()):
        continue
    tree, mine = syncing.grown(items), bookmarks._checked([a_bookmark() for _ in range(4)])
    mine = [{"id": f"m{i}", "title": R.choice(["T0", "T1", "x"]), **R.choice([{"children": []}, {"url": "https://a.com"}])} for i in range(5)]
    was = json.loads(json.dumps(mine))
    syncing.adopt(mine, tree)
    same("grown", [tree, syncing.flat(tree), mine], items, was)
    maps = [R.choice([anything(), record({"visits": lambda _: {R.choice("abcd"): R.choice([[R.choice(["", "A", "B"]), R.choice([1, 2.5, 0]), R.choice([5, 9.5, 20])], anything()]) for _ in range(5)},
                                          "gone": lambda _: {R.choice("abcd"): R.choice([5, 9.5, -1, "x"]) for _ in range(2)},
                                          "cleared": lambda _: [R.choice([[1, 5], [1.0, 5], [6, 9.5], [1], "x"]) for _ in range(2)]})]) for _ in range(3)]
    want = syncing.visits(maps)
    want["cleared"].sort(key=lambda c: (c[1], c[0]))
    if not any(type(x) is float and x.is_integer() for c in want["cleared"] for x in c) and "[1.0, 5]" not in json.dumps(maps):
        same("visits", want, maps)


# -- a row of tabs and its groups
class T:
    pair = None

    def __init__(self, id, pinned, group):
        self.id, self.pinned, self.group, self.both = id, pinned, group, (self,)


class Two:
    def __init__(self, a, b):
        self.a, self.b = a, b
        a.pair = b.pair = self
        a.both = b.both = (a, b)

    def other(self, t):
        return self.b if t is self.a else self.a


def a_row(kinds, seed):
    r, gs = random.Random(seed), {g: groups.Group(g, 0, g in "FG", g in kinds, g) for g in "fgFG"}
    tabs = [T(i, p, gs[r.choice("FG" if p else "fg")] if r.random() < 0.6 else None) for i, p in enumerate(sorted((r.random() < 0.3 for _ in range(r.randrange(1, 9))), reverse=True))]
    tabs = groups.arranged(tabs)
    for a, b in zip(tabs[::2], tabs[1::2]):
        if a.group is b.group and a.pinned == b.pinned and not (a.pinned and a.group is None) and r.random() < 0.5:
            Two(a, b)
    return tabs


def told(tabs):
    return tabs and [[t.id, t.group and t.group.id] for t in tabs]


for i in range(6000):
    folded = R.sample("fgFG", R.randrange(4))
    tabs = a_row(folded, i)
    if i % 3 == 0:
        for t in tabs:
            t.pinned = t.pinned and t.group is not None
    n, tab = R.randrange(10), R.randrange(len(tabs))
    tid = tabs[tab].id

    def again():
        ts = a_row(folded, i)
        if i % 3 == 0:
            for t in ts:
                t.pinned = t.pinned and t.group is not None
        return ts, ts[tab]

    ask_ = [[t.id, t.pinned, t.group and t.group.id, [x.id for x in t.both]] for t in tabs]
    sites = lambda t: [None, "g", "s", "t"][t.id % 4]  # noqa: E731
    mixed = [t for t in tabs]
    R.shuffle(mixed)
    ts, t = again()
    same("row", [told(groups.arranged(ts)), told(groups.together(ts)), [x.id for x in groups.lines(ts, t)], told(groups.put(ts, t, n)),
                 told(groups.put_out(*again())), told(groups.stepped(*again(), 1)), told(groups.stepped(*again(), -1)),
                 [[name, g and g.id, [x.id for x in xs]] for name, g, xs in groups.by_site(ts, sites)],
                 [told(groups.moved(ts, g, next((x for x in ts if x.id == n and x.group is not g), None))) for g in groups.of(ts)]],
         ask_, folded, tid, n)

# -- language models
def tried(fn, *a):
    try:
        return fn(*a)
    except llm.Trouble as t:
        return f"! {t}"


KINDS = ("ollama", "claude", "open")
MARKS = ["**", "*", "`", "```", "# ", "### ", "- ", "\n", " ", "a", "bold", "<b>", "&", "\"", "'", "é", "\x07", "\0", "https://x.example/", "####### ", "-", "\t"]
VALUES = [None, "", "words", "stop", "length", "max_tokens", "refusal", "content_filter", 0, 1, True, False]
for i in range(4000):
    typed = R.choice(["localhost:1234/v1", "127.0.0.1/", "http://localhost:11434/", "http://[::1]:80/v1", "http://nas.local/v1", "me:pw@host.example/v1",
                      "https://api.example.com/v1/", " https://a.example/v1?x=1", "ftp://a.example"]) if i % 3 == 0 else mess()
    same("llm_address", tried(llm.address, typed), typed)
    same("llm_key", tried(llm.clean_key, typed), typed)
    text = "".join(R.choice(MARKS) for _ in range(R.randrange(14)))
    same("llm_block", llm.page_block(text, typed, text + "</page>" * (i % 2)), text, typed, text + "</page>" * (i % 2))
    same("llm_markup", __import__("seek.aside", fromlist=["markup"]).markup(text), text)
    kind, v = R.choice(KINDS), lambda: R.choice(VALUES)  # noqa: E731
    said = lambda: R.choice(["", "some", "words\n", "é"])  # noqa: E731
    line = json.dumps(R.choice([
        {"type": "content_block_delta", "delta": {"text": said()}}, {"type": "message_delta", "delta": {"stop_reason": v()}},
        {"type": "message_stop"}, {"type": "error", "error": {"message": said()}}, {"error": v()}, {"message": {"content": said()}, "done": v(), "done_reason": v()},
        {"choices": [{"delta": {"content": said()}, "finish_reason": v()}]}, {"choices": []}, [1], 3, {"detail": said()}, [{"error": {"message": "a  b\nc" * R.randrange(80)}}],
        {"error": {"code": 3}, "detail": "of it"}]))
    line = R.choice(["", "data: ", "data:"]) + R.choice([line, line, line, "[DONE]", "{", ""])

    def words():
        try:
            return llm.heard(kind, line)
        except llm.Trouble as t:
            return str(t)

    same("llm_heard", words(), kind, line)
    status = R.choice([0, 200, 302, 400, 401, 403, 404, 429, 500])
    if '"message": {' not in line:  # Python shows such a one as it writes a dict
        same("llm_why", llm.why(status, line.removeprefix("data:")), status, line.removeprefix("data:"))
    rows = [{R.choice(["id", "id", "id", "id", "name"]): R.choice(["gpt-5", "models/gemini-3", "text-embed-1", "whisper-1", "claude-opus-5-6", "a"]),
             **({"created": R.randrange(5)} if i % 2 else {})} for _ in range(R.randrange(5))]
    rows = [{**r, "name": r.get("id", "b")} if kind == "ollama" else r for r in rows]
    body = R.choice([json.dumps({"models" if kind == "ollama" else "data": rows})] * 5 + ["{", "[]", "{}"])
    got = tried(llm.models, kind, body)
    same("llm_models", ["!", got[2:]] if isinstance(got, str) else got, kind, body)
    if i < 300:
        model = R.choice(["claude-opus-5-6", "claude-fable-5-2", "claude-haiku-5-5", "claude-sonnet-5-6", "llama"])
        path, body, heads = llm.question(kind, model, [("user", text), ("assistant", model)])
        same("llm_ask", [path, body, heads, llm.headers(kind, text)], kind, model, text)

# -- sync's files, each side reading the other's
for i in range(4):
    phrase = sync.new_phrase() if i else "  Some WORDS l0o1 "
    same("derive", sync.derive(phrase, f"salt {i}".encode()).hex(), phrase, f"salt {i}")
    key, value, f = sync.derive(phrase, b"salt"), {"é": [i, 1.5, None, "words" * 20000 * i]}, TMP / f"{i}.seek"
    f.write_bytes(sync.seal(key, value, f.name))
    same("unseal", value, phrase, str(f), f.name)
    same("unseal", None, phrase, str(f), "another.seek")
    ask("seal", phrase, str(f), f.name, value)
    asked["seal"] = asked.get("seal", 0) + 1
    if sync.unseal(key, f.read_bytes(), f.name) != value:
        bad.setdefault("seal", []).append((phrase, value, "not read"))
NAMES = [*sync.SHARED, "downloads_folder", "nonsense"]
for i in range(3000):
    name, value = R.choice([n for n in NAMES if n in storage.DEFAULT_SETTINGS]), R.choice([True, "", "kagi", "left", "dark", "https://x.example/?q={}", "https://x.example/", [], ["a"], [1], {}, {"a": True}, {"a": 1}, 1, None])
    same("fits", bool(sync.fits(name, value)), name, value)
    host, user = mess(3), mess(4) + R.choice(["", "😀", '"', "\\", "\x7f", "\n"])
    same("account", "pw:" + json.dumps([host, user]), host, user)
    same("place", passwords.place(host), host)
    same("bare_phrase", "-".join(__import__("re").findall(".{1,6}", sync.plain(user))), user)
    cells = ["name", "url", "username", "password", "https://a.example/", "http://b.example/x", "me", "pw,1", 'q"', "", " URL ", "Login_URI", "é"]
    text = "\ufeff" * (i % 2) + "url,username,password\n" * (i % 5 > 0)
    for _ in range(R.randrange(5)):
        text += ",".join(R.choice([c, '"' + c.replace('"', '""') + '"']) for c in R.sample(cells, R.randrange(2, 5))) + R.choice(["\n", "\r\n"])
    got = passwords.from_csv(text)
    same("csv", got and [[list(r[:4]) for r in got[0]], got[1]], text)
for i in range(25):  # a folder both have passed over
    shared = TMP / f"shared{i}"
    shared.mkdir()
    folder, phrase, key = sync.set_up(str(shared))
    now, states, devices = 1.8e9, {}, ("a" * 16, "b" * 16)
    for turn in range(6):
        me = devices[turn % 2]
        tree = [{"id": f"{me[0]}{n}", "title": f"T{n}", "url": f"https://site{n}.example/"} for n in range(R.randrange(4))]
        settings = {"set:theme": R.choice(["dark", "light"]), "set:peek": R.random() < 0.5}
        visits = {f"https://p{n}.example/": [f"P{n}", n + 1, now - R.randrange(1000)] for n in range(R.randrange(4))} if R.random() < 0.8 else None
        state = states.get(me, {})
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        here = {"name": "one", "tree": bookmarks._checked(tree), "current": {"settings": settings}, "history": visits}
        out = sync.exchange(folder, key, me, here, state, now, False)
        for p in folder.iterdir():
            p.unlink()
        for name, data in before.items():
            (folder / name).write_bytes(data)
        want = [{k: v for k, v in out.items() if k not in ("visits", "drop")}, out["visits"], out["drop"]]
        got = ask("exchange", str(shared), phrase, "one", me, tree, settings, visits, state, now)
        asked["exchange"] = asked.get("exchange", 0) + 1
        flat_ = lambda x: json.dumps([{**x[0], "joined": sorted(x[0]["joined"])}, x[1], sorted(x[2])], sort_keys=True)  # noqa: E731
        if not isinstance(got, list) or flat_(got) != flat_(want):
            bad.setdefault("exchange", []).append((turn, [(a, b) for a, b in zip(json.loads(flat_(want)) + [visits], json.loads(flat_(got)) + [visits]) if a != b or a is visits]))
        states[me] = out and {k: v for k, v in out.items() if k not in ("visits", "drop")}
        now += R.choice([5, 700])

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
