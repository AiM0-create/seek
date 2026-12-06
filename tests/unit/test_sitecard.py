"""The site card's words, the names it gives hidden things, the zoom it
keeps per site and the permissions it remembers for a session."""
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ["SEEK_PROFILE"] = tempfile.mkdtemp()
os.environ.setdefault("GDK_BACKEND", "x11")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

Gtk.init()

from seek import sitecard, storage  # noqa: E402
from seek.web import SitePermissions  # noqa: E402


class Wording(unittest.TestCase):
    def test_https_is_private(self):
        kind, words, icon = sitecard.connection("https://example.com/a")
        self.assertEqual(kind, "safe")
        self.assertEqual(words, "Private connection: what you send can't be read on the way")
        self.assertEqual(icon, "channel-secure-symbolic")

    def test_http_is_not_secure(self):
        kind, words, icon = sitecard.connection("http://example.com/")
        self.assertEqual(kind, "unsafe")
        self.assertEqual(words, "Not secure: anyone on the network can see what you send")
        self.assertEqual(icon, "channel-insecure-symbolic")

    def test_https_with_a_bad_certificate_is_not_secure(self):
        kind, words, _icon = sitecard.connection("https://self-signed.example/", cert_errors=True)
        self.assertEqual(kind, "unsafe")
        self.assertTrue(words.startswith("Not secure"))

    def test_a_file_is_your_own(self):
        self.assertEqual(sitecard.connection("file:///home/me/notes.html")[:2], ("file", "Your own file"))

    def test_no_connection_to_speak_of(self):
        for url in ("about:blank", "", "data:text/html,hi"):
            self.assertIsNone(sitecard.connection(url), url)

    def test_scheme_case_does_not_matter(self):
        self.assertEqual(sitecard.connection("HTTPS://Example.com")[0], "safe")

    def test_heading_names_the_site_over_its_host(self):
        self.assertEqual(sitecard.heading("https://www.example.com/a?b", "Example Domain"),
                         ("Example Domain", "example.com"))
        self.assertEqual(sitecard.heading("http://127.0.0.1:8765/page2.html", ""),
                         ("127.0.0.1", "127.0.0.1:8765"))
        self.assertEqual(sitecard.heading("https://example.com/", "   "), ("example.com", "example.com"))

    def test_heading_names_a_file_over_its_folder(self):
        self.assertEqual(sitecard.heading("file:///home/me/My%20Notes.html", "whatever"),
                         ("My Notes.html", "/home/me"))

    def test_rules_line(self):
        self.assertEqual(sitecard.rules_line("On · 140,123 rules"), "140,123 rules")
        self.assertEqual(sitecard.rules_line("Loading"), "Loading")
        self.assertEqual(sitecard.rules_line(None), "")
        self.assertEqual(sitecard.rules_line("Compiling rules…", "164,327"), "164,327 rules")

    def test_hidden_count(self):
        self.assertEqual(sitecard.hidden_count(1), "1 thing hidden on this site")
        self.assertEqual(sitecard.hidden_count(3), "3 things hidden on this site")


class SelectorNames(unittest.TestCase):
    def name(self, sel):
        return sitecard.describe_selector(sel)

    def test_tag_and_first_class(self):
        self.assertEqual(self.name("div.promo-box.wide"), "Box “promo-box”")

    def test_the_last_part_names_the_element(self):
        self.assertEqual(self.name("#main > div.ad:nth-of-type(2)"), "Box “ad”")
        self.assertEqual(self.name("body > aside"), "Side panel")
        self.assertEqual(self.name("section .card + img.hero"), "Image “hero”")

    def test_an_id(self):
        self.assertEqual(self.name("#cookie-banner"), "Element “cookie-banner”")
        self.assertEqual(self.name("div#cookie-banner.x"), "Box “cookie-banner”")

    def test_escapes_are_read(self):
        # CSS.escape("2col") is "\\32 col": the space belongs to the escape.
        self.assertEqual(self.name("div.\\32 col"), "Box “2col”")
        self.assertEqual(self.name("div.a\\:b > span"), "Text")
        self.assertEqual(self.name("div > span.a\\:b"), "Text “a:b”")

    def test_brackets_and_pseudo_classes_are_skipped(self):
        self.assertEqual(self.name('a[href="x y > z"].more'), "Link “more”")
        self.assertEqual(self.name("li:nth-of-type(3)"), "List item")

    def test_unknown_tags(self):
        self.assertEqual(self.name("ytd-banner.top"), "ytd-banner element “top”")
        self.assertEqual(self.name("H2"), "Heading")
        self.assertEqual(self.name(""), "Element")


