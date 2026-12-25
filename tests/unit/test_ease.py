"""The colours moved apart for eyes that don't tell some from others."""
import os
import tempfile
import unittest

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())
from seek import dots, ease, skins  # noqa: E402


def through(m, rgb):
    return [min(1, max(0, sum(m[r][c] * rgb[c] for c in range(3)))) for r in range(3)]


def apart(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


class Colours(unittest.TestCase):
    def test_greys_stay(self):
        for kind in ("red", "green", "blue", "grey"):
            for x in (0.0, 0.5, 1.0):
                for got in through(ease.matrix(kind), (x, x, x)):
                    self.assertAlmostEqual(got, x, places=3)

    def test_what_looked_alike_looks_less_alike(self):
        pairs = {"red": ((0.8, 0.2, 0.2), (0.35, 0.35, 0.2)), "green": ((0.8, 0.4, 0.2), (0.5, 0.55, 0.2)),
                 "blue": ((0.2, 0.6, 0.8), (0.2, 0.7, 0.5))}
        for kind, (a, b) in pairs.items():
            seen, m = ease._SEEN[kind], ease.matrix(kind)
            before = apart(through(seen, a), through(seen, b))
            after = apart(through(seen, through(m, a)), through(seen, through(m, b)))
            self.assertGreater(after, before * 1.1, kind)

    def test_off_is_nothing(self):
        self.assertIsNone(ease.matrix("off"))


class Dots(unittest.TestCase):
    def test_nearer_is_bigger(self):
        got = [dots.step(d) for d in range(0, 80, 8)]
        self.assertEqual((got[0], got[-1]), (dots.STEPS, 0))
        self.assertEqual(got, sorted(got, reverse=True))


class Skins(unittest.TestCase):
    def test_what_is_stored_is_checked(self):
        self.assertEqual(skins.checked(["blue", "dots"]), ("blue", "dots"))
        for bad in (None, "blue", ["blue"], [["blue"], 3], ["nope", "dots; x"]):
            self.assertEqual(skins.checked(bad)[0], "")

    def test_white_words_can_be_read(self):
        def light(c):
            return sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
                       for w, x in zip((0.2126, 0.7152, 0.0722), (c.red, c.green, c.blue)))
        for colour in filter(None, skins.COLOURS):
            self.assertGreaterEqual(1.05 / (light(skins.rgba(colour)) + 0.05), 4.5, colour)


if __name__ == "__main__":
    unittest.main()
