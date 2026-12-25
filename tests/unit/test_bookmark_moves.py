import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from seek import groups
from seek.bookmarks import Bookmarks


class Moves(unittest.TestCase):
    def setUp(self):
        dir_ = tempfile.TemporaryDirectory()
        self.addCleanup(dir_.cleanup)
        self.m = Bookmarks(Path(dir_.name) / "b.json")
        self.f = self.m.add_folder("F", items=[("a", "https://a/"), ("b", "https://b/"), ("c", "https://c/")])

    def names(self):
        return [n["title"] for n in self.f["children"]]

    def test_in_front_of_another(self):
        a, b, c = self.f["children"]
        self.assertTrue(self.m.move(c, self.f, a))
        self.assertEqual(self.names(), ["c", "a", "b"])
        self.assertTrue(self.m.move(c, self.f))
        self.assertEqual(self.names(), ["a", "b", "c"])
        self.assertFalse(self.m.move(b, self.f, b))
        self.assertEqual(self.names(), ["a", "b", "c"])

    def test_out_to_the_top_and_its_parent(self):
        a = self.f["children"][0]
        self.assertIs(self.m.parent(a), self.f)
        self.m.move(a, None, self.f)
        self.assertIsNone(self.m.parent(a))
        self.assertIs(self.m.tree[0], a)

    def test_not_into_itself(self):
        inner = self.m.add_folder("inner", self.f)
        self.assertFalse(self.m.move(self.f, inner))
        self.assertIs(self.m.by_id(inner["id"]), inner)
        self.assertIsNone(self.m.by_id(None))


class BySite(unittest.TestCase):
    def test_two_of_a_site_or_one_whose_group_is_there(self):
        g = groups.Group("x")
        t = [SimpleNamespace(site=s, group=gr, pinned=p) for s, gr, p in (
            ("a", None, False), ("b", None, False), ("a", None, False), ("x", g, False), ("x", None, False),
            ("b", None, True), (None, None, False), (None, None, False))]
        self.assertEqual(groups.by_site(t, lambda tab: tab.site), [("a", None, [t[0], t[2]]), ("x", g, [t[4]])])
