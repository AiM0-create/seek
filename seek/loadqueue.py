"""Keeps a restored window of tabs from loading all at once: the one you
are looking at always loads now, the rest take turns. A page that never
finishes gives its turn up after LIMIT_S. While there is no room for more
(Sleeper.room) nobody's turn comes, but one you go to still loads now."""

import os
from collections import OrderedDict

LIMIT_S = 20
ROOM_S = 5  # until room is looked for again


def turns():
    """How many pages load at once: half the processor's cores, 2 to 8."""
    return max(2, min(8, (os.cpu_count() or 4) // 2))


class LoadQueue:
    def __init__(self, at=6, later=None, room=lambda: True):
        """later(seconds, fn) runs fn once after a while (GLib's timer);
        room() says whether another page may load out of sight."""
        self._room = room
        self._looking = False
        self.at = at
        self._later = later
        self._turn = {}  # key -> a mark, new for each turn
        self.running = set()
        self._waiting = OrderedDict()  # key -> start

    def ask(self, key, start, visible=False):
        self._waiting.pop(key, None)
        if visible:
            self._run(key, start)
        else:
            self._waiting[key] = start
            self._go_on()

    def done(self, key):
        self._waiting.pop(key, None)
        self.running.discard(key)
        self._turn.pop(key, None)
        self._go_on()

    def _go_on(self):
        while self._waiting and len(self.running) < self.at:
            if not self._room():
                if self._later is not None and not self._looking:
                    self._looking = True
                    self._later(ROOM_S, self._look)
                return
            k, start = self._waiting.popitem(last=False)
            self._run(k, start)

    def _look(self):
        self._looking = False
        self._go_on()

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
