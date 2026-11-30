import os
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk

Gtk.init()

from seek import motion
from seek.scalebin import ScaleBin


class ScaleBinTest(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.get("SEEK_REDUCE_MOTION")

    def tearDown(self):
        if self._saved is None:
            os.environ.pop("SEEK_REDUCE_MOTION", None)
        else:
            os.environ["SEEK_REDUCE_MOTION"] = self._saved

    def test_scale_defaults_to_one(self):
        self.assertEqual(ScaleBin().props.scale, 1.0)

    def test_scale_set_and_get(self):
        b = ScaleBin()
        b.props.scale = 0.97
        self.assertAlmostEqual(b.props.scale, 0.97)
        b.set_property("scale", 1.2)
        self.assertAlmostEqual(b.get_property("scale"), 1.2)

    def test_child(self):
        b = ScaleBin()
        label = Gtk.Label(label="x")
        b.set_child(label)
        self.assertIs(b.get_child(), label)
        self.assertIs(label.get_parent(), b)
        other = Gtk.Label(label="y")
        b.set_child(other)
        self.assertIsNone(label.get_parent())
        self.assertIs(b.get_child(), other)

    def test_press_animation_is_instant_when_reduced(self):
        os.environ["SEEK_REDUCE_MOTION"] = "1"
        b = ScaleBin()
        b.set_child(Gtk.Label(label="x"))
        a = motion.animate(b, motion.prop(b, "scale"), 0.97, "press")
        self.assertIsNone(a)
        self.assertAlmostEqual(b.props.scale, 0.97)


if __name__ == "__main__":
    unittest.main()
