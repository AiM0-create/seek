import os
import tempfile
import unittest

os.environ["SEEK_PROFILE"] = tempfile.mkdtemp()

from seek import storage  # noqa: E402
from seek.web import address_for, bare, host_of, pin_letter, web_settings  # noqa: E402


class PinLetterTests(unittest.TestCase):
    def test_site_uses_its_host(self):
        self.assertEqual(pin_letter("https://www.example.com/a", "Whatever"), "E")

    def test_ip_and_localhost_use_the_title(self):
        for url in ("http://127.0.0.1:8765/", "http://localhost:3000/x", "http://[::1]:80/", "http://192.168.1.5/"):
            self.assertEqual(pin_letter(url, "  dashboard"), "D", url)
            self.assertEqual(pin_letter(url, '"Admin" panel'), "A", url)

    def test_ip_without_a_title_is_a_globe(self):
        self.assertIsNone(pin_letter("http://127.0.0.1/", ""))
        self.assertIsNone(pin_letter("http://localhost/", "   "))
        self.assertIsNone(pin_letter("http://localhost/", "127.0.0.1:8765"))  # not a letter

    def test_no_address_uses_title_then_globe(self):
        self.assertEqual(pin_letter("", "new page"), "N")
        self.assertIsNone(pin_letter("", ""))


class AddressTests(unittest.TestCase):
    def setUp(self):
        self.s = storage.Settings()
        self.s["search_engine"] = "brave"

    def test_domain_gets_https(self):
        self.assertEqual(address_for("example.com", self.s), ("https://example.com", False))

    def test_local_gets_http(self):
        self.assertEqual(address_for("127.0.0.1:8765/a", self.s), ("http://127.0.0.1:8765/a", False))

    def test_words_search(self):
        self.assertEqual(
            address_for("hello world", self.s), ("https://search.brave.com/search?q=hello+world", True)
        )

    def test_scheme_kept(self):
        self.assertEqual(address_for("about:blank", self.s)[0], "about:blank")

    def test_host_of_drops_www(self):
        self.assertEqual(host_of("https://www.a.b.com/x"), "a.b.com")

    def test_bare(self):
        self.assertEqual(bare("https://www.x.org/p"), "x.org/p")


class WebSettingsTests(unittest.TestCase):
    def test_swipe_back_and_forward(self):
        self.assertTrue(web_settings().get_enable_back_forward_navigation_gestures())


if __name__ == "__main__":
    unittest.main()
