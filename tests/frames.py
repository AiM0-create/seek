"""A frame-gap recorder: the time between painted frames, from the frame clock.

    log = FrameLog(window)
    log.start()
    ... an animation runs ...
    gaps = log.stop()   # milliseconds between consecutive painted frames

Each "after-paint" of the widget's frame clock records the clock's frame
time (the time the frame was made for, which animations use). The wall time
at each after-paint is kept too, for comparison: `log.wall_gaps()` gives
those of the run the last stop() ended. stop() empties the log.
Gaps are only between paints, so an idle stretch before the first painted
frame never counts.
"""

import math

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib  # noqa: E402


class FrameLog:
    def __init__(self, widget):
        self.widget = widget
        self.clock = None
        self._handler = None
        self.times = []   # frame clock frame times, µs
        self.walls = []   # monotonic time at after-paint, µs
        self.last_wall = []

    def start(self):
        self.stop()
        self.times, self.walls = [], []
        self.clock = self.widget.get_frame_clock()
        if self.clock is not None:
            self._handler = self.clock.connect("after-paint", self._painted)
        return self

    def _painted(self, clock):
        self.times.append(clock.get_frame_time())
        self.walls.append(GLib.get_monotonic_time())

    def stop(self):
        """The gaps since start(), in ms. The log is emptied: a stop() with no
        start() before it returns [] rather than the last run's gaps."""
        if self._handler is not None and self.clock is not None:
            self.clock.disconnect(self._handler)
        self._handler = None
        gaps, self.last_wall = self._gaps(self.times), self._gaps(self.walls)
        self.times, self.walls = [], []
        return gaps

    @staticmethod
    def _gaps(t):
        return [(b - a) / 1000.0 for a, b in zip(t, t[1:])]

    def wall_gaps(self):
        """The wall-clock gaps of the run the last stop() ended."""
        return self.last_wall


def p95(gaps):
    """The 95th percentile (nearest rank)."""
    if not gaps:
        return 0.0
    s = sorted(gaps)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]
