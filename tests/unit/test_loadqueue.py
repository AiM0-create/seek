import unittest

from seek.loadqueue import LIMIT_S, LoadQueue


class LoadQueueTests(unittest.TestCase):
    def setUp(self):
        self.started = []
        self.q = LoadQueue(6)

    def ask(self, k, visible=False):
        self.q.ask(k, lambda: self.started.append(k), visible)

    def test_six_at_once(self):
        for k in range(10):
            self.ask(k)
        self.assertEqual(self.started, [0, 1, 2, 3, 4, 5])
        self.q.done(0)
        self.assertEqual(self.started, [0, 1, 2, 3, 4, 5, 6])
        self.q.done(1)
        self.assertEqual(self.started[-1], 7)

    def test_visible_never_waits(self):
        for k in range(6):
            self.ask(k)
        self.ask("v", visible=True)
        self.assertEqual(len(self.q.running), 7)
        self.assertIn("v", self.started)

    def test_shown_jumps_queue(self):
        for k in range(10):
            self.ask(k)
        self.q.shown(9)
        self.assertEqual(self.started[-1], 9)
        self.q.done(0)
        self.q.done(1)
        self.assertEqual(self.started[-1], 6)

    def test_a_page_that_never_finishes_loses_its_turn(self):
        timers = []
        self.q = LoadQueue(1, lambda s, fn: timers.append((s, fn)))
        self.ask("stuck")
        self.ask("next")
        self.assertEqual((self.started, timers[0][0]), (["stuck"], LIMIT_S))
        timers[0][1]()
        self.assertEqual(self.started, ["stuck", "next"])
        timers[0][1]()  # late, for a turn already over
        self.assertEqual(self.q.running, {"next"})


if __name__ == "__main__":
    unittest.main()
