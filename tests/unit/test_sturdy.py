"""Damaged files, a full disk: nothing is lost, and Seek starts."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from seek import storage
from seek.bookmarks import Bookmarks
from seek.history import History


class Sturdy(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.said = []
        for name, value in (("on_trouble", self.said.append), ("_unsaved", {}), ("_copied", set()), ("print", lambda *_: None)):
            p = mock.patch.object(storage, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)

    def test_damaged_file(self):
        f = self.dir / "b.json"
        m = Bookmarks(f)
        m.add("one", "https://one.example/", None)
        storage._copied.clear()  # Seek starts again
        m = Bookmarks(f)
        m.add("two", "https://two.example/", None)
        f.write_text(half := f.read_text()[:-20])
        storage.SYNC_BASE.write_bytes(b"x")
        m = Bookmarks(f)
        self.assertEqual([n["title"] for n in m.tree], ["one"])
        self.assertFalse(storage.SYNC_BASE.exists())
        m.add("three", "https://three.example/", None)
        self.assertEqual(len(storage.read_json(f, [])), 2)
        self.assertEqual((self.dir / "b.json.damaged").read_text(), half)

    def test_deleted_file_is_empty(self):
        f = self.dir / "b.json"
        for v in ([1], [2]):
            storage._copied.clear()
            storage.write_json(f, v, keep=True)
        f.unlink()
        self.assertEqual(storage.read_json(f, "none"), "none")
        storage.forget_copies(f)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_full_disk(self):
        f, g = self.dir / "a.json", self.dir / "b.json"
        storage.write_json(f, [1])
        with mock.patch.object(storage.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.assertFalse(storage.write_json(f, [1, 2]))
        self.assertEqual((storage.read_json(f, None), self.said), ([1], ["Seek can't save: No space left on device"]))
        self.assertTrue(storage.write_json(g, []))
        self.assertEqual(storage.read_json(f, None), [1, 2])

    def test_a_mistake_does_not_stay(self):
        with self.assertRaises(TypeError):
            storage.write_json(self.dir / "a.json", {1, 2})
        self.assertTrue(storage.write_json(self.dir / "b.json", []))

    def test_settings_of_the_wrong_kind(self):
        with mock.patch.object(storage, "SETTINGS_FILE", self.dir / "s.json"):
            storage.write_json(storage.SETTINGS_FILE, {"sidebar_width": "wide", "peek": 1, "models": [], "theme": "dark", "sleep_after_minutes": 2.5, "later": 1})
            s = storage.Settings()
            self.assertEqual([s[k] for k in ("sidebar_width", "peek", "models", "theme", "sleep_after_minutes", "later")],
                             [232, True, {}, "dark", 2.5, 1])
            s["awake_sites"].append("x")
            self.assertEqual(storage.DEFAULT_SETTINGS["awake_sites"], [])

    def test_history(self):
        with mock.patch("builtins.print"):
            f = self.dir / "h.sqlite"
            f.write_bytes(b"SQLite format 3\0" + b"junk" * 3000)
            h = History(f)
            h.visit("https://a.example/", "A")
            self.assertEqual(len(h.entries()), 1)
            self.assertTrue((self.dir / "h.sqlite.damaged").exists())
            h.db.execute("PRAGMA max_page_count=4")
            for i in range(200):
                h.visit(f"https://b.example/{'x' * 400}{i}")
            n = len(h.entries())
            self.assertLess(n, 200)
            h.db.execute("PRAGMA max_page_count=100000")
            h.visit("https://c.example/")
            self.assertEqual(len(History(f).entries()), n + 1)

    def test_locked_history_is_left_alone(self):
        f = self.dir / "h.sqlite"
        History(f).visit("https://a.example/")
        with mock.patch("builtins.print"), mock.patch.object(History, "_open", side_effect=[sqlite3.OperationalError("locked"), None]):
            History(f)
        self.assertTrue(os.path.exists(f))
