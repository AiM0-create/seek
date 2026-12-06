"""Where everything Seek keeps is kept.

One rule borrowed from Search: a test run never touches the folders of the
browser somebody is actually using. Set SEEK_PROFILE to a directory and every
file -- settings, session, history, cookies, caches -- goes under it instead.
"""

import json
import os
import sqlite3
import threading
import time
from pathlib import Path


def _base(env, default):
    root = os.environ.get("SEEK_PROFILE")
    if root:
        return Path(root) / env
    return Path(os.environ.get(f"XDG_{env.upper()}_HOME", default)) / "seek"


CONFIG = _base("config", Path.home() / ".config")
DATA = _base("data", Path.home() / ".local/share")
CACHE = _base("cache", Path.home() / ".cache")
for _d in (CONFIG, DATA, CACHE):
    _d.mkdir(parents=True, exist_ok=True)

SESSION_FILE = DATA / "session.json"
HIDDEN_FILE = DATA / "hidden.json"
ZOOM_FILE = DATA / "zoom.json"
SETTINGS_FILE = CONFIG / "settings.json"
HISTORY_DB = DATA / "history.sqlite"


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, value):
    """Write atomically, so a crash mid-write never leaves half a file."""
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


ZOOM_MIN, ZOOM_MAX = 0.3, 3.0


class ZoomStore:
    """Each site's zoom, by host. A site at 100% isn't kept. With no path
    (a private window) nothing is written: it lasts as long as the window."""

    def __init__(self, path=None):
        self.path = path
        self._levels = None  # read the first time it's asked

    @property
    def levels(self):
        if self._levels is None:
            raw = read_json(self.path, {}) if self.path else {}
            self._levels = {}
            if isinstance(raw, dict):
                for host, z in raw.items():
                    if isinstance(host, str) and isinstance(z, (int, float)) and not isinstance(z, bool):
                        self._levels[host] = self.clamp(z)
        return self._levels

    @staticmethod
    def clamp(z):
        return round(min(ZOOM_MAX, max(ZOOM_MIN, float(z))), 2)

    def get(self, host):
        return self.levels.get(host or "", 1.0) if host else 1.0

    def set(self, host, z):
        """Remember `z` for `host`; returns the level kept."""
        z = self.clamp(z)
        if not host:
            return z
        if abs(z - 1.0) < 1e-6:
            if self.levels.pop(host, None) is None:
                return 1.0
        elif self.levels.get(host) == z:
            return z
        else:
            self.levels[host] = z
        if self.path:
            write_json(self.path, dict(sorted(self.levels.items())))
        return z


SEARCH_ENGINES = {
    "brave": "https://search.brave.com/search?q={}",
    "duckduckgo": "https://duckduckgo.com/?q={}",
    "google": "https://www.google.com/search?q={}",
    "startpage": "https://www.startpage.com/do/search?q={}",
    "kagi": "https://kagi.com/search?q={}",
}

DEFAULT_SETTINGS = {
    # A key from SEARCH_ENGINES, or any address with {} where the words go.
    "search_engine": "brave",
    # "left" or "right"
    "sidebar_side": "left",
    "sidebar_width": 232,
    # Minutes a background tab is left alone before it gives its page back.
    # 0 turns sleeping off.
    "sleep_after_minutes": 30,
    # Days between filter list refreshes.
    "adblock_refresh_days": 4,
    "block_third_party_cookies": True,
    "restore_session": True,
}


class Settings:
    def __init__(self):
        stored = read_json(SETTINGS_FILE, {})
        self.values = {**DEFAULT_SETTINGS, **stored}
        if stored != self.values:
            write_json(SETTINGS_FILE, self.values)

    def __getitem__(self, key):
        return self.values[key]

    def __setitem__(self, key, value):
        self.values[key] = value
        write_json(SETTINGS_FILE, self.values)

    def search_url(self, words):
        from urllib.parse import quote_plus
        engine = self.values.get("search_engine", "brave")
        template = SEARCH_ENGINES.get(engine, engine)
        if "{}" not in template:
            template = SEARCH_ENGINES["brave"]
        return template.replace("{}", quote_plus(words))


class History:
    """Every page visited, for the field's completions. Nothing leaves the machine."""

    def __init__(self, path=HISTORY_DB):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS visits ("
            " url TEXT PRIMARY KEY, title TEXT, count INTEGER, last REAL, typed INTEGER DEFAULT 0)"
        )
        self.db.commit()

    def visit(self, url, title="", typed=False):
        if not url or not url.startswith(("http://", "https://", "file://")):
            return
        with self.lock:
            self.db.execute(
                "INSERT INTO visits(url, title, count, last, typed) VALUES(?,?,1,?,?) "
                "ON CONFLICT(url) DO UPDATE SET count=count+1, last=excluded.last, "
                "title=CASE WHEN excluded.title!='' THEN excluded.title ELSE title END, "
                "typed=typed+excluded.typed",
                (url, title or "", time.time(), 1 if typed else 0),
            )
            self.db.commit()

    def set_title(self, url, title):
        if not title:
            return
        with self.lock:
            self.db.execute("UPDATE visits SET title=? WHERE url=?", (title, url))
            self.db.commit()

    def search(self, text, limit=8):
        """Pages matching every word, best first: often, recently, and typed."""
        words = [w for w in text.lower().split() if w]
        if not words:
            return []
        where = " AND ".join(["(lower(url) LIKE ? OR lower(title) LIKE ?)"] * len(words))
        args = []
        for w in words:
            args += [f"%{w}%", f"%{w}%"]
        now = time.time()
        with self.lock:
            rows = self.db.execute(
                f"SELECT url, title, count, last, typed FROM visits WHERE {where} "
                "ORDER BY last DESC LIMIT 400",
                args,
            ).fetchall()

        first = words[0]

        def score(row):
            url, title, count, last, typed = row
            age_days = (now - last) / 86400
            s = (count + 3 * typed) / (1 + age_days / 7)
            bare = url.split("://", 1)[-1].removeprefix("www.")
            if bare.startswith(first):
                s *= 8  # what you are typing is the start of this address
            s /= 1 + len(url) / 80  # shorter addresses are more likely meant
            return s

        rows.sort(key=score, reverse=True)
        return [(u, t) for u, t, *_ in rows[:limit]]

    def clear(self):
        with self.lock:
            self.db.execute("DELETE FROM visits")
            self.db.commit()


def download_path(folder, suggested):
    """Where a download goes in folder: its own name, or "name (2).ext" and
    so on if that is taken. Never outside folder."""
    folder = Path(folder)
    name = os.path.basename(suggested or "") or "download"
    if name in (".", ".."):
        name = "download"
    path = folder / name
    stem, suffix, n = path.stem, path.suffix, 2
    while path.exists():
        path = folder / f"{stem} ({n}){suffix}"
        n += 1
    return path
