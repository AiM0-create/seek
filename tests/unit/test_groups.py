"""Groups and folders: where their tabs go, what shows, and the session."""
import unittest
from types import SimpleNamespace

from seek import groups, session
from seek.tab import Tab


class tab:
    both = Tab.both

    def __init__(self, name, group=None, pinned=False):
        self.name, self.group, self.pinned, self.pair = name, group, pinned, None


def split(a, b):
    a.pair = b.pair = SimpleNamespace(tabs=(a, b), other=lambda t: b if t is a else a)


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
        split(b, c)
        self.assertEqual(names(groups.lines(row, c)), "FGbcd")


class Moving(unittest.TestCase):
    def setUp(self):
        self.g = groups.Group("G")
        self.p, self.a, self.b, self.c, self.d, self.e = tab("p", None, True), *map(tab, "abcde")
        self.row = [self.p, self.a, self.b, self.c, self.d, self.e]

    def test_put(self):
        self.assertEqual(names(groups.put(self.row, self.c, 0)), "pcabde")  # never before a pin
        self.assertEqual(names(groups.put(self.row, self.a, 99)), "pbcdea")
        split(self.b, self.c)
        self.assertEqual(names(groups.put(self.row, self.e, 3)), "pabced")  # nor between two together
        self.assertEqual(names(groups.put(self.row, self.b, 5)), "padebc")

    def test_put_out(self):
        for t in (self.a, self.b, self.c):
            t.group = self.g
        self.assertEqual(names(groups.put_out(self.row, self.a)), "pbcade")
        self.b.group = self.c.group = None
        self.d.group = self.g
        self.assertEqual(names(groups.put_out(self.row, self.d)), "pdabce")

    def test_moved(self):
        self.b.group = self.c.group = self.g
        self.assertEqual(names(groups.moved(self.row, self.g, self.a)), "pbcade")
        self.assertEqual(names(groups.moved(self.row, self.g, self.d)), "padbce")
        self.assertEqual(names(groups.moved(self.row, self.g, None)), "padebc")

    def test_stepped(self):
        self.assertIsNone(groups.stepped(self.row, self.a, -1))  # a pin is above
        self.assertIsNone(groups.stepped(self.row, self.e, 1))
        split(self.b, self.c)
        self.assertEqual(names(groups.stepped(self.row, self.a, 1)), "pbcade")
        self.d.group = self.e.group = self.g
        self.assertEqual(names(groups.stepped(self.row, self.b, 1)), "pabcde")
        self.assertIs(self.c.group, self.g)  # into it, at the near end
        self.assertEqual(names(groups.stepped(self.row, self.b, -1)), "pabcde")
        self.assertIsNone(self.c.group)  # and out
        self.g.collapsed = True
        self.assertEqual(names(groups.stepped(self.row, self.b, 1)), "padebc")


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
