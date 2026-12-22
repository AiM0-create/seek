"""Bringing things over from Brave, and from Chrome, Edge and Chromium,
which keep theirs the same way. No GTK.

Nothing here writes to the other browser's folder, follows a link out of it,
or touches passwords. A database is copied, with what was written last still
in its -wal file, and the copy is read."""

import json
import os
import shutil
import sqlite3
import stat
import struct
import tempfile
import time
from pathlib import Path

from .bookmarks import folder, item
from .history import page_key

BROWSERS = (
    ("Brave", (".config/BraveSoftware/Brave-Browser",
               ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser",
               "snap/brave/current/.config/BraveSoftware/Brave-Browser")),
    ("Chrome", (".config/google-chrome", ".var/app/com.google.Chrome/config/google-chrome")),
    ("Edge", (".config/microsoft-edge", ".var/app/com.microsoft.Edge/config/microsoft-edge")),
    ("Chromium", (".config/chromium", "snap/chromium/common/chromium",
                  ".var/app/org.chromium.Chromium/config/chromium")),
)
JSON_MOST = 64 << 20
HISTORY_MOST = 3000
TABS_MOST = 300
SINCE_1601 = 11644473600


class Profile:
    def __init__(self, browser, root, path, name):
        self.browser, self.root, self.path, self.name = browser, root, path, name
        self.key = f"{browser}/{path.name}"  # what was brought from it is remembered by


def _safe(root, path, most=None):
    """`path` if it's an ordinary file inside `root`, or None."""
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or most is not None and info.st_size > most:
            return None
        if not Path(path).resolve().is_relative_to(Path(root).resolve()):
            return None
    except OSError:
        return None
    return Path(path)


def _json(root, path):
    path = _safe(root, path, JSON_MOST)
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


def profiles(home=None):
    """Every profile of every browser there is, the usual one of each first."""
    home = Path(home or Path.home())
    out = []
    for browser, places in BROWSERS:
        # Every place it may be: a snap or Flatpak browser can leave an empty
        # folder where the ordinary one would keep its profiles.
        for place in places:
            if (home / place).is_dir():
                out += _profiles_in(browser, home / place, {p.key for p in out})
    return out


def _profiles_in(browser, root, taken):
    state = _json(root, root / "Local State")
    info = state.get("profile") if isinstance(state, dict) else None
    info = info if isinstance(info, dict) else {}
    names = info.get("info_cache") if isinstance(info.get("info_cache"), dict) else {}
    found = []
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []
    for p in folders:
        if p.name in ("Guest Profile", "System Profile") or not any((p / f).exists() for f in ("Bookmarks", "History")):
            continue
        meta = names.get(p.name)
        name = meta.get("name") if isinstance(meta, dict) else None
        found.append(Profile(browser, root, p, name if isinstance(name, str) and name else p.name))
        if found[-1].key in taken:
            found[-1].key += f" ({root})"  # the same browser, installed twice
    last = info.get("last_used")
    found.sort(key=lambda p: p.path.name != last)
    return found


def read_bookmarks(profile):
    """The bar's bookmarks at the top, then Other and Mobile as folders."""
    data = _json(profile.root, profile.path / "Bookmarks")
    roots = data.get("roots") if isinstance(data, dict) else None
    if not isinstance(roots, dict):
        return []

    def read(nodes, depth=0):
        out = []
        for n in nodes if isinstance(nodes, list) and depth < 64 else []:
            if not isinstance(n, dict):
                continue
            name = n.get("name") if isinstance(n.get("name"), str) else ""
            if n.get("type") == "folder":
                out.append(folder(name, read(n.get("children"), depth + 1)))
            elif isinstance(n.get("url"), str) and n["url"].startswith(("http://", "https://")):
                out.append(item(name, n["url"]))
        return out

    def under(key):
        root = roots.get(key)
        return read(root.get("children")) if isinstance(root, dict) else []

    out = under("bookmark_bar")
    for key, name in (("other", "Other"), ("synced", "Mobile")):
        if children := under(key):
            out.append(folder(name, children))
    return out


def count_bookmarks(nodes):
    return sum(count_bookmarks(n["children"]) if "children" in n else 1 for n in nodes)


