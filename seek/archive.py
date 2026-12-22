"""The tabs Seek closed by itself, kept for a while (archive.json), and their
page, seek://closed."""

import time

from . import storage

FILE = storage.DATA / "archive.json"
MOST = 500
DAYS = 30


class Archive:
    def __init__(self, path=FILE):
        self.path = path
        self._items = None  # [url, title, when], the newest first

    @property
    def items(self):
        if self._items is None:
            raw = storage.read_json(self.path, [])
            self._items = [list(r) for r in raw if isinstance(r, list) and len(r) == 3 and isinstance(r[0], str)
                           and isinstance(r[1], str) and type(r[2]) in (int, float)] if isinstance(raw, list) else []
        since = time.time() - DAYS * 86400
        self._items = [r for r in self._items if r[2] >= since][:MOST]
        return self._items

    def add(self, url, title):
        self._items = [[url, title, time.time()]] + self.items
        self._save()

    def remove(self, item):
        self._items = [r for r in self.items if r != item]
        self._save()

    def clear(self):
        self._items = []
        self._save()

    def _save(self):
        storage.write_json(self.path, self.items)
