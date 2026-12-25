"""Where everything Seek keeps is kept.

One rule borrowed from Search: a test run never touches the folders of the
browser somebody is actually using. Set SEEK_PROFILE to a directory and every
file -- settings, session, history, cookies, caches -- goes under it instead.
"""

import copy
import json
import os
import unicodedata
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
    try:
        _d.chmod(0o700)  # sign-ins and history: nobody else's on this computer
    except OSError:
        pass

SESSION_FILE = DATA / "session.json"
HIDDEN_FILE = DATA / "hidden.json"
ZOOM_FILE = DATA / "zoom.json"
SETTINGS_FILE = CONFIG / "settings.json"
HISTORY_DB = DATA / "history.sqlite"
SYNC_BASE = DATA / "sync.base"   # what the computers last agreed on, encrypted as the folder's files are


on_trouble = None  # fn(text), once a file couldn't be written; the app says it
_unsaved = {}      # {path: (value, keep)}: what is still to be written
_copied = set()    # the files whose copy was made since Seek started


def _beside(path, what):
    return Path(f"{path}.{what}")


def read_json(path, default):
    """What was kept in path. A damaged file is put aside as .damaged, never
    written over, and the copy write_json made (keep) is read instead."""
    for p in (Path(path), _beside(path, "bak")):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            if p == Path(path):
                return default  # deleted, or never there
        except (OSError, ValueError, RecursionError) as e:
            print(f"seek: {p.name} can't be read: {e}")
            if p == Path(path):
                set_aside(p)
                # Else sync would take what is missing now for deleted, on the
                # other computers too: without this it joins them afresh.
                SYNC_BASE.unlink(missing_ok=True)
    return default


def set_aside(path):
    try:
        os.replace(path, _beside(path, "damaged"))
    except OSError:
        pass


def write_json(path, value, keep=False):
    """Write atomically, so a crash mid-write never leaves half a file. keep:
    it can't be had again, so it goes all the way to the disk, and the file as
    it was when Seek started stays beside it as .bak.

    A full disk loses nothing: False, and it's written with the next file that can be."""
    _unsaved[Path(path)] = (value, keep)
    try:
        for p, (v, k) in list(_unsaved.items()):
            try:
                _write(p, v, k)
            except (TypeError, ValueError):  # a mistake of Seek's own: not to be tried again
                del _unsaved[p]
                raise
            del _unsaved[p]
    except OSError as e:
        print(f"seek: {Path(path).name} not saved: {e.strerror}")
        if on_trouble is not None:
            on_trouble(f"Seek can't save: {e.strerror}")
        return False
    return True


