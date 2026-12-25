import unittest

from seek.settings_index import find, matches, named

ROWS = [("Where the tabs are", "where the tabs are sidebar left right top bottom hide"),
        ("Address bar above the page", "address bar above the page search bar url"),
        ("Search with", "search with search engine google")]
TEXTS = [t for _n, t in ROWS]


class Words(unittest.TestCase):
    def test_a_wish_finds_its_setting(self):
        for query, at in (("how do I move the tabs to the bottom", 0), ("hide address bar", 1), ("change search engine", 2)):
            self.assertEqual(find(TEXTS, query), [at], query)
            self.assertEqual(named(ROWS, query)[:1], [at], query)

    def test_nothing_from_only_small_words(self):
        self.assertEqual(named(ROWS, "how to"), [])
        self.assertFalse(matches(TEXTS[0], ""))

    def test_the_web_is_left_alone(self):
        for query in ("weather tomorrow", "tabs guitar", "bar near me", "we"):
            self.assertEqual(named(ROWS, query), [], query)


if __name__ == "__main__":
    unittest.main()
