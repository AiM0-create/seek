"""Bookmarks, and what is brought from another browser (made-up profiles)."""
import json
import os
import sqlite3
import struct
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())

from seek import importer as I  # noqa: E402
from seek.bookmarks import Bookmarks, folder, from_html, item  # noqa: E402
from seek.history import History  # noqa: E402


def shape(nodes):
    return [(n["title"], shape(n["children"]) if "children" in n else n["url"]) for n in nodes]


class Tree(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "bookmarks.json"
        self.b = Bookmarks(self.path)

    def test_kept_and_not_trusted(self):
        f = self.b.add_folder("News")
        self.b.add("One", "https://one.com/", f)
        self.assertEqual(shape(Bookmarks(self.path).tree), [("News", [("One", "https://one.com/")])])
        self.path.write_text(json.dumps([{"title": 3, "url": "javascript:x"}, "x", {"title": "ok", "url": "https://a.com/"}]))
        self.assertEqual(shape(Bookmarks(self.path).tree), [("ok", "https://a.com/")])

    def test_html_there_and_back(self):
        self.b.tree = [folder('A & "B"', [item("<x>", "https://a.com/?a=1&b=2"), folder("In", [item("", "https://c.com/")])]),
                       item("Last", "https://d.com/")]
        self.assertEqual(shape(from_html(self.b.to_html())), shape(self.b.tree))

    def test_forgiving_html(self):
        got = from_html('<dl><dt><h3>F</h3><dl><dt><a href="https://a.com/">A<dt><a href="javascript:x">J</a>'
                        '<a href="https://b.com/">B</a></dl><a href="https://c.com/">C</a>')
        self.assertIn(("C", "https://c.com/"), shape(got))
        self.assertNotIn("javascript", str(got))

    def test_merging_twice_adds_nothing(self):
        theirs = [folder("News", [item("One", "https://one.com"), item("Two", "https://two.com/")])]
        self.b.tree = [folder("News", [item("Mine", "https://one.com/")])]
        self.assertEqual(self.b.merge(theirs, "Brave/Default"), (1, 1))
        self.assertEqual(self.b.merge(theirs, "Brave/Default"), (0, 2))
        self.b.drop_from("Brave/Default")
        self.assertEqual(shape(self.b.tree), [("News", [("Mine", "https://one.com/")])])

    def test_not_into_itself(self):
        f = self.b.add_folder("F")
        g = self.b.add_folder("G", f)
        self.assertFalse(self.b.move(f, g))
        self.assertTrue(self.b.move(g, None))

    def test_home_and_search(self):
        h = self.b.add_folder("Home")
        for i in range(20):
            self.b.add(f"Site {i}", f"https://s{i}.com/", h)
        self.assertEqual(len(self.b.home()), 16)
        self.b.add("A page about mail", "https://other.org/")
        self.b.add("Inbox", "https://mail.example.com/")
        self.assertEqual([u for u, _ in self.b.search("mail")], ["https://mail.example.com/", "https://other.org/"])


def snss(*commands):
    out = b"SNSS" + struct.pack("<i", 3)
    for c, body in commands:
        out += struct.pack("<HB", len(body) + 1, c) + body
    return out


def page(tab, index, url, title):
    u, t = url.encode(), title.encode("utf-16-le")
    body = struct.pack("<iii", tab, index, len(u)) + u + b"\0" * (-len(u) % 4) + struct.pack("<i", len(title)) + t
    return 6, struct.pack("<I", len(body)) + body


class Brave(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.root = self.home / ".config/BraveSoftware/Brave-Browser"
        for name in ("Default", "Profile 1", "System Profile"):
            (self.root / name).mkdir(parents=True)
            (self.root / name / "Bookmarks").write_text(json.dumps({"roots": {
                "bookmark_bar": {"children": [{"type": "url", "name": "A", "url": "https://a.com/"},
                                              {"type": "url", "name": "bad", "url": "chrome://flags"}]},
                "other": {"children": [{"type": "folder", "name": "F", "children": [
                    {"type": "url", "name": "B", "url": "https://b.com/"}]}]}, "synced": {"children": []}}}))
        (self.root / "Local State").write_text(json.dumps({"profile": {
            "last_used": "Profile 1", "info_cache": {"Profile 1": {"name": "Work"}}}}))

    def test_profiles(self):
        self.assertEqual([(p.browser, p.name) for p in I.profiles(self.home)], [("Brave", "Work"), ("Brave", "Default")])
        self.assertEqual(I.profiles(tempfile.mkdtemp()), [])

    def test_a_snap_beside_an_empty_folder(self):
        home = Path(tempfile.mkdtemp())
        (home / ".config/BraveSoftware/Brave-Browser/NativeMessagingHosts").mkdir(parents=True)
        real = home / "snap/brave/current/.config/BraveSoftware/Brave-Browser/Default"
        real.mkdir(parents=True)
        (real / "Bookmarks").write_text("{}")
        self.assertEqual([p.path for p in I.profiles(home)], [real])
        usual = home / ".config/BraveSoftware/Brave-Browser/Default"
        usual.mkdir()
        (usual / "Bookmarks").write_text("{}")
        self.assertEqual(len({p.key for p in I.profiles(home)}), 2)

    def test_bookmarks(self):
        got = I.read_bookmarks(I.profiles(self.home)[0])
        self.assertEqual(shape(got), [("A", "https://a.com/"), ("Other", [("F", [("B", "https://b.com/")])])])
        self.assertEqual(I.count_bookmarks(got), 2)

    def test_history_still_in_the_wal(self):
        profile = I.profiles(self.home)[0]
        now = int((time.time() - 3600 + I.SINCE_1601) * 1e6)
        db = sqlite3.connect(profile.path / "History")  # left open, as Brave would
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE urls(url, title, visit_count, last_visit_time, hidden)")
        db.executemany("INSERT INTO urls VALUES(?,?,?,?,?)", [
            ("https://a.com/", "A", 7, now, 0), ("https://h.com/", "H", 1, now, 1), ("chrome://x", "", 1, now, 0)])
        db.commit()
        self.assertTrue((profile.path / "History-wal").stat().st_size)
        rows = I.read_history(profile)
        self.assertEqual([(u, n) for u, _t, n, _w in rows], [("https://a.com/", 7)])
        self.assertAlmostEqual(rows[0][3], time.time() - 3600, delta=5)
        h = History(":memory:")
        self.assertEqual((h.merge(rows), h.merge(rows)), (1, 0))
        self.assertEqual(h.db.execute("SELECT count FROM visits").fetchone()[0], 7)
        db.close()

    def test_a_link_out_of_the_folder_isnt_followed(self):
        profile = I.profiles(self.home)[0]
        outside = self.home / "secret.json"
        outside.write_text((profile.path / "Bookmarks").read_text())
        (profile.path / "Bookmarks").unlink()
        (profile.path / "Bookmarks").symlink_to(outside)
        self.assertEqual(I.read_bookmarks(profile), [])

    def test_open_tabs(self):
        ii = lambda a, b: struct.pack("<ii", a, b)  # noqa: E731
        data = snss((0, ii(1, 10)), (0, ii(1, 11)), (0, ii(2, 12)), (0, ii(1, 13)), (2, ii(10, 1)), (2, ii(11, 0)), (2, ii(13, 2)),
                    page(10, 0, "https://old.com/", "Old"), page(10, 1, "https://a.com/ü", "Ä page"), (7, ii(10, 1)),
                    page(11, 0, "https://pin.com/", "Pin"), (12, struct.pack("<i?3x", 11, True)),
                    page(12, 0, "https://popup.com/", "P"), (9, ii(2, 1)),
                    page(13, 0, "https://closed.com/", "C"), (16, struct.pack("<iiq", 13, 0, 5)))
        self.assertEqual(I.parse_session(data), [("https://pin.com/", "Pin", True), ("https://a.com/ü", "Ä page", False)])
        self.assertEqual(I.parse_session(data[:-9]), I.parse_session(data[:-9] + b"\xff"))  # cut short is no trouble
        self.assertEqual(I.parse_session(b"nonsense"), [])
        (self.root / "Profile 1" / "Sessions").mkdir()
        (self.root / "Profile 1" / "Sessions" / "Session_13").write_bytes(data)
        self.assertEqual(len(I.read_tabs(I.profiles(self.home)[0])), 2)


if __name__ == "__main__":
    unittest.main()
