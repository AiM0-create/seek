"""A session file -- including a real GTK 3 one -- reads back safely."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from seek import session

FIXTURE = Path(__file__).resolve().parents[1] / "site" / "gtk3-session.json"


class Gtk3Session(unittest.TestCase):
    def setUp(self):
        self.windows = session.parse_session(json.loads(FIXTURE.read_text()))

    def test_six_tabs_with_every_key(self):
        self.assertEqual(len(self.windows), 1)
        tabs = self.windows[0]["tabs"]
        self.assertEqual(len(tabs), 6)
        for i, t in enumerate(tabs):
            self.assertEqual(set(t), {"url", "title", "pinned", "home", "state", "left", "group"})
            self.assertTrue(t["url"].startswith("http://127.0.0.1:8765/"))
            # The three local tabs keep their GTK 3 state; the three that were
            # remote pages were pointed at local ones and lost theirs.
            (self.assertIsNotNone if i < 3 else self.assertIsNone)(t["state"])
        self.assertTrue(tabs[0]["pinned"])
        self.assertEqual(tabs[0]["home"], "http://127.0.0.1:8765/article.html")
        self.assertEqual(tabs[2]["url"], "http://127.0.0.1:8765/video.html")

    def test_window_defaults(self):
        w = self.windows[0]
        self.assertEqual(w["active"], 0)  # the pinned article, restored from its GTK 3 state
        self.assertEqual(w["size"], [1280, 820])
        self.assertIs(w["folded"], False)  # no "folded" key; sidebar was shown


class Malformed(unittest.TestCase):
    def test_garbage_state_falls_back_to_url(self):
        data = {"version": 1, "windows": [{"tabs": [
            {"url": "https://a.example/", "state": "!!not base64!!"},
            {"url": "https://b.example/", "state": 12345},
            {"url": "https://c.example/", "pinned": True, "home": "https://c.example/home", "state": "%%%"},
        ]}]}
        tabs = session.parse_session(data)[0]["tabs"]
        self.assertEqual([t["state"] for t in tabs], [None, None, None])
        self.assertEqual(tabs[0]["url"], "https://a.example/")
        self.assertEqual(tabs[2]["url"], "https://c.example/home")  # a put-down pin goes home

    def test_missing_keys_get_defaults(self):
        w = session.parse_session({"windows": [{"tabs": [{"url": "https://a.example/"}]}]})[0]
        self.assertEqual(w["active"], 0)
        self.assertEqual(w["size"], list(session.DEFAULT_SIZE))
        self.assertIs(w["folded"], False)
        self.assertEqual(w["tabs"][0], {"url": "https://a.example/", "title": "", "pinned": False,
                                        "home": None, "state": None, "left": None, "group": None})

    def test_hidden_sidebar_reads_as_folded(self):
        w = session.parse_session({"windows": [{"sidebar": False, "tabs": [{"url": "x"}]}]})[0]
        self.assertIs(w["folded"], True)

    def test_nonsense_never_raises(self):
        for data in (None, [], "x", 3, {"windows": "x"}, {"windows": [None, 1, {"tabs": "x"}]},
                     {"windows": [{"tabs": [None, {}, {"url": 5}], "active": "x", "size": [0, "a"]}]},
                     {"windows": [{"tabs": [{"url": "u"}], "active": 99, "size": [1, 2, 3], "folded": "yes"}]}):
            result = session.parse_session(data)
            self.assertIsInstance(result, list)
        w = session.parse_session(
            {"windows": [{"tabs": [{"url": "u"}], "active": 99, "size": [1, 2, 3], "folded": "yes"}]})[0]
        self.assertEqual(w["active"], 0)
        self.assertEqual(w["size"], list(session.DEFAULT_SIZE))

    def test_round_trip_keeps_folded(self):
        rec = session.session_record([session.window_record(
            [{"url": "u", "title": "t", "pinned": False, "home": None, "state": None}], 0, True, (900, 600))])
        w = session.parse_session(json.loads(json.dumps(rec)))[0]
        self.assertIs(w["folded"], True)
        self.assertIs(w["sidebar"], False)
        self.assertEqual(w["size"], [900, 600])


class Splits(unittest.TestCase):
    def test_kept_by_place_among_the_tabs_that_stay(self):
        tabs = [{"url": "a"}, {"title": "nothing to open"}, {"url": "b"}, {"url": "c", "left": 1700000000}]
        w = session.parse_session({"windows": [{"tabs": tabs, "splits": [[2, 3, 0.4]]}]})[0]
        self.assertEqual(w["splits"], [(1, 2, 0.4)])
        self.assertEqual([t["left"] for t in w["tabs"]], [None, None, 1700000000])

    def test_nonsense_is_dropped(self):
        tabs = [{"url": "a"}, {"url": "b"}, {"url": "c"}]
        for bad in (None, 3, [None], [[0, 1]], [[0, 0, 0.5]], [[0, 9, 0.5]], [[0, 1, 2]], [["0", 1, 0.5]], [[True, 0, 0.5]]):
            self.assertEqual(session.parse_session({"windows": [{"tabs": tabs, "splits": bad}]})[0]["splits"], [], bad)
        w = session.parse_session({"windows": [{"tabs": tabs, "splits": [[0, 1, 0.5], [1, 2, 0.5]]}]})[0]
        self.assertEqual(w["splits"], [(0, 1, 0.5)])


class EmptyWindows(unittest.TestCase):
    def test_windows_without_tabs_are_skipped(self):
        good = {"tabs": [{"url": "http://a/"}]}
        for empty in ({"tabs": []}, {}, {"tabs": None}, {"tabs": "x"}, {"tabs": [None, 3, {"title": "t"}]}, 7, None):
            got = session.parse_session({"windows": [empty, good, empty]})
            self.assertEqual(len(got), 1, empty)
            self.assertEqual(got[0]["tabs"][0]["url"], "http://a/")
        self.assertEqual(session.parse_session({"windows": [{"tabs": []}]}), [])


class DownloadPath(unittest.TestCase):
    def test_numbers_a_taken_name(self):
        os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())
        from seek.storage import download_path
        d = Path(tempfile.mkdtemp())
        self.assertEqual(download_path(d, "a.pdf"), d / "a.pdf")
        (d / "a.pdf").touch()
        self.assertEqual(download_path(d, "a.pdf"), d / "a (2).pdf")
        (d / "a (2).pdf").touch()
        self.assertEqual(download_path(d, "a.pdf"), d / "a (3).pdf")
        self.assertEqual(download_path(d, "../../etc/passwd"), d / "passwd")
        self.assertEqual(download_path(d, ""), d / "download")


if __name__ == "__main__":
    unittest.main()
