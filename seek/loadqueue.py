"""Keeps a restored window of tabs from loading all at once: the one you
are looking at always loads now, the rest take turns."""

from collections import OrderedDict


class LoadQueue:
    def __init__(self, at=6):
        self.at = at
        self.running = set()
        self._waiting = OrderedDict()  # key -> start

    def ask(self, key, start, visible=False):
        self._waiting.pop(key, None)
        if visible or len(self.running) < self.at:
            self.running.add(key)
            start()
        else:
            self._waiting[key] = start

    def done(self, key):
        self._waiting.pop(key, None)
        self.running.discard(key)
        while self._waiting and len(self.running) < self.at:
            k, start = self._waiting.popitem(last=False)
            self.running.add(k)
            start()

    def shown(self, key):
        start = self._waiting.pop(key, None)
        if start is not None:
            self.running.add(key)
            start()
