import unittest

from seek.loadqueue import LoadQueue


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


if __name__ == "__main__":
    unittest.main()
