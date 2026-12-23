"""A closed window gives back every load slot its tabs held."""
import os
import tempfile
import unittest

os.environ["SEEK_PROFILE"] = tempfile.mkdtemp()
os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

Gtk.init()

from seek.loadqueue import LoadQueue  # noqa: E402
from seek.tab import Tab  # noqa: E402
from seek.window import BrowserWindow  # noqa: E402


class _App:
    def __init__(self):
        self.load_queue = LoadQueue(2)
        self.closing = []

    def window_closing(self, w):
        # What the session sees: every tab still holding its slot.
        self.closing.append((set(self.load_queue.running), list(self.load_queue._waiting)))


class _Win:
    """Stands in for BrowserWindow (which needs a display) as `self`."""
    _toast_timer = None
    _picture_timer = _link_timer = None
    _dark_handler = None
    _site_card = None  # never opened
    active = None

    class signin:
        close = gone = staticmethod(lambda *_: None)

    class peek_panel:
        @staticmethod
        def close(animate=True):
            pass

    profile = None
    space = None

    def all_tabs(self):
        return self.tabs

    def __init__(self, app):
        self.app = app
        self.tabs = []

    def set_focus(self, widget):
        pass

    def _stop_grace(self):
        pass

    def _left(self):
        pass

    def _uncover(self):
        pass

    _let_go_of_tabs = BrowserWindow._let_go_of_tabs
    site_card_open = BrowserWindow.site_card_open
    close_site_card = BrowserWindow.close_site_card


class CloseReleasesSlots(unittest.TestCase):
    def test_running_and_waiting_slots_go(self):
        app = _App()
        w = _Win(app)
        started = []
        for i in range(5):  # 2 run, 3 wait
            tab = Tab(w, url=f"http://127.0.0.1/{i}")
            w.tabs.append(tab)
            app.load_queue.ask(id(tab), lambda i=i: started.append(i))
        self.assertEqual(len(app.load_queue.running), 2)
        self.assertEqual(len(app.load_queue._waiting), 3)

        self.assertFalse(BrowserWindow._on_close_request(w))

        # The app saved the session before anything was let go...
        running, waiting = app.closing[0]
        self.assertEqual(len(running), 2)
        self.assertEqual(len(waiting), 3)
        # ...and afterwards the window holds nothing in the shared queue,
        # without its waiting tabs starting on the way out.
        self.assertEqual(app.load_queue.running, set())
        self.assertEqual(len(app.load_queue._waiting), 0)
        self.assertEqual(started, [0, 1])

    def test_other_windows_tabs_start_when_slots_free(self):
        app = _App()
        mine, other = _Win(app), _Win(app)
        started = []
        for i, w in enumerate((mine, mine, other)):
            tab = Tab(w, url=f"http://127.0.0.1/{i}")
            w.tabs.append(tab)
            app.load_queue.ask(id(tab), lambda i=i: started.append(i))
        BrowserWindow._on_close_request(mine)
        self.assertEqual(started, [0, 1, 2])  # the other window's tab got a slot
        self.assertEqual(app.load_queue.running, {id(other.tabs[0])})


if __name__ == "__main__":
    unittest.main()
