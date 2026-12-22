"""Keeps a restored window of tabs from loading all at once: the one you
are looking at always loads now, the rest take turns. A page that never
finishes gives its turn up after LIMIT_S."""

import os
from collections import OrderedDict

LIMIT_S = 20


def turns():
    """How many pages load at once: half the processor's cores, 2 to 8."""
    return max(2, min(8, (os.cpu_count() or 4) // 2))


class LoadQueue:
    def __init__(self, at=6, later=None):
        """later(seconds, fn) runs fn once after a while (GLib's timer)."""
        self.at = at
        self._later = later
        self._turn = {}  # key -> a mark, new for each turn
        self.running = set()
        self._waiting = OrderedDict()  # key -> start

    def ask(self, key, start, visible=False):
        self._waiting.pop(key, None)
        if visible or len(self.running) < self.at:
            self._run(key, start)
        else:
            self._waiting[key] = start

    def done(self, key):
        self._waiting.pop(key, None)
        self.running.discard(key)
        self._turn.pop(key, None)
        while self._waiting and len(self.running) < self.at:
            k, start = self._waiting.popitem(last=False)
            self._run(k, start)

    def shown(self, key):
        start = self._waiting.pop(key, None)
        if start is not None:
            self._run(key, start)

    def _run(self, key, start):
        self.running.add(key)
        if self._later is not None:
            mark = self._turn[key] = object()
            self._later(LIMIT_S, lambda: self._turn.get(key) is mark and self.done(key))
        start()
