"""Spaces: rows of tabs that take turns in a window (spaces.json), and which
profile each uses. A profile is what sites know you by, and what is
remembered: cookies and sign-ins, site data, history, bookmarks and zoom.
Spaces may share one. Settings and passwords are the same everywhere. No GTK.

The first space and its profile (the one named "") are what there was before
spaces, left where it was."""

import re
import shutil
import uuid

from . import storage

FILE = storage.DATA / "spaces.json"
FOLDER = "profiles"  # under the data and cache folders: one folder a profile
HOME = "home"
COLOURS = ("None", "Blue", "Green", "Orange", "Red", "Violet")
ICONS = ("user-home", "x-office-document", "computer", "utilities-terminal", "applications-science", "x-office-calendar",
         "mail-unread", "accessories-dictionary", "applications-graphics", "camera-photo", "video-x-generic", "audio-x-generic",
         "applications-games", "emoji-food", "emoji-nature", "airplane-mode", "system-users", "starred")
_KEY = re.compile(r"[0-9a-f]{32}")


def folders(key):
    """(data, cache) of a profile."""
    if not key:
        return storage.DATA, storage.CACHE
    if not _KEY.fullmatch(key):
        raise ValueError(key)
    return storage.DATA / FOLDER / key, storage.CACHE / FOLDER / key


class Space:
    def __init__(self, id, name, icon=ICONS[1], colour=0, profile=""):
        self.id, self.name, self.icon, self.colour, self.profile = id, name, icon, colour, profile

    def record(self):
        return {"id": self.id, "name": self.name, "icon": self.icon, "colour": self.colour, "profile": self.profile}


def parse(stored):
    """([Space], profiles still to be cleared away), without trusting the file."""
    stored = stored if isinstance(stored, dict) else {}
    out = {}
    for r in stored.get("spaces") if isinstance(stored.get("spaces"), list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not r["id"]:
            continue
        profile = r.get("profile", "")
        if profile != "" and not (isinstance(profile, str) and _KEY.fullmatch(profile)):
            continue  # whose sign-ins it had isn't known: not anyone else's
        colour = r.get("colour")
        name = r["name"].strip()[:40] if isinstance(r.get("name"), str) else ""
        out[r["id"]] = Space(r["id"], name or "Space", r["icon"] if r.get("icon") in ICONS else ICONS[1],
                             colour if type(colour) is int and 0 <= colour < len(COLOURS) else 0, profile)
    if not out:
        out = {HOME: Space(HOME, "Home", ICONS[0])}
    used = {s.profile for s in out.values()}
    gone = stored.get("gone") if isinstance(stored.get("gone"), list) else []
    return list(out.values()), [k for k in gone if isinstance(k, str) and _KEY.fullmatch(k) and k not in used]


class Spaces:
    def __init__(self, path=FILE):
        self.path = path
        self.list, self._gone = parse(storage.read_json(path, None))
        self.watchers = []
        for key in self._gone:  # deleted last time, while WebKit still had it open
            for folder in folders(key):
                shutil.rmtree(folder, ignore_errors=True)
        if self._gone:
            self._gone = []
            self._save()

    def _save(self):
        storage.write_json(self.path, {"spaces": [s.record() for s in self.list], "gone": self._gone}, keep=True)

    def changed(self):
        self._save()
        for fn in list(self.watchers):
            fn()

    @property
    def several(self):
        return len(self.list) > 1

    def get(self, id):
        return next((s for s in self.list if s.id == id), None)

    def using(self, key):
        """The spaces of a profile."""
        return [s for s in self.list if s.profile == key]

    def add(self, name, icon=ICONS[1], colour=0, profile=None):
        """A new one at the end; with no profile given, one of its own."""
        s = Space(uuid.uuid4().hex, name, icon, colour, uuid.uuid4().hex if profile is None else profile)
        self.list.append(s)
        self.changed()
        return s

    def move(self, space, step):
        i = self.list.index(space)
        j = i + step
        if 0 <= j < len(self.list):
            self.list[i], self.list[j] = self.list[j], self.list[i]
            self.changed()

    def remove(self, space):
        """True if no other space uses its profile, which is then to be erased.
        The first profile's folder never goes: it is Seek's own."""
        if not self.several:
            return False
        self.list.remove(space)
        alone = not self.using(space.profile)
        if alone and space.profile:
            self._gone.append(space.profile)
        self.changed()
        return alone
