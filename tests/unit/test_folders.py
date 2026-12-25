"""Which folder a download goes in."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())

from seek import folders as F  # noqa: E402


class Folders(unittest.TestCase):
    def setUp(self):
        self.home, self.code = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.s = {"downloads_folder": str(self.home), "downloads_sites": {}, "downloads_by_kind": False}

    def at(self, hosts, name="a.zip", mime=""):
        return F.place(self.s, hosts, name, mime)

    def test_kinds(self):
        for name, mime, kind in (
                ("a.PNG", "", "Pictures"), ("a.svg", "", "Pictures"), ("a.mp4", "", "Videos"), ("a.mkv", "", "Videos"),
                ("a.mp3", "", "Music"), ("a.flac", "", "Music"), ("a.pdf", "", "Documents"), ("a.docx", "", "Documents"),
                ("a.xlsx", "", "Documents"), ("a.txt", "", "Documents"), ("a.epub", "", "Documents"), ("a.zip", "", "Archives"),
                ("a.tar.gz", "", "Archives"), ("a.deb", "", "Apps"), ("A.AppImage", "", "Apps"), ("a.exe", "", "Apps"),
                ("photo", "image/jpeg", "Pictures"), ("a.pdf", "image/jpeg", "Documents"), ("a.weird", "", ""), ("", "", "")):
            self.assertEqual(F.kind_of(name, mime), kind, name)

    def test_by_kind(self):
        self.assertEqual(self.at(["a.com"]), (self.home, ""))
        self.s["downloads_by_kind"] = True
        self.assertEqual(self.at(["a.com"]), (self.home / "Archives", ""))
        self.assertEqual(self.at(["a.com"], "a.weird"), (self.home, ""))

    def test_a_site(self):
        self.s["downloads_by_kind"] = True
        F.set_site(self.s, "github.com", self.code)
        for hosts in (["github.com"], ["gist.github.com"], ["news.com", "github.com"]):
            self.assertEqual(self.at(hosts), (self.code, ""), hosts)
        for hosts in (["notgithub.com"], ["github.com.evil.net"], ["com"], []):
            self.assertEqual(self.at(hosts), (self.home / "Archives", ""), hosts)
        F.set_site(self.s, "gist.github.com", self.home)
        self.assertEqual(self.at(["gist.github.com", "github.com"])[0], self.home)
        F.set_site(self.s, "github.com", None)
        self.assertEqual(list(F.rules(self.s)), ["gist.github.com"])

    def test_a_folder_that_isnt_there(self):
        F.set_site(self.s, "a.com", "/media/gone/stick")
        self.assertEqual(self.at(["a.com"]), (self.home, "a.com"))

    def test_the_file_isnt_trusted(self):
        for kept in ([], 3, {"a.com": 3}, {"a.com": "../x"}, {"": "/tmp"}):
            self.s["downloads_sites"] = kept
            self.assertEqual(self.at(["a.com"]), (self.home, ""), kept)


if __name__ == "__main__":
    unittest.main()
