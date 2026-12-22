"""Splits, the Ctrl+Tab order, a pin's preview and the closed tabs' archive."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())
from seek import archive, preview, split, switcher  # noqa: E402


class Divider(unittest.TestCase):
    def test_snaps_to_even_and_lets_go_later(self):
        self.assertEqual(split.snap(516, 500, False), (516, False))
        self.assertEqual(split.snap(514, 500, False), (500, True))
        self.assertEqual(split.snap(519, 500, True), (500, True))
        self.assertEqual(split.snap(521, 500, True), (521, False))

    def test_each_page_has_its_least(self):
        self.assertEqual(split.widths(1007, 0.5), (500, 500))
        self.assertEqual(split.widths(1007, 0.1), (250, 750))
        self.assertIsNone(split.widths(500, 0.5))


class Order(unittest.TestCase):
    def test_front_then_last_left_then_the_rest(self):
        a, b, c, d = (NS(left=x) for x in (5, 0, 9, 7))
        self.assertEqual(switcher.order([a, b, c, d], a), [a, c, d, b])
        self.assertEqual(switcher.order([a, b], None), [a, b])


class Status(unittest.TestCase):
    def test_unread_and_asleep(self):
        t = NS(url="https://mail.example/x", title="(3) Inbox", asleep=True)
        self.assertEqual(preview.status(t), "mail.example · 3 unread · Asleep")
        self.assertEqual(preview.status(NS(url="https://a.example/", title="A", asleep=False)), "a.example")


class Closed(unittest.TestCase):
    def test_newest_first_and_not_for_ever(self):
        path = Path(tempfile.mkdtemp()) / "archive.json"
        path.write_text('[["https://old.example/", "Old", 5], ["bad"], 3]')
        a = archive.Archive(path)
        self.assertEqual(a.items, [])
        a.add("https://a.example/", "A")
        a.add("https://b.example/", "B")
        again = archive.Archive(path)
        self.assertEqual([r[1] for r in again.items], ["B", "A"])
        self.assertLess(time.time() - again.items[0][2], 5)
        again.remove(again.items[0])
        self.assertEqual([r[1] for r in archive.Archive(path).items], ["A"])


if __name__ == "__main__":
    unittest.main()
