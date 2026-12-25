"""Every page visited, for the field's completions and seek://history.
Nothing leaves the machine. SQLite, and no GTK.

Ranked as Search does: how well an address fits what was typed, times the
logarithm of how often and how lately it, and everything under it, was
visited. So a visit deep in a site counts for its home page as well."""

import contextlib
import math
import re
import sqlite3
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from . import storage
from .address import nearly

KEEP = 2000       # pages remembered
SLACK = 250       # more than that, before the least used are dropped
FADE_DAYS = 30    # a visit counts e times less for each of these
DAY = 86400
ENOUGH = 3        # fewer found than this, and slips of the finger are forgiven


def page_key(url):
    """The page an address is of: no user name, password or fragment, the
    scheme and host in small letters. None for what isn't kept."""
    try:
        p = urlsplit(url or "")
        host, port = p.hostname, p.port
    except ValueError:
        return None
    if p.scheme == "file":
        return urlunsplit(("file", "", p.path, "", ""))
    if p.scheme not in ("http", "https") or not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    return urlunsplit((p.scheme, host + (f":{port}" if port else ""), p.path or "/", p.query, ""))


def bare(url):
    return re.sub(r"^[a-z]+://(www\.)?", "", url, flags=re.I)


def trails(address):
    """host, host/a, host/a/b, then the whole of it."""
    path = address.split("?", 1)[0].rstrip("/")
    parts = path.split("/")
    out = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    if address.rstrip("/") != out[-1]:
        out.append(address.rstrip("/"))
    return out


def near(words, address, title):
    """Whether every word is there but for a slip or two (address.nearly)."""
    text = re.split(r"[^\w]+", f"{title} {address}")
    return all(any(nearly(w, s) for s in text if s) for w in words)


def fit(typed, words, address, title):
    """4: the address starts with it; 3: a word of the host does; 2: every
    word starts a word; 1: every word is somewhere; 0: no."""
    if address.startswith(typed):
        return 4
    host = address.split("/", 1)[0]
    if any(part.startswith(typed) for part in re.split(r"[.\-:]", host)):
        return 3
    if len(typed) < 3:
        return 0
    text = f"{title} {address}"
    if not all(w in text for w in words):
        return 0
    starts = re.split(r"[^\w]+", text)
    return 2 if all(any(s.startswith(w) for s in starts) for w in words) else 1


