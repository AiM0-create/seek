"""Work put off for later doesn't build a view for a tab that has gone."""
import os
import tempfile
import unittest
from types import SimpleNamespace

os.environ["SEEK_PROFILE"] = tempfile.mkdtemp()
os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

Gtk.init()

from seek.tab import Tab  # noqa: E402


class _Win:
    profile = None
    space = None

    def all_tabs(self):
        return self.tabs

    def __init__(self):
        self.tabs = []
        self.peek_panel = SimpleNamespace(tab=None)


class RebuildLater(unittest.TestCase):
    """The blocking switch's rebuild, put off to an idle by load-changed."""

    def setUp(self):
        self.w = _Win()
        self.tab = Tab(self.w, url="http://127.0.0.1/a")
        self.built = []
        self.tab.rebuild_view = lambda uri=None: self.built.append(uri)
        self.view = object()  # the view the rebuild was asked for
        self.tab.view = self.view

    def test_closed_tab_is_left_alone(self):
        self.assertFalse(self.tab._rebuild_later(self.view, "http://127.0.0.1/b"))
        self.assertEqual(self.built, [])

    def test_changed_view_is_left_alone(self):
        self.w.tabs.append(self.tab)
        self.tab.view = object()  # rebuilt, slept or woken since
        self.tab._rebuild_later(self.view, "http://127.0.0.1/b")
        self.assertEqual(self.built, [])

    def test_tab_in_column_rebuilds(self):
        self.w.tabs.append(self.tab)
        self.tab._rebuild_later(self.view, "http://127.0.0.1/b")
        self.assertEqual(self.built, ["http://127.0.0.1/b"])

    def test_tab_in_peek_rebuilds(self):
        self.w.peek_panel.tab = self.tab
        self.tab._rebuild_later(self.view, "http://127.0.0.1/b")
        self.assertEqual(self.built, ["http://127.0.0.1/b"])

    def test_discarded_peek_is_left_alone(self):
        self.w.peek_panel.tab = Tab(self.w, url="http://127.0.0.1/other")  # a second Peek replaced it
        self.tab._rebuild_later(self.view, "http://127.0.0.1/b")
        self.assertEqual(self.built, [])


if __name__ == "__main__":
    unittest.main()
