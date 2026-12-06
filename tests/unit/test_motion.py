import os
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

Gtk.init()

from seek import motion


class MotionTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ("SEEK_REDUCE_MOTION", "SEEK_LIGHT_MOTION")}
        for k in self._saved:
            os.environ.pop(k, None)
        self.w = Gtk.Box()

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_stiffness_matches_spec(self):
        for r, k in ((0.34, 342), (0.30, 439), (0.22, 816), (0.14, 2014), (0.13, 2336)):
            self.assertEqual(round(motion.stiffness(r)), k)

    def test_reduced_is_instant(self):
        os.environ["SEEK_REDUCE_MOTION"] = "1"
        called = []
        a = motion.animate(self.w, motion.prop(self.w, "opacity"), 0.3, "glide",
                           done=lambda: called.append(1))
        self.assertIsNone(a)
        self.assertAlmostEqual(self.w.get_opacity(), 0.3, places=2)  # GTK stores opacity in 8 bits
        self.assertEqual(called, [1])

    def test_light_uses_timed(self):
        os.environ["SEEK_LIGHT_MOTION"] = "1"
        a = motion.animate(self.w, motion.prop(self.w, "opacity"), 0.3, "glide")
        self.assertIsInstance(a, Adw.TimedAnimation)
        self.assertEqual(a.get_duration(), 160)

    def test_spring_params(self):
        a = motion.animate(self.w, motion.prop(self.w, "opacity"), 0.3, "glide")
        self.assertIsInstance(a, Adw.SpringAnimation)
        self.assertAlmostEqual(a.get_spring_params().get_damping_ratio(), 0.82, places=5)

    def test_quick_is_timed_140(self):
        a = motion.animate(self.w, motion.prop(self.w, "opacity"), 0.3, "quick")
        self.assertIsInstance(a, Adw.TimedAnimation)
        self.assertEqual(a.get_duration(), 140)

    def test_params_follow_switches_live(self):
        t = motion.prop(self.w, "opacity")
        a1 = motion.animate(self.w, t, 0.3, "glide")
        os.environ["SEEK_LIGHT_MOTION"] = "1"
        a2 = motion.animate(self.w, t, 0.6, "glide")
        del os.environ["SEEK_LIGHT_MOTION"]
        a3 = motion.animate(self.w, t, 0.9, "glide")
        self.assertIsInstance(a1, Adw.SpringAnimation)
        self.assertIsInstance(a2, Adw.TimedAnimation)
        self.assertIsInstance(a3, Adw.SpringAnimation)

    def test_cancel_pauses_running_and_forgets_it(self):
        # An unmapped widget's animation finishes at once, so stand in a
        # running one the way animate() records it.
        class Running:
            paused = False

            def pause(self):
                self.paused = True

        r = Running()
        self.w.__dict__.setdefault("_seek_animations", {})["opacity"] = r
        self.assertTrue(motion.cancel(self.w, "opacity"))
        self.assertTrue(r.paused)
        self.assertFalse(motion.cancel(self.w, "opacity"))  # nothing left to stop
        self.assertFalse(motion.cancel(Gtk.Box(), "opacity"))  # never animated

    def test_animate_cancels_the_one_before(self):
        class Running:
            paused = False

            def pause(self):
                self.paused = True

        r = Running()
        self.w.__dict__.setdefault("_seek_animations", {})["opacity"] = r
        os.environ["SEEK_REDUCE_MOTION"] = "1"
        motion.animate(self.w, motion.prop(self.w, "opacity"), 0.5, "glide")
        self.assertTrue(r.paused)  # even an instant change stops a running one

    def test_busy_while_animating_and_a_moment_after(self):
        motion._ends = 0.0
        self.assertFalse(motion.busy())
        before = motion.time.monotonic()
        a = motion.animate(self.w, motion.prop(self.w, "opacity"), 0.3, "glide")
        self.assertTrue(motion.busy())
        self.assertEqual(motion.idle_for(), 0.0)
        self.assertAlmostEqual(motion._ends, before + a.get_estimated_duration() / 1000.0, delta=0.05)
        motion._ends = motion.time.monotonic() - motion.QUIET_S + 0.2  # ended a moment ago
        self.assertTrue(motion.busy())
        motion._ends = motion.time.monotonic() - motion.QUIET_S - 0.2
        self.assertFalse(motion.busy())
        self.assertGreater(motion.idle_for(), motion.QUIET_S)

    def test_reduced_motion_is_never_busy(self):
        motion._ends = 0.0
        os.environ["SEEK_REDUCE_MOTION"] = "1"
        motion.animate(self.w, motion.prop(self.w, "opacity"), 0.3, "glide")
        self.assertFalse(motion.busy())

if __name__ == "__main__":
    unittest.main()
