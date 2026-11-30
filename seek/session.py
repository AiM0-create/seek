"""The session file: what each window had open, read back without trusting it.

Pure Python, no GTK, so it can be tested anywhere. The format is the one
the GTK 3 Seek wrote (version 1) plus "folded"; anything missing gets a
default and anything malformed is dropped rather than raised.
"""

import base64
import binascii

VERSION = 1
DEFAULT_SIZE = (1280, 820)


def _text(value):
    return value if isinstance(value, str) else ""


def _state(value):
    """A base64 back/forward history, or None if it isn't one."""
    if not isinstance(value, str) or not value:
        return None
    try:
        base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None
    return value


def parse_tab(td):
    """One tab record, or None if there is nothing to open."""
    if not isinstance(td, dict):
        return None
    pinned = td.get("pinned") is True
    home = _text(td.get("home")) or None
    state = _state(td.get("state"))
    url = _text(td.get("url"))
    if pinned and home and state is None:
        url = home  # a put-down pin goes home
    if not url and state is None:
        return None
    return {"url": url, "title": _text(td.get("title")), "pinned": pinned, "home": home, "state": state}


def _size(value):
    if (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in value)):
        return list(value)
    return list(DEFAULT_SIZE)


def parse_window(wd):
    """One window record with every key present, or None if it has no tabs."""
    if not isinstance(wd, dict):
        return None
    tabs = [t for t in map(parse_tab, wd.get("tabs") or []) if t is not None] if isinstance(
        wd.get("tabs"), list) else []
    if not tabs:
        return None
    active = wd.get("active", 0)
    if not isinstance(active, int) or isinstance(active, bool):
        active = 0
    sidebar = wd.get("sidebar", True) is not False
    folded = wd.get("folded")
    if not isinstance(folded, bool):
        folded = not sidebar  # GTK 3 hid the column; GTK 4 folds it
    return {
        "tabs": tabs,
        "active": max(0, min(active, len(tabs) - 1)),
        "sidebar": sidebar,
        "size": _size(wd.get("size")),
        "folded": folded,
    }


def parse_session(data):
    """The windows to restore from a loaded session.json (any JSON value)."""
    if not isinstance(data, dict) or not isinstance(data.get("windows"), list):
        return []
    return [w for w in map(parse_window, data["windows"]) if w is not None]


def window_record(tabs, active, folded, size):
    """What save_session writes for one window."""
    return {
        "tabs": tabs,
        "active": active,
        "sidebar": not folded,  # still read by a GTK 3 Seek
        "size": list(size),
        "folded": bool(folded),
    }


def session_record(windows):
    return {"version": VERSION, "windows": windows}
