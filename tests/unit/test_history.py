"""The history's ranking, its memory and the days it is shown under."""
import os
import tempfile
import time
import unittest

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())

from seek import history  # noqa: E402
from seek.history import DAY, History, day_name, fit, page_key, trails  # noqa: E402


class Ranking(unittest.TestCase):
    def setUp(self):
        self.h = History(":memory:")

    def add(self, url, title="", count=1, days=0):
        self.h.db.execute("INSERT INTO visits VALUES(?,?,?,?,0)", (url, title, count, time.time() - days * DAY))
        self.h._places = None

    def urls(self, text):
        return [u for u, _ in self.h.search(text)]

    def test_a_deep_visit_counts_for_the_home_page(self):
        self.add("https://github.com/WebKit/WebKit", "WebKit", 5)
        self.assertEqual(self.urls("git")[0], "https://github.com/")
        self.assertIn("https://github.com/WebKit/WebKit", self.urls("git"))

    def test_the_home_page_isnt_offered_twice(self):
        self.add("https://www.example.com/", "Example")
        self.add("https://www.example.com/a", "A")
        self.assertEqual(self.urls("exam").count("https://www.example.com/"), 1)

    def test_popular_beats_rare_and_lately_beats_long_ago(self):
        self.add("https://news.one.com/", "News", 40, days=300)
        self.add("https://news.two.com/", "News", 5)
        self.assertEqual(self.urls("news")[0], "https://news.two.com/")

    def test_the_start_of_an_address_beats_a_word_in_a_title(self):
        self.add("https://other.org/", "All about mail", 20)
        self.add("https://mail.example.com/", "Inbox", 5)
        self.assertEqual(self.urls("mail")[0], "https://mail.example.com/")

    def test_short_text_only_finds_hosts(self):
        self.add("https://a.com/xylophone", "Xylophone")
        self.assertEqual(self.urls("xy"), [])
        self.assertEqual(self.urls("xyl"), ["https://a.com/xylophone"])

    def test_fit(self):
        self.assertEqual(fit("git", ["git"], "github.com/", ""), 4)
        self.assertEqual(fit("hub", ["hub"], "my-hub.com/", ""), 3)
        self.assertEqual(fit("quiet art", ["quiet", "art"], "a.com/", "the quiet article"), 2)
        self.assertEqual(fit("rticl", ["rticl"], "a.com/", "the quiet article"), 1)
        self.assertEqual(fit("zebra", ["zebra"], "a.com/", "the quiet article"), 0)

    def test_trails(self):
        self.assertEqual(trails("a.com/b/c?q=1"), ["a.com", "a.com/b", "a.com/b/c", "a.com/b/c?q=1"])
        self.assertEqual(trails("a.com/"), ["a.com"])

    def test_two_thousand_pages_are_quick(self):
        for i in range(2000):
            self.add(f"https://site{i % 300}.com/page/{i}", f"Page number {i}")
        self.h.search("site")
        t = time.perf_counter()
        self.h.search("page 19")
        self.assertLess(time.perf_counter() - t, 0.1)


class Memory(unittest.TestCase):
    def setUp(self):
        self.h = History(":memory:")

    def test_what_a_page_is(self):
        self.assertEqual(page_key("HTTPS://user:pw@Example.COM#top"), "https://example.com/")
        self.assertEqual(page_key("http://a.com:8080/x?y=1#z"), "http://a.com:8080/x?y=1")
        for other in ("about:blank", "seek://settings", "data:text/html,x", "", None, "http://[bad"):
            self.assertIsNone(page_key(other))

    def test_the_least_used_go_first(self):
        self.addCleanup(setattr, history, "KEEP", history.KEEP)
        self.addCleanup(setattr, history, "SLACK", history.SLACK)
        history.KEEP, history.SLACK = 3, 1
        for i in range(4):
            self.h.visit(f"https://a.com/{i}")
        for _ in range(3):
            self.h.visit("https://a.com/0")
        self.h.visit("https://a.com/new")
        left = [u for u, *_ in self.h.entries()]
        self.assertEqual(len(left), 3)
        self.assertIn("https://a.com/0", left)

    def test_delete_and_clear_since(self):
        now = time.time()
        self.h.db.execute("INSERT INTO visits VALUES('https://old.com/','Old',1,?,0)", (now - 5 * DAY,))
        self.h.visit("https://new.com/", "New")
        self.h.visit("https://gone.com/")
        self.h.delete(["https://gone.com/"])
        self.assertEqual([u for u, *_ in self.h.entries()], ["https://new.com/", "https://old.com/"])
        self.assertEqual([u for u, *_ in self.h.entries("old")], ["https://old.com/"])
        self.h.clear(now - 60)
        self.assertEqual([u for u, *_ in self.h.entries()], ["https://old.com/"])
        self.h.clear()
        self.assertEqual(self.h.entries(), [])

    def test_days(self):
        now = time.mktime((2026, 12, 23, 1, 0, 0, 0, 0, -1))
        self.assertEqual(day_name(now, now), "Today")
        self.assertEqual(day_name(now - 2 * 3600, now), "Yesterday")
        self.assertEqual(day_name(now - 3 * DAY, now), "Sunday")
        self.assertEqual(day_name(now - 9 * DAY, now), "Monday 14 December")
        self.assertEqual(day_name(now - 365 * DAY, now), "Tuesday 23 December 2025")


if __name__ == "__main__":
    unittest.main()
