"""Groups and folders: where their tabs go, what shows, and the session."""
import unittest
from types import SimpleNamespace

from seek import groups, session


def tab(name, group=None, pinned=False):
    return SimpleNamespace(name=name, group=group, pinned=pinned, pair=None)


def names(things):
    return "".join(x.name for x in things)


class Order(unittest.TestCase):
    def setUp(self):
        self.g, self.f = groups.Group("G"), groups.Group("F", pinned=True)

    def test_together(self):
        g, f = self.g, self.f
        tabs = [tab("a", f, True), tab("b", None, True), tab("c"), tab("d", g), tab("e"), tab("h", g), tab("i", f, True)]
        self.assertEqual(names(groups.arranged(tabs)), "baicdhe")
        self.assertEqual(groups.of(groups.arranged(tabs)), [f, g])

    def test_lines(self):
        g, f = self.g, self.f
        p, a, b, c = tab("p", None, True), tab("a", f, True), tab("b", g), tab("c", g)
        row = [p, a, b, c, tab("d")]
        self.assertEqual(names(groups.lines(row, a)), "FaGbcd")
        g.collapsed = f.collapsed = True
        self.assertEqual(names(groups.lines(row, p)), "FGd")
        self.assertEqual(names(groups.lines(row, c)), "FGcd")
        b.pair = c.pair = SimpleNamespace(tabs=(b, c))
        self.assertEqual(names(groups.lines(row, c)), "FGbcd")


class Stored(unittest.TestCase):
    def test_round(self):
        g = groups.Group("Trip", 3, collapsed=True)
        t = {"url": "https://a.com/", "title": "", "pinned": False, "home": None, "state": None, "group": g.id}
        w = session.window_record([t, dict(t, group="gone"), dict(t, pinned=True)], 0, False, (900, 700), groups=[g.record()])
        got = session.parse_window(w)
        self.assertEqual(got["groups"], {g.id: g.record()})
        # Not in a group that isn't there, nor a pin in a group of tabs.
        self.assertEqual([x["group"] for x in got["tabs"]], [g.id, None, None])

    def test_not_trusted(self):
        self.assertEqual(groups.parse("x"), {})
        self.assertEqual(groups.parse([3, {}, {"id": 4}, {"id": "a", "name": 7, "colour": 99, "collapsed": "yes"}]),
                         {"a": {"id": "a", "name": "Group", "colour": 0, "pinned": False, "collapsed": False}})


if __name__ == "__main__":
    unittest.main()
