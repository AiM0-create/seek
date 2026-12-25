"""New filter rules, compiled elsewhere, go into the pages only between
animations; and the lists are fingerprinted so nothing is compiled twice."""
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
        self.waiting, self.removed = [], []

    def load(self, name, _cancellable, done, group):
        self.waiting.append(lambda: done(self, None, group))

    def load_finish(self, _result):
        return object()

    def remove(self, name, _cancellable, _done):
        self.removed.append(name)


class QuietHandOff(unittest.TestCase):
    def setUp(self):
        self.sh = object.__new__(shield.Shield)
        self.sh.store = _Store()
        self.sh.filters, self.sh.managers = {}, []
        self.sh.status, self.sh.on_status, self.sh._refreshing = "", None, True
        self.timers = []
        self._saved = (shield.GLib.timeout_add, motion.busy)
        shield.GLib.timeout_add = lambda ms, fn: self.timers.append((ms, fn))

    def tearDown(self):
        shield.GLib.timeout_add, motion.busy = self._saved

    def test_waits_for_the_animation_to_end(self):
        motion.busy = lambda: True
        self.sh._load_new()
        for load in self.sh.store.waiting:
            load()
        self.assertEqual(self.sh.filters, {})
        self.assertEqual([ms for ms, _ in self.timers], [shield.QUIET_POLL_MS])
        motion.busy = lambda: False
        self.timers.pop()[1]()
        self.assertEqual(set(self.sh.filters), set(shield.GROUPS))
        self.assertFalse(self.sh._refreshing)
        self.assertEqual(self.timers, [])

    def test_straight_in_when_quiet_and_both_at_once(self):
        motion.busy = lambda: False
        self.sh._load_new()
        self.sh.store.waiting[0]()
        self.assertEqual(self.sh.filters, {})  # never half of the new rules
        self.sh.store.waiting[1]()
        self.assertEqual(set(self.sh.filters), set(shield.GROUPS))
        self.assertEqual(self.sh.store.removed, list(shield.OLD_FILTERS))


class WhereScriptsRun(unittest.TestCase):
    def test_pages_are_told_where_blocking_is_off(self):
        from seek import storage
        settings = storage.Settings()
        sh, off = shield.Shield(settings), shield.PAGES / "off"
        self.assertEqual(off.read_bytes(), b"")
        sh.set_allowed("www.shop.com", True)
        self.assertEqual(off.read_bytes(), b"shop.com")
        settings["block_ads"] = False
        self.assertEqual(off.read_bytes(), b"*")
        settings["block_ads"] = True
        sh.set_allowed("shop.com", False)
        self.assertEqual(off.read_bytes(), b"")


class Fingerprint(unittest.TestCase):
    def test_changes_with_the_rules_not_the_comments(self):
        compiler = Path(tempfile.mkdtemp()) / "seek-adblock"
        compiler.write_bytes(b"one")
        path = shield.LIST_DIR / "a.txt"
        shield.LIST_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text("! Last modified: Monday\n||ads.com^\n")
        first = shield.fingerprint(compiler)
        path.write_text("! Last modified: Tuesday\n||ads.com^\n")
        self.assertEqual(shield.fingerprint(compiler), first)
        path.write_text("||ads.com^\n||more.com^\n")
        second = shield.fingerprint(compiler)
        self.assertNotEqual(second, first)
        compiler.write_bytes(b"two")
        self.assertNotEqual(shield.fingerprint(compiler), second)

    def test_includes_are_kept_beside_the_list(self):
        served = {"https://x/f/main.txt": b"!#include more.txt\n!#include ../up.txt\n" + b"||a.com^\n" * 20,
                  "https://x/f/more.txt": b"||b.com^\n"}
        real, shield.download = shield.download, lambda url: served[url]
        shield.LIST_DIR.mkdir(parents=True, exist_ok=True)
        try:
            dest = shield.fetch_list("main", "https://x/f/main.txt")
        finally:
            shield.download = real
        self.assertTrue(dest.exists())
        self.assertEqual((shield.LIST_DIR / "main--more.txt").read_bytes(), served["https://x/f/more.txt"])


if __name__ == "__main__":
    unittest.main()
