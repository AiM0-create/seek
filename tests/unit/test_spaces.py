"""Spaces and their profiles: the file, where each keeps its things, and the
session with rows out of sight."""
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())

from seek import session, spaces, storage  # noqa: E402

A, B = "a" * 32, "b" * 32


class File(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "spaces.json"

    def test_one_at_first(self):
        s = spaces.Spaces(self.path)
        self.assertEqual([(x.id, x.profile) for x in s.list], [("home", "")])
        self.assertFalse(s.several or self.path.exists())
        self.assertFalse(s.remove(s.list[0]))

    def test_kept(self):
        s = spaces.Spaces(self.path)
        work, shared = s.add("Work"), s.add("More", profile="")
        self.assertEqual((len(work.profile), shared.profile), (32, ""))
        s.move(shared, -1)
        s.move(shared, -5)
        self.assertEqual([x.name for x in spaces.Spaces(self.path).list], ["Home", "More", "Work"])

    def test_not_trusted(self):
        got, gone = spaces.parse({"spaces": [
            {"id": "x", "name": 4, "icon": "../../x", "colour": 99, "profile": A}, {"id": "y", "profile": "../../../etc"},
            {"id": 3}, "z", {"id": "w", "profile": None}], "gone": ["../..", A, B, 4]})
        self.assertEqual([(s.id, s.name, s.icon, s.colour) for s in got], [("x", "Space", spaces.ICONS[1], 0)])
        self.assertEqual(gone, [B])  # never one that is in use
        for bad in (None, [], {"spaces": 3}, {"spaces": []}):
            self.assertEqual([s.id for s in spaces.parse(bad)[0]], ["home"])
        with self.assertRaises(ValueError):
            spaces.folders("../x")

    def test_what_goes(self):
        s = spaces.Spaces(self.path)
        a = s.add("A")
        b = s.add("B", profile=a.profile)
        folder, _cache = spaces.folders(a.profile)
        folder.mkdir(parents=True)
        self.assertFalse(s.remove(a))
        self.assertTrue(s.remove(b))
        c = s.add("C", profile="")
        self.assertFalse(s.remove(s.list[0]))  # C still uses the first one's
        s.add("D")
        self.assertTrue(s.remove(c))
        self.assertTrue(folder.exists())
        spaces.Spaces(self.path)
        self.assertFalse(folder.exists())
        self.assertTrue(storage.DATA.exists())
        self.assertEqual(json.loads(self.path.read_text())["gone"], [])


class Session(unittest.TestCase):
    def test_rows(self):
        tab = {"url": "https://a.com/", "title": "A", "pinned": False, "home": None, "state": None, "left": 5}
        w = session.window_record([tab], 0, False, (900, 700), (), "home", [session.row_record("x", [tab, tab], 1, [(0, 1, 0.5)])])
        got = session.parse_session(session.session_record([w]))[0]
        self.assertEqual((got["space"], got["parked"][0]["space"], got["parked"][0]["active"], got["parked"][0]["splits"]),
                         ("home", "x", 1, [(0, 1, 0.5)]))
        w["tabs"] = []  # an empty space in front, tabs in another
        self.assertEqual(len(session.parse_session(session.session_record([w]))[0]["parked"][0]["tabs"]), 2)
        w["parked"] = [{"space": 3, "tabs": "x"}, 4]
        self.assertEqual(session.parse_session(session.session_record([w])), [])


if __name__ == "__main__":
    unittest.main()