def read_history(profile):
    """[(url, title, visits, when)], the latest first."""
    source = _safe(profile.root, profile.path / "History")
    if source is None:
        return []
    with tempfile.TemporaryDirectory(prefix="seek-import-") as tmp:
        copy = Path(tmp) / "History"
        try:
            shutil.copyfile(source, copy)
            for end in ("-wal", "-shm"):
                extra = _safe(profile.root, str(source) + end)
                if extra is not None:
                    shutil.copyfile(extra, str(copy) + end)
            db = sqlite3.connect(copy)
            try:
                rows = db.execute(
                    "SELECT url, title, visit_count, last_visit_time FROM urls WHERE hidden=0 AND visit_count>0 "
                    "ORDER BY last_visit_time DESC LIMIT ?", (HISTORY_MOST,)).fetchall()
            finally:
                db.close()
        except (OSError, sqlite3.Error):
            return []
    now = time.time()
    return [(u, t or "", n, min(now, max(0, when / 1e6 - SINCE_1601))) for u, t, n, when in rows
            if isinstance(u, str) and u.startswith(("http://", "https://")) and page_key(u)]


# -- open tabs --------------------------------------------------------------------

def _pages_file(profile):
    folder_ = profile.path / "Sessions"
    try:
        found = [p for p in folder_.iterdir() if p.name.startswith("Session_")]
        found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        found = []
    for p in [*found, profile.path / "Current Session"]:
        if _safe(profile.root, p, JSON_MOST):
            return p
    return None


def parse_session(data):
    """[(url, title, pinned)] in the order of the windows and their tabs, from
    a Chromium session file (SNSS): a log of commands, replayed."""
    if data[:4] != b"SNSS" or len(data) < 8:
        return []
    window_of, place, pages, chosen, pinned, kinds = {}, {}, {}, {}, {}, {}
    at = 8
    while at + 3 <= len(data):
        size, = struct.unpack_from("<H", data, at)
        body = data[at + 3:at + 2 + size]
        command = data[at + 2]
        at += 2 + size
        if size < 1 or len(body) < size - 1:
            break  # cut short: it was being written
        try:
            if command == 0:
                w, t = struct.unpack_from("<ii", body)
                window_of[t] = w
            elif command == 2:
                t, i = struct.unpack_from("<ii", body)
                place[t] = i
            elif command == 6:
                t, i, n = struct.unpack_from("<iii", body, 4)
                if not 0 <= n <= len(body) - 16:
                    continue
                url = body[16:16 + n].decode("utf-8", "replace")
                p = 16 + (n + 3 & ~3)
                title = ""
                if p + 4 <= len(body):
                    m, = struct.unpack_from("<i", body, p)
                    if 0 <= m * 2 <= len(body) - p - 4:
                        title = body[p + 4:p + 4 + m * 2].decode("utf-16-le", "replace")
                pages.setdefault(t, {})[i] = (url, title)
            elif command == 7:
                t, i = struct.unpack_from("<ii", body)
                chosen[t] = i
            elif command == 9:
                w, kind = struct.unpack_from("<ii", body)
                kinds[w] = kind
            elif command == 12:
                t, = struct.unpack_from("<i", body)
                pinned[t] = bool(body[4])
            elif command == 16:
                t, = struct.unpack_from("<i", body)
                pages.pop(t, None)
            elif command == 17:
                w, = struct.unpack_from("<i", body)
                for t in [t for t, x in window_of.items() if x == w]:
                    pages.pop(t, None)
        except (struct.error, IndexError):
            continue
    out = []
    for t in sorted(pages, key=lambda t: (window_of.get(t, 0), place.get(t, 0))):
        if kinds.get(window_of.get(t), 0) != 0 or not pages[t]:
            continue
        url, title = pages[t].get(chosen.get(t)) or pages[t][max(pages[t])]
        if url.startswith(("http://", "https://")):
            out.append((url, title, pinned.get(t, False)))
    return out[:TABS_MOST]


def read_tabs(profile):
    path = _pages_file(profile)
    if path is None:
        return []
    try:
        return parse_session(path.read_bytes())
    except OSError:
        return []


def survey(profile):
    """What there is to bring. Only reads."""
    return {"bookmarks": read_bookmarks(profile), "history": read_history(profile), "tabs": read_tabs(profile)}
