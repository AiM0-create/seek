"""The field settles in: opacity and scale animate from 0 / 0.96 to 1."""
import os
import unittest

os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

Gtk.init()

from seek.field import Field  # noqa: E402


class _App:
    windows = []
    history = None
    settings = {}


class _Peek:
    tab = None

    @staticmethod
    def is_open():
        return False


class _Win:
    """What field.py reads from its window."""
    active = None
    app = _App()
    peek_panel = _Peek()

    def get_focus(self):
        return None

    def is_active(self):
        return False


class FieldMotion(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("SEEK_REDUCE_MOTION")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("SEEK_REDUCE_MOTION", None)
        else:
            os.environ["SEEK_REDUCE_MOTION"] = self._old

    def _field(self):
        # Adw animations skip to their end on an unmapped widget, so the
        # field lives in a shown window.
        self.window = _Win()  # the field holds its window weakly
        f = Field(self.window)
        win = Gtk.Window()
        win.set_child(f)
        win.present()
        ctx = GLib.MainContext.default()
        while ctx.pending():
            ctx.iteration(False)
        self.addCleanup(win.destroy)
        return f

    def test_reduced_motion_appears_at_once(self):
        os.environ["SEEK_REDUCE_MOTION"] = "1"
        f = self._field()
        f.open("tabs")
        self.assertTrue(f.get_visible())
        self.assertEqual(f._bin.get_opacity(), 1.0)
        self.assertEqual(f._bin.props.scale, 1.0)

    def test_open_starts_below_one(self):
        os.environ["SEEK_REDUCE_MOTION"] = "0"
        f = self._field()
        f.open("tabs")
        self.assertLess(f._bin.get_opacity(), 1.0)
        self.assertLess(f._bin.props.scale, 1.0)

    def test_reopen_does_not_restart(self):
        os.environ["SEEK_REDUCE_MOTION"] = "0"
        f = self._field()
        f.open("tabs")
        f._bin.set_opacity(0.7)
        f.open("tabs")
        self.assertAlmostEqual(f._bin.get_opacity(), 0.7, places=2)

    def test_close_cancels_entrance(self):
        os.environ["SEEK_REDUCE_MOTION"] = "0"
        f = self._field()
        f.open("tabs")
        f.close()
        self.assertFalse(f.get_visible())
        self.assertFalse(f.__dict__.get("_seek_animations"))


if __name__ == "__main__":
    unittest.main()
