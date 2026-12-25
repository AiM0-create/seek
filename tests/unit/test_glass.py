"""The frosted look: its picture, and that words on it can be read."""

import base64
import unittest

import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import GdkPixbuf, Gtk

from seek import glass


def luminance(rgb):
    r, g, b = ((v / 255 / 12.92 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    a, b = sorted((luminance(a), luminance(b)), reverse=True)
    return (a + 0.05) / (b + 0.05)


class Glass(unittest.TestCase):
    def test_blur_softens_and_keeps_the_size(self):
        w, h = 12, 6
        data = [255 if x < 6 else 0 for _y in range(h) for x in range(w) for _c in range(3)]
        out = glass.blurred(data, w, h)
        self.assertEqual(len(out), len(data))
        self.assertTrue(all(0 <= v <= 255 for v in out))
        self.assertLess(max(abs(out[i + 3] - out[i]) for i in range(0, (w - 1) * 3, 3)), 70)

    def test_words_can_be_read_on_any_wallpaper(self):
        for wall in ((0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (128, 128, 128)):
            for dark, ink in ((False, (23, 23, 23)), (True, (237, 237, 237))):
                under = tuple(glass.calmed(list(wall), dark))
                for alpha, least in ((1, 7), (0.72, 3)):  # titles, and the quiet words
                    text = tuple(i * alpha + u * (1 - alpha) for i, u in zip(ink, under))
                    self.assertGreater(contrast(text, under), least, (wall, dark, alpha))

    def test_no_wallpaper_still_gives_a_picture(self):
        for path in (None, "/no/such/file.jpg", __file__):
            loader = GdkPixbuf.PixbufLoader()
            loader.write(base64.b64decode(glass.picture(path, True)))
            loader.close()
            self.assertEqual(loader.get_pixbuf().get_width(), glass.WIDE)

    def test_the_sheet_is_good_css_at_any_strength(self):
        light, dark = glass.picture(None, False), glass.picture(None, True)
        for strength in (-5, 10, 60, 100, 900):
            wrong = []
            css = Gtk.CssProvider()
            css.connect("parsing-error", lambda _p, _s, e, wrong=wrong: wrong.append(e.message))
            css.load_from_string(glass.sheet(light, dark, strength))
            self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()
