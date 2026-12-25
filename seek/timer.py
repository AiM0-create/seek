"""One thing to do in a while."""

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402


class Timer:
    """Runs a function once, after a wait. Started again, the wait begins
    anew; it forgets its source when it ends, so stop() is always safe."""

    def __init__(self):
        self._source = None

    @property
    def running(self):
        return self._source is not None

    def start(self, ms, fn, *args):
        self.stop()
        self._source = GLib.timeout_add(ms, self._over, fn, args)

    def stop(self):
        if self._source is not None:
            GLib.source_remove(self._source)
            self._source = None

    def _over(self, fn, args):
        self._source = None
        fn(*args)
        return False