class Zooms(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "zoom.json"

    def test_remembered_per_host_and_kept_on_disk(self):
        z = storage.ZoomStore(self.path)
        self.assertEqual(z.get("example.com"), 1.0)
        self.assertEqual(z.set("example.com", 1.1000000001), 1.1)
        self.assertEqual(json.loads(self.path.read_text()), {"example.com": 1.1})
        self.assertEqual(storage.ZoomStore(self.path).get("example.com"), 1.1)
        self.assertEqual(storage.ZoomStore(self.path).get("other.org"), 1.0)

    def test_back_to_100_is_forgotten(self):
        z = storage.ZoomStore(self.path)
        z.set("example.com", 1.5)
        z.set("example.com", 1.0)
        self.assertEqual(json.loads(self.path.read_text()), {})
        self.assertEqual(z.get("example.com"), 1.0)

    def test_clamped(self):
        z = storage.ZoomStore(self.path)
        self.assertEqual(z.set("a.com", 9), 3.0)
        self.assertEqual(z.set("b.com", 0.01), 0.3)

    def test_no_host_no_memory(self):
        z = storage.ZoomStore(self.path)
        z.set("", 2.0)
        self.assertEqual(z.get(""), 1.0)
        self.assertFalse(self.path.exists())

    def test_a_private_store_writes_nothing(self):
        z = storage.ZoomStore(None)
        z.set("example.com", 2.0)
        self.assertEqual(z.get("example.com"), 2.0)

    def test_a_broken_file_is_ignored(self):
        self.path.write_text('{"ok.com": 1.2, "bad.com": "big", "worse.com": true, "3": 50}')
        z = storage.ZoomStore(self.path)
        self.assertEqual((z.get("ok.com"), z.get("bad.com"), z.get("worse.com"), z.get("3")),
                         (1.2, 1.0, 1.0, 3.0))
        self.path.write_text("[1, 2]")
        self.assertEqual(storage.ZoomStore(self.path).get("ok.com"), 1.0)


class Permissions(unittest.TestCase):
    def test_answered_once_for_every_kind_asked(self):
        p = SitePermissions()
        self.assertIsNone(p.answer("a.com", ["location"]))
        p.set("a.com", "location", True)
        self.assertIs(p.answer("a.com", ["location"]), True)
        self.assertIsNone(p.answer("b.com", ["location"]))
        p.set("a.com", "camera", False)
        self.assertIsNone(p.answer("a.com", ["camera", "microphone"]))
        p.set("a.com", "microphone", True)
        self.assertIsNone(p.answer("a.com", ["camera", "microphone"]))  # answered two ways: ask
        self.assertEqual(p.of("a.com"), [("camera", False), ("microphone", True), ("location", True)])

    def test_forget(self):
        p = SitePermissions()
        p.set("a.com", "notifications", False)
        p.forget("a.com", "notifications")
        self.assertEqual(p.of("a.com"), [])
        self.assertIsNone(p.answer("a.com", ["notifications"]))
        p.forget("nobody.com", "camera")  # nothing to forget is fine

    def test_unknown_kinds_and_no_host_are_not_kept(self):
        p = SitePermissions()
        p.set("a.com", "clipboard", True)
        p.set("", "camera", True)
        self.assertEqual((p.of("a.com"), p.of("")), ([], []))
        self.assertIsNone(p.answer("a.com", []))


if __name__ == "__main__":
    unittest.main()
