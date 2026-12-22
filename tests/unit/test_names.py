"""Host names in other alphabets: shown only when they can't pass for Latin."""
import os
import tempfile
import unittest

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())
from seek import names  # noqa: E402
from seek.web import at_rest  # noqa: E402


def x(label):
    return "xn--" + label.encode("punycode").decode()


class Names(unittest.TestCase):
    def test_shown_in_their_own_letters(self):
        for name in ("münchen", "東京", "東京tokyo", "한국", "ไทย", "भारत", "café"):
            self.assertEqual(names.display(x(name) + ".com"), name + ".com")

    def test_shown_as_punycode(self):
        for name in ("аррӏе", "ελλάδα", "faceſ", "googĸe", "аpple", "aー", "東京한국", "ɡoogle"):
            self.assertEqual(names.display(x(name) + ".com"), x(name) + ".com", name)

    def test_one_bad_label_is_enough(self):
        host = f"{x('münchen')}.{x('аррӏе')}.com"
        self.assertEqual(names.display(host), host)

    def test_typed_in_other_letters(self):
        self.assertEqual(names.display("аррӏе.com"), x("аррӏе") + ".com")
        self.assertEqual(names.address("https://аррӏе.com/a?b"), f"https://{x('аррӏе')}.com/a?b")
        self.assertEqual(names.address("https://a.com@evil.example/"), "https://a.com@evil.example/")
        self.assertEqual(names.display("xn--"), "xn--")

    def test_at_rest(self):
        self.assertEqual(at_rest("https://www.news.bbc.co.uk/a?b=1"), ("news.", "bbc.co.uk", "/a?b=1"))
        self.assertEqual(at_rest(f"https://shop.{x('münchen')}.de/"), ("shop.", "münchen.de", ""))
        self.assertEqual(at_rest("http://127.0.0.1:80/x"), ("", "127.0.0.1", ":80/x"))
        self.assertEqual(at_rest("http://localhost:3000/"), ("", "localhost", ":3000"))


if __name__ == "__main__":
    unittest.main()
