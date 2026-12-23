"""The session file: what each window had open, read back without trusting it.

Pure Python, no GTK, so it can be tested anywhere. The format is the one
the GTK 3 Seek wrote (version 1) plus "folded"; anything missing gets a
default and anything malformed is dropped rather than raised.
"""

import base64
import binascii

from . import groups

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
    left = td.get("left")  # when it was last looked at; None if it isn't known
    if type(left) not in (int, float) or not 0 < left < 1e11:
        left = None
    return {"url": url, "title": _text(td.get("title")), "pinned": pinned, "home": home, "state": state, "left": left,
            "group": _text(td.get("group")) or None}


def _size(value):
    if (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in value)):
        return list(value)
    return list(DEFAULT_SIZE)


def _splits(value, places):
    """[(first tab, second tab, the first's share of the width)], by their
    places among the tabs kept. A tab is in one split at most."""
    out, used = [], set()
    for s in value if isinstance(value, list) else []:
        if not isinstance(s, list) or len(s) != 3 or type(s[0]) is not int or type(s[1]) is not int:
            continue
        a, b = places.get(s[0]), places.get(s[1])
        if a is None or b is None or a == b or used & {a, b} or type(s[2]) not in (int, float) or not 0 < s[2] < 1:
            continue
        used |= {a, b}
        out.append((a, b, s[2]))
    return out


def parse_window(wd, inner=False):
    """One window record with every key present, or None if it has no tabs."""
    if not isinstance(wd, dict):
        return None
    every = list(map(parse_tab, wd["tabs"])) if isinstance(wd.get("tabs"), list) else []
    tabs = [t for t in every if t is not None]
    # The rows of the window's other spaces: tabs, which was in front, splits.
    parked = [] if inner else [
        r for r in (parse_window(p, inner=True) for p in (wd["parked"] if isinstance(wd.get("parked"), list) else []))
        if r is not None and r["tabs"]]
    kept = [i for i, t in enumerate(every) if t is not None]
    if not tabs and not parked:
        return None
    known = groups.parse(wd.get("groups"))
    for t in tabs:
        if t["group"] not in known or known[t["group"]]["pinned"] != t["pinned"]:
            t["group"] = None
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
        "splits": _splits(wd.get("splits"), {was: now for now, was in enumerate(kept)}),
        "space": _text(wd.get("space")),
        "parked": parked,
        "groups": known,
    }


def parse_session(data):
    """The windows to restore from a loaded session.json (any JSON value)."""
    if not isinstance(data, dict) or not isinstance(data.get("windows"), list):
        return []
    return [w for w in map(parse_window, data["windows"]) if w is not None]


def row_record(space, tabs, active, splits=(), groups=()):
    """One space's row in a window, out of sight."""
    return {"space": space, "tabs": tabs, "active": active, "splits": [list(s) for s in splits],
            "groups": list(groups)}


def window_record(tabs, active, folded, size, splits=(), space="", parked=(), groups=()):
    """What save_session writes for one window."""
    return {
        "tabs": tabs,
        "active": active,
        "sidebar": not folded,  # still read by a GTK 3 Seek
        "size": list(size),
        "folded": bool(folded),
        "splits": [list(s) for s in splits],
        "space": space,
        "parked": list(parked),
        "groups": list(groups),
    }


def session_record(windows):
    return {"version": VERSION, "windows": windows}
