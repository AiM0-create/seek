"""What was typed: addresses, sites, slips, and trackers."""
import unittest

from seek import address as A


class Addresses(unittest.TestCase):
    def test_addresses(self):
        for typed, url in {
            "example.com": "https://example.com", "Example.com/A?b=c#d": "https://Example.com/A?b=c#d",
            "localhost": "http://localhost", "localhost:3000/x": "http://localhost:3000/x",
            "box:8080": "http://box:8080", "0.0.0.0:80": "http://localhost:80", "http://0.0.0.0:5/x": "http://localhost:5/x",
            "192.168.1.1": "http://192.168.1.1", "172.20.0.1": "http://172.20.0.1", "172.40.0.1": "https://172.40.0.1",
            "8.8.8.8": "https://8.8.8.8", "printer.local": "http://printer.local", "[::1]:8000": "http://[::1]:8000",
            "http://a.b": "http://a.b", "seek://settings": "seek://settings", "about:blank": "about:blank",
            "bücher.de": "https://bücher.de", "a-b.co.uk": "https://a-b.co.uk",
        }.items():
            self.assertEqual(A.parse(typed), url, typed)

    def test_words(self):
        for typed in ("", "cats", "two words", "example.com is down", "1.2.3", "3.14", "me@example.com", "-a.com",
                      "a..com", "what?", "javascript:alert(1)", "ftp://a.com", "note:this", "a.com:99999", "nas:²", "300.1.1.1"):
            self.assertIsNone(A.parse(typed), typed)

    def test_local(self):
        for h in ("localhost", "10.0.0.1", "nas", "::1", "a.home.arpa"):
            self.assertTrue(A.is_local(h), h)
        for h in ("example.com", "11.0.0.1", "localhost.com"):
            self.assertFalse(A.is_local(h), h)


class Sites(unittest.TestCase):
    def test_which(self):
        self.assertEqual(A.site_for("yt").name, "YouTube")
        self.assertEqual(A.site_for("wiki").name, "Wikipedia")
        self.assertEqual(A.site_for("youtube.com").name, "YouTube")
        for t in ("y", "zzz", "youtube.com/x"):
            self.assertIsNone(A.site_for(t))
        often = {"spotify": 0, "stackoverflow.com": 40}
        self.assertEqual(A.site_for("s", often.get), None)
        self.assertEqual(A.site_for("st", lambda h: often.get(h, 0)).name, "Stack Overflow")

    def test_keywords(self):
        site, words = A.keyword("yt lo-fi beats & more")
        self.assertEqual(site.url(words), "https://www.youtube.com/results?search_query=lo-fi%20beats%20%26%20more")
        for t in ("yt", "claude monet", "maps", "hello world"):
            self.assertIsNone(A.keyword(t), t)

    def test_every_site_reads_its_own_searches_back(self):
        for s in A.SITES:
            self.assertEqual(s.query_of(s.url("two words")), "two words", s.name)
            self.assertIsNone(s.query_of(f"https://{s.host}/"), s.name)


class Slips(unittest.TestCase):
    def test_near(self):
        for typed, word in (("githb", "github"), ("gihtub", "github"), ("igthub", "github"), ("wikipdeia", "wikipedia"),
                            ("youtbe", "youtube"), ("git", "github")):
            self.assertTrue(A.nearly(typed, word), (typed, word))
        for typed, word in (("gti", "git"), ("hithub", "github"), ("gixxub", "github"), ("mail", "github")):
            self.assertFalse(A.nearly(typed, word), (typed, word))


class Clean(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(A.clean("https://a.com/?b=1&utm_source=x&c=%20&fbclid=9#h"), "https://a.com/?b=1&c=%20#h")
        self.assertEqual(A.clean("https://a.com/?utm_medium=x"), "https://a.com/")
        self.assertEqual(A.clean("https://youtu.be/x?si=1&t=3"), "https://youtu.be/x?t=3")
        for same in ("https://a.com/?si=1", "https://a.com/x", "https://a.com/?sig=1&utm_source=x"):
            self.assertEqual(A.clean(same), same)


if __name__ == "__main__":
    unittest.main()
