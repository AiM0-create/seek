"""New filter rules go to WebKit only after a while with nothing animating,
and into the pages only between animations."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ["SEEK_PROFILE"] = tempfile.mkdtemp()
os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

Gtk.init()

from seek import motion, shield  # noqa: E402


class _Store:
    def __init__(self):
        self.saved = []

    def save(self, name, data, _cancellable, done):
        self.saved.append(name)
        self.done = lambda: done(self, None)

    def save_finish(self, _result):
        return object()


class QuietCompile(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.rules = self.dir / "rules-ads.json"
        self.rules.write_text("[]")
        self.sh = object.__new__(shield.Shield)
        self.sh.store = _Store()
        self.sh.filters, self.sh.managers = {}, []
        self.sh.status, self.sh.on_status, self.sh._refreshing = "", None, True
        self.timers = []
        self._saved = (shield.STAMP, shield.GLib.timeout_add, motion.busy, motion.idle_for)
        shield.STAMP = self.dir / "updated"
        shield.GLib.timeout_add = lambda ms, fn: self.timers.append((ms, fn))

    def tearDown(self):
        shield.STAMP, shield.GLib.timeout_add, motion.busy, motion.idle_for = self._saved

    def quiet(self, idle):
        motion.idle_for = lambda: idle
        motion.busy = lambda: idle < motion.QUIET_S

    def test_waits_for_a_long_quiet_moment(self):
        self.quiet(shield.HAND_OFF_IDLE_S - 1)  # between animations, but not for long
        self.sh._compile({"ads": (self.rules, 5)})
        self.assertEqual(self.sh.store.saved, [])
        self.assertEqual(len(self.timers), 1)
        self.assertEqual(self.timers[0][0], shield.QUIET_POLL_MS)
        self.quiet(shield.HAND_OFF_IDLE_S)
        self.timers.pop()[1]()
        self.assertEqual(self.sh.store.saved, [shield.filter_id("ads")])
        self.assertEqual(self.timers, [])

    def test_compiled_list_goes_in_between_animations(self):
        self.quiet(shield.HAND_OFF_IDLE_S)
        self.sh._compile({"ads": (self.rules, 5)})
        self.quiet(0.0)  # an animation started while WebKit compiled
        self.sh.store.done()
        self.assertNotIn("ads", self.sh.filters)
        self.assertEqual(len(self.timers), 1)
        self.quiet(motion.QUIET_S)
        self.timers.pop()[1]()
        self.assertIn("ads", self.sh.filters)
        self.assertFalse(self.sh._refreshing)
        self.assertEqual(self.timers, [])

    def test_straight_away_when_quiet(self):
        self.quiet(shield.HAND_OFF_IDLE_S)
        self.sh._compile({"ads": (self.rules, 5)})
        self.assertEqual(self.sh.store.saved, [shield.filter_id("ads")])
        self.sh.store.done()
        self.assertIn("ads", self.sh.filters)
        self.assertEqual(self.timers, [])

if __name__ == "__main__":
    unittest.main()