class History:
    def __init__(self, path=None):
        self.lock = threading.Lock()
        self.path = path or storage.HISTORY_DB
        try:
            self.db = self._open()
        except sqlite3.DatabaseError as e:
            print(f"seek: history can't be read: {e}")
            if isinstance(e, sqlite3.OperationalError):  # locked, or no room: nothing wrong with the file
                self.path = ":memory:"
            else:
                storage.set_aside(self.path)
            self.db = self._open()
        self._places = None  # [(url, address, title, lowercase title, popularity)], made when asked for
        self.on_change = None
        self.on_forget = None  # fn(urls deleted, or None, since): for the other computers (sync.py)

    def _open(self):
        db = sqlite3.connect(self.path, check_same_thread=False)
        try:
            db.execute(
                "CREATE TABLE IF NOT EXISTS visits ("
                " url TEXT PRIMARY KEY, title TEXT, count INTEGER, last REAL, typed INTEGER DEFAULT 0)"
            )
            db.execute("SELECT * FROM visits ORDER BY last LIMIT 1").fetchall()  # reads all of it: it's small
            db.commit()
        except sqlite3.Error:
            db.close()
            raise
        return db

    @contextlib.contextmanager
    def _writing(self):
        """Changes to the file, all or none. A full disk costs a visit, not the page's own work."""
        with self.lock:
            try:
                with self.db:
                    yield
            except sqlite3.Error as e:
                print(f"seek: history not written: {e}")

    def _scrub(self):
        """Deleted rows would stay readable in the file."""
        with self._writing():
            self.db.execute("VACUUM")

    def _changed(self):
        self._places = None
        if self.on_change is not None:
            self.on_change()

    def visit(self, url, title="", typed=False):
        url = page_key(url)
        if url is None:
            return
        with self._writing():
            self.db.execute(
                "INSERT INTO visits(url, title, count, last, typed) VALUES(?,?,1,?,?) "
                "ON CONFLICT(url) DO UPDATE SET count=count+1, last=excluded.last, "
                "title=CASE WHEN excluded.title!='' THEN excluded.title ELSE title END, "
                "typed=typed+excluded.typed",
                (url, title or "", time.time(), 1 if typed else 0),
            )
            if self.db.execute("SELECT count(*) FROM visits").fetchone()[0] > KEEP + SLACK:
                self._prune()
        self._changed()

    def _prune(self):
        now = time.time()
        rows = self.db.execute("SELECT url, count, last FROM visits").fetchall()
        rows.sort(key=lambda r: r[1] * math.exp(-(now - r[2]) / DAY / FADE_DAYS), reverse=True)
        self.db.executemany("DELETE FROM visits WHERE url=?", [(r[0],) for r in rows[KEEP:]])

    def set_title(self, url, title):
        url = page_key(url)
        if not title or url is None:
            return
        done = None
        with self._writing():
            done = self.db.execute("UPDATE visits SET title=? WHERE url=? AND title!=?", (title, url, title))
        if done is not None and done.rowcount:
            self._changed()

    def merge(self, rows):
        """Visits from another browser, [(url, title, count, when)]. The
        larger count is kept, not the sum, so bringing them twice changes
        nothing. -> how many pages are new."""
        new = 0
        with self._writing():
            for url, title, count, when in rows:
                key = page_key(url)
                if key is None:
                    continue
                known = self.db.execute("SELECT 1 FROM visits WHERE url=?", (key,)).fetchone()
                new += known is None
                self.db.execute(
                    "INSERT INTO visits(url, title, count, last, typed) VALUES(?,?,?,?,0) "
                    "ON CONFLICT(url) DO UPDATE SET count=max(count, excluded.count), last=max(last, excluded.last), "
                    "title=CASE WHEN title='' THEN excluded.title ELSE title END",
                    (key, title or "", max(1, int(count)), when))
            self._prune()
        self._changed()
        return new

    # -- for the field --------------------------------------------------------

    def _ranked(self):
        if self._places is not None:
            return self._places
        now = time.time()
        with self.lock:
            rows = self.db.execute("SELECT url, title, count, last FROM visits").fetchall()
        popular, homes, known = {}, {}, set()
        for url, _title, count, last in rows:
            address = bare(url).lower()
            weight = count * math.exp(min(0, last - now) / DAY / FADE_DAYS)
            for trail in trails(address):
                popular[trail] = popular.get(trail, 0) + weight
            host = address.split("/", 1)[0]
            if address.rstrip("/") == host:
                known.add(host)
            elif url.startswith("http"):
                scheme, rest = url.split("://", 1)
                homes[host] = f"{scheme}://{rest.split('/', 1)[0].split('?', 1)[0]}/"
        rows = [(u, t or "") for u, t, *_ in rows] + [(u, "") for h, u in homes.items() if h not in known]
        self._places = [(u, a := bare(u).lower(), t, t.lower(), popular.get(a.rstrip("/"), 0)) for u, t in rows]
        return self._places

    def search(self, text, limit=8):
        """[(url, title)] for what was typed, best first; the shorter
        address first where two are as good."""
        typed = bare(text.strip().lower())
        words = typed.split()
        if not words:
            return []
        found = []
        for url, address, title, low, popularity in self._ranked():
            f = fit(typed, words, address, low)
            if f:
                found.append((-f * math.log(2 + popularity), len(url), url, title))
        if len(found) < ENOUGH and len(typed) >= 4:
            seen = {f[2] for f in found}
            found += [(-0.5 * math.log(2 + p), len(u), u, t) for u, a, t, low, p in self._ranked()
                      if u not in seen and near(words, a, low)]
        found.sort()
        return [(u, t) for *_, u, t in found[:limit]]

    def visits(self, host):
        """How often a site was visited, lately counting for more."""
        return next((p for _u, a, _t, _l, p in self._ranked() if a.rstrip("/") == host), 0)

    def searches(self, site, text="", limit=5):
        """What was searched for on a site (address.Site), latest first."""
        out = []
        for url, _title, _last in self.entries(site.host.split(".", 1)[0]):
            words = site.query_of(url)
            if words and len(words) <= 200 and words not in out and text.lower() in words.lower():
                out.append(words)
                if len(out) == limit:
                    break
        return out

    # -- for seek://history -----------------------------------------------------

    def entries(self, text="", limit=None):
        """[(url, title, last)], latest first, with every word of text."""
        words = text.lower().split()
        with self.lock:
            rows = self.db.execute("SELECT url, title, last FROM visits ORDER BY last DESC").fetchall()
        out = [r for r in rows if all(w in f"{r[1]} {r[0]}".lower() for w in words)]
        return out if limit is None else out[:limit]

    def table(self):
        """{url: [title, count, last]}."""
        with self.lock:
            rows = self.db.execute("SELECT url, title, count, last FROM visits").fetchall()
        return {u: [t or "", c, last] for u, t, c, last in rows}

    def delete(self, urls, here=True):
        """`here` False: another computer's doing, which it needn't hear of."""
        with self.lock:
            self.db.executemany("DELETE FROM visits WHERE url=?", [(u,) for u in urls])
            self.db.commit()
        if not here:
            self._scrub()
        if here and self.on_forget is not None:
            self.on_forget(urls, 0)
        self._changed()

    def clear(self, since=None):
        """Forget everything, or what was last visited after `since`."""
        with self.lock:
            self.db.execute("DELETE FROM visits WHERE last>=?", (since or 0,))
            self.db.commit()
        self._scrub()
        if self.on_forget is not None:
            self.on_forget(None, since or 0)
        self._changed()


def day_name(when, now=None):
    """Today, Yesterday, Monday, or Monday 14 December 2026."""
    now = time.time() if now is None else now
    day, today = time.localtime(when), time.localtime(now)
    noon = lambda t: time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 12, 0, 0, 0, 0, -1))  # noqa: E731
    ago = round((noon(today) - noon(day)) / DAY)
    if ago <= 0:
        return "Today"
    if ago == 1:
        return "Yesterday"
    if ago < 7:
        return time.strftime("%A", day)
    return time.strftime(f"%A {day.tm_mday} %B" + ("" if day.tm_year == today.tm_year else " %Y"), day)
