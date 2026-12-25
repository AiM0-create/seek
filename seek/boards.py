"""Boards: links, videos, pictures and notes kept for a project. No GTK.

boards.json has the boards; the pictures are files of their own beside it,
each as it was and once more, small, for the board. All of it stays on this
computer."""

import re
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import skins, storage

FILE = storage.DATA / "boards.json"
PICTURES = storage.DATA / "boards"
KINDS = ("link", "video", "picture", "note")
WEB = ("http://", "https://")
SMALL = ".small"
_PIC = re.compile(r"[0-9a-f]{32}(\.[a-z0-9]{1,5})?")


def youtube(url):
    """The id of the YouTube video at `url`, or None."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.").removeprefix("music.")
    found = None
    if host == "youtu.be":
        found = parts.path[1:].split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        first, _, rest = parts.path[1:].partition("/")
        found = parse_qs(parts.query).get("v", [""])[0] if first == "watch" else (
            rest.split("/")[0] if first in ("shorts", "embed", "live") else None)
    return found if found and re.fullmatch(r"[\w-]{6,20}", found) else None


def kind_of(url):
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return "video" if youtube(url) or host == "vimeo.com" and re.match(r"/\d+", urlsplit(url).path) else "link"


def _text(d, key):
    return d[key] if isinstance(d.get(key), str) else ""


def _size(d, key):
    v = d.get(key)
    return v if type(v) is int and 0 < v < 100_000 else 0


def _checked(raw):
    """What is stored, read back without trusting it."""
    out = []
    for b in raw if isinstance(raw, list) else []:
        if not isinstance(b, dict) or not _text(b, "id"):
            continue
        board = {"id": b["id"], "title": _text(b, "title") or "Board", "items": [],
                 "skin": list(skins.checked(b.get("skin")))}
        for i in b.get("items") if isinstance(b.get("items"), list) else []:
            if not isinstance(i, dict) or i.get("kind") not in KINDS or not _text(i, "id"):
                continue
            url, pic = _text(i, "url"), _text(i, "pic")
            url = url if url.startswith((*WEB, "file://")) else ""
            pic = pic if _PIC.fullmatch(pic) else ""
            if not url and i["kind"] in ("link", "video") or not pic and i["kind"] == "picture":
                continue
            board["items"].append({"id": i["id"], "kind": i["kind"], "url": url, "title": _text(i, "title"), "note": _text(i, "note"),
                                   "pic": pic, "w": _size(i, "w"), "h": _size(i, "h"), "when": i.get("when") if type(i.get("when")) is int else 0})
        out.append(board)
    return out


class Boards:
    def __init__(self, path=FILE, pictures=PICTURES):
        self.path, self.folder = path, Path(pictures)
        self.list = _checked(storage.read_json(path, []))
        self.last = None  # the id of the board used last: offered first
        self.watchers = []

    def changed(self):
        storage.write_json(self.path, self.list, keep=True)
        for fn in list(self.watchers):
            fn()

    # -- finding

    def get(self, board_id):
        return next((b for b in self.list if b["id"] == board_id), None)

    def find(self, item_id):
        """(board, item), or (None, None)."""
        return next(((b, i) for b in self.list for i in b["items"] if i["id"] == item_id), (None, None))

    def offered(self):
        """The boards to save to, the one used last in front."""
        return sorted(self.list, key=lambda b: b["id"] != self.last)

    def small(self, item):
        """The file of its picture, small; None without one."""
        return self.folder / (item["pic"] + SMALL) if item["pic"] else None

    def whole(self, item):
        return self.folder / item["pic"] if item["pic"] else None

    # -- changing

    def new(self, title):
        board = {"id": uuid.uuid4().hex, "title": title.strip()[:80] or "Board", "items": [], "skin": ["", ""]}
        self.list.insert(0, board)
        self.last = board["id"]
        self.changed()
        return board

    def rename(self, board, title):
        if title.strip():
            board["title"] = title.strip()[:80]
            self.changed()

    def dress(self, board, skin):
        """Its folder's colour and pattern (skins.py)."""
        board["skin"] = list(skins.checked(skin))
        self.changed()

    def remove(self, board):
        self.list = [b for b in self.list if b is not board]
        self.changed()
        for i in board["items"]:
            self._delete(i["pic"])

    def add(self, board, kind, url="", title="", note="", pic="", size=(0, 0)):
        """The new item, in front. The one that is there, for an address the board has."""
        there = next((i for i in board["items"] if url and i["url"] == url and i["kind"] == kind != "picture"), None)
        if there is not None:
            if note:
                self.edit(there, note=f"{there['note']}\n{note}".strip())
            return there
        item = {"id": uuid.uuid4().hex, "kind": kind, "url": url, "title": title, "note": note, "pic": pic,
                "w": size[0], "h": size[1], "when": int(time.time())}
        board["items"].insert(0, item)
        self.last = board["id"]
        self.changed()
        return item

    def edit(self, item, **new):
        old = item["pic"]
        item.update(new)
        self.changed()
        if old and old != item["pic"]:
            self._delete(old)

    def take_out(self, item):
        for b in self.list:
            b["items"] = [i for i in b["items"] if i["id"] != item["id"]]
        self.changed()
        self._delete(item["pic"])

    def move(self, item, board, before=None):
        """To `board`, in front of the item `before` or first."""
        if before is not None and before["id"] == item["id"]:
            return
        for b in self.list:
            b["items"] = [i for i in b["items"] if i["id"] != item["id"]]
        at = next((n for n, i in enumerate(board["items"]) if before is not None and i["id"] == before["id"]),
                  len(board["items"]) if before is not None else 0)
        board["items"].insert(at, item)
        self.changed()

    def _delete(self, pic):
        if pic:
            for name in (pic, pic + SMALL):
                (self.folder / name).unlink(missing_ok=True)