def _write(path, value, keep):
    if keep and path not in _copied:
        _copied.add(path)
        bak = _beside(path, "bak.tmp")
        bak.unlink(missing_ok=True)
        try:
            os.link(path, bak)
            os.replace(bak, _beside(path, "bak"))
        except OSError:  # nothing there yet, or a disk without links
            pass
    tmp = _beside(path, "tmp")
    with open(tmp, "w", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
        if keep:
            f.flush()
            os.fsync(f.fileno())
    os.replace(tmp, path)


def forget_copies(path):
    """What was kept beside path goes too: it was cleared."""
    for what in ("bak", "damaged", "tmp"):
        _beside(path, what).unlink(missing_ok=True)


def like(value, default):
    """Whether a stored value is of the kind its default is."""
    if type(default) in (int, float):
        return type(value) in (int, float)
    return type(value) is type(default)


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
    # "left", "right", "top" or "bottom"
    "sidebar_side": "left",
    "sidebar_width": 232,
    # Minutes a background tab is left alone before it gives its page back.
    # 0 turns sleeping off.
    "sleep_after_minutes": 10,
    # What pages may hold, in MB, before the ones not used in the last minutes
    # sleep early. 0: they wait their time.
    "pages_recent_mb": 300,
    # Hosts whose tabs never sleep nor close by themselves (the site card).
    "awake_sites": [],
    # The share of the computer's memory open pages may hold, in percent.
    # Past it, tabs go to sleep before their time. 0: no limit.
    "pages_memory_percent": 25,
    # Days between filter list refreshes.
    "adblock_refresh_days": 4,
    "block_third_party_cookies": True,
    "restore_session": True,
    # "system", "light" or "dark"
    "theme": "system",
    # The frame as frosted glass over the wallpaper (glass.py), and how much of it, in percent.
    "glass": False,
    "glass_strength": 60,
    # Light pages are darkened while Seek is dark; the sites switched by hand
    # against what they measured, {host: darkened}.
    "darken_pages": False,
    "darken_sites": {},
    "smooth_scrolling": False,
    # Easier to see and follow (ease.py). "off", "red", "green", "blue" or "grey"; px, 0 leaves pages alone.
    "colour_help": "off",
    "smallest_text": 0,
    "underline_links": False,
    "strong_contrast": False,
    "less_motion": False,
    # Shift-click opens a link in a panel over the page.
    "peek": True,
    # Where a link goes, at the foot of the page while the pointer is on it.
    "status_line": True,
    # http:// pages are asked for over https:// first.
    "https_first": True,
    "block_ads": True,
    # "" is the desktop's own Downloads folder.
    "downloads_folder": "",
    # What comes from a site goes in its folder, {host: folder}; the rest is
    # sorted into Pictures, Videos... inside the Downloads folder, if wanted.
    "downloads_sites": {},
    "downloads_by_kind": False,
    # Passwords are in the desktop's keyring; the hosts never asked about.
    "fill_passwords": True,
    "save_passwords": True,
    "suggest_passwords": True,
    "passwords_never": [],
    # The version whose news was shown.
    "seen_version": "",
    # The row with back, forward, reload and the address, above the page. (It was "address_bar", off
    # unless asked for: what that says is no choice anybody made.)
    "show_address": True,
    # The bookmarks above the page.
    "bookmarks_bar": False,
    # A link opened behind its page goes in a group with it.
    "tab_memory": True,  # shown in a tab's row while the pointer rests on it
    "group_links": False,
    "camera": False,  # pages may ask for it
    "calls": "ask",  # a video call's link: "ask", "away" (another browser) or "here" (calls.py)
    # The language models connected (llm.py); their keys are in the keyring.
    "models": {},
    # A link from another app opens in a small window of its own, this big.
    "little_window": True,
    "little_size": [900, 640],
    # Hours a tab is left alone before it closes itself. 0: never.
    "close_after_hours": 0,
}


class Settings:
    def __init__(self):
        stored = read_json(SETTINGS_FILE, {})
        if not isinstance(stored, dict):
            stored = {}
        # A value of the wrong kind would stop Seek from starting.
        self.values = {**copy.deepcopy(DEFAULT_SETTINGS), **{k: v for k, v in stored.items() if like(v, DEFAULT_SETTINGS.get(k, v))}}
        self.first_run = not stored
        self.watchers = []  # fn(key), after a change
        if stored != self.values:
            write_json(SETTINGS_FILE, self.values, keep=True)

    def __getitem__(self, key):
        return self.values[key]

    def __setitem__(self, key, value):
        self.values[key] = value
        write_json(SETTINGS_FILE, self.values, keep=True)
        for fn in list(self.watchers):
            fn(key)

    def search_url(self, words):
        from urllib.parse import quote_plus
        engine = self.values.get("search_engine", "brave")
        template = SEARCH_ENGINES.get(engine, engine)
        if "{}" not in template:
            template = SEARCH_ENGINES["brave"]
        return template.replace("{}", quote_plus(words))


def download_path(folder, suggested):
    """Where a download goes in folder: its own name, or "name (2).ext" and
    so on if that is taken. Never outside folder."""
    folder = Path(folder)
    # No characters that can't be seen: one that turns the writing round makes
    # "gpj.desktop" read as a picture. No leading dot: it would be hidden.
    name = "".join(c for c in os.path.basename(suggested or "") if unicodedata.category(c) not in ("Cc", "Cf"))
    name = name.strip().lstrip(".") or "download"
    path = folder / name
    stem, suffix, n = path.stem, path.suffix, 2
    while path.exists():
        path = folder / f"{stem} ({n}){suffix}"
        n += 1
    return path
