"""Finding settings, and the remembered downloads."""
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())

from seek import downloads, storage  # noqa: E402
from seek.settings_index import matches, text_of  # noqa: E402


class Finding(unittest.TestCase):
    def test_words(self):
        row = text_of("Sleep unused tabs", "Gives their memory back", "suspend ram")
        self.assertTrue(matches(row, "sleep"))
        self.assertTrue(matches(row, "RAM tabs"))
        self.assertTrue(matches(row, "s"))
        self.assertFalse(matches(row, "e"))  # in many words, at the start of none
        self.assertFalse(matches(row, "sleep cookies"))
        self.assertFalse(matches(row, "  "))


class Remembered(unittest.TestCase):
    def test_the_file_isnt_trusted(self):
        good = {"url": "https://a.com/f", "name": "f", "path": "/x/f", "state": "done", "size": 5, "when": 1}
        items = downloads.parse([good, 3, {"url": 1}, {**good, "state": "underway"}, {**good, "size": "big"}])
        self.assertEqual([(i.state, i.size) for i in items], [("done", 5), ("stopped", 5), ("done", 0)])
        self.assertEqual(downloads.parse({"a": 1}), [])
        self.assertEqual(len(downloads.parse([good] * 80)), downloads.KEEP)

    def test_private_ones_arent_written(self):
        path = Path(tempfile.mkdtemp()) / "downloads.json"
        d = downloads.Downloads(None, path)
        d.items = [downloads.Item("https://a.com/p", "p", state="done", private=True),
                   downloads.Item("https://a.com/q", "q", state="done")]
        d.changed()
        self.assertEqual([r["name"] for r in storage.read_json(path, [])], ["q"])
        d.forget_private()
        self.assertEqual([i.name for i in d.items], ["q"])

    def test_status(self):
        i = downloads.Item("https://a.com/f", "f")
        i.size, i.total = 1_500_000, 3_000_000
        self.assertEqual(i.status(), "1.5 MB of 3.0 MB")
        i.last_bytes = time.monotonic() - 11
        self.assertEqual(i.status(), "Stalled · 1.5 MB of 3.0 MB")
        i.state, i.path = "done", "/nowhere/f"
        self.assertEqual(i.status(), "Moved or deleted")


if __name__ == "__main__":
    unittest.main()
