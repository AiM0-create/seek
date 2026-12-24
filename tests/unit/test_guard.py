"""What keeps strangers out: file permissions, names, downloads, the launcher."""

import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from seek import shield, storage
from seek.web import origin

REPO = Path(__file__).resolve().parents[2]


class Files(unittest.TestCase):
    def test_only_yours(self):
        for d in (storage.CONFIG, storage.DATA, storage.CACHE):
            self.assertEqual(d.stat().st_mode & 0o777, 0o700)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            storage.write_json(p, {"a": 1})
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_download_names(self):
        with tempfile.TemporaryDirectory() as d:
            for given, kept in (("invoice\u202efdp.desktop", "invoicefdp.desktop"), (".bashrc", "bashrc"),
                                ("..", "download"), ("a\x00\nb.txt", "ab.txt"), ("\u200b", "download"), ("Übung 1.pdf", "Übung 1.pdf")):
                self.assertEqual(storage.download_path(d, given).name, kept)

    def test_started_in_a_strange_folder(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("seek.py", "gi.py", "json.py"):
                (Path(d) / name).write_text("raise SystemExit('planted code ran')")
            (Path(d) / "seek").mkdir()
            line = (REPO / "seek-browser").read_text().splitlines()[-1]
            self.assertIn("python3 -P -m seek", line)
            out = subprocess.run(["python3", "-P", "-c", "import seek, json; print(seek.__file__)"], cwd=d, capture_output=True,
                                 text=True, env={**os.environ, "PYTHONPATH": str(REPO)})
            self.assertEqual(out.stdout.strip(), str(REPO / "seek" / "__init__.py"), out.stderr)


class Lists(unittest.TestCase):
    def answer(self, url, size):
        r = mock.MagicMock()
        r.__enter__.return_value = r
        r.geturl.return_value = url
        r.read.side_effect = io.BytesIO(b"x" * size).read
        return mock.patch("urllib.request.urlopen", return_value=r)

    def test_only_secure_and_of_a_size(self):
        with self.answer("https://a.example/l.txt", 10):
            self.assertEqual(shield.download("https://a.example/l.txt"), b"x" * 10)
        with self.answer("http://a.example/l.txt", 10), self.assertRaises(OSError):
            shield.download("https://a.example/l.txt")
        with mock.patch.object(shield, "MOST_BYTES", 100), self.answer("https://a.example/l.txt", 101), self.assertRaises(OSError):
            shield.download("https://a.example/l.txt")


class Origins(unittest.TestCase):
    def test_origin(self):
        self.assertEqual(origin("https://a.example/x?y#z"), origin("https://a.example/other"))
        self.assertNotEqual(origin("https://a.example/"), origin("http://a.example/"))
        self.assertNotEqual(origin("https://a.example/"), origin("https://b.example/"))
        self.assertIsNone(origin("https://[bad/"))
