"""Boards: what is kept, moved and thrown away, and what is fetched for a link."""
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())

import gi  # noqa: E402

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib  # noqa: E402

from seek import grab as G  # noqa: E402
from seek.boards import Boards, kind_of, youtube  # noqa: E402


def png(w, h):
    p = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, w, h)
    p.fill(0x336699FF)
    return bytes(p.save_to_bufferv("png", [], [])[1])


def turn(until, most=10):
    """The main loop, until until() or `most` seconds."""
    late = []
    GLib.timeout_add_seconds(most, lambda: late.append(1) and False)
    while not until() and not late:
        GLib.MainContext.default().iteration(True)
    return bool(until())


class Kept(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.b = Boards(self.dir / "boards.json", self.dir / "boards")

    def again(self):
        return Boards(self.dir / "boards.json", self.dir / "boards")

    def test_videos(self):
        for url in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3", "https://youtu.be/dQw4w9WgXcQ?si=x",
                    "https://m.youtube.com/shorts/dQw4w9WgXcQ"):
            self.assertEqual((youtube(url), kind_of(url)), ("dQw4w9WgXcQ", "video"), url)
        for url in ("https://www.youtube.com/@someone", "https://notyoutube.com/watch?v=dQw4w9WgXcQ",
                    "https://youtu.be/../x", "https://youtube.com/watch?v=a%26b%3Dcccccc"):
            self.assertIsNone(youtube(url), url)

    def test_the_same_link_twice(self):
        board = self.b.new(" Shoes ")
        one = self.b.add(board, "link", "https://a.example/")
        self.assertIs(self.b.add(board, "link", "https://a.example/", note="Look"), one)
        self.assertEqual((board["title"], len(board["items"]), one["note"]), ("Shoes", 1, "Look"))

    def test_moving(self):
        a, c = self.b.new("A"), self.b.new("C")
        one, two, three = (self.b.add(a, "note", note=n) for n in "123")
        self.b.move(one, a, three)
        self.assertEqual([i["note"] for i in a["items"]], ["1", "3", "2"])
        self.b.move(one, a, one)
        self.b.move(three, c)
        self.assertEqual([[i["note"] for i in b["items"]] for b in self.again().list], [["3"], ["1", "2"]])

    def test_pictures_go_with_what_had_them(self):
        got = []
        G.keep(self.b.folder, png(900, 600), lambda *a: got.append(a))
        self.assertTrue(turn(lambda: got))
        pic, size = got[0]
        self.assertEqual((size, pic[-4:]), ((480, 320), ".png"))
        board = self.b.new("A")
        item = self.b.add(board, "picture", pic=pic, size=size)
        self.assertTrue(self.b.small(item).exists() and self.b.whole(item).exists())
        self.assertEqual(self.b.whole(item).stat().st_mode & 0o77, 0)
        self.b.remove(board)
        self.assertEqual(list(self.b.folder.iterdir()), [])

    def test_what_is_no_picture(self):
        got = []
        G.keep(self.b.folder, b"<html>no", lambda *a: got.append(a))
        self.assertTrue(turn(lambda: got))
        self.assertEqual((got, list(self.b.folder.iterdir())), ([("", (0, 0))], []))

    def test_a_broken_file(self):
        ok = {"id": "2", "kind": "link", "url": "https://a.example/"}
        (self.dir / "boards.json").write_text(__import__("json").dumps([3, {"id": "1", "items": [
            None, ok, {**ok, "url": "javascript:x"}, {**ok, "kind": "picture", "pic": "../../etc/passwd"}, {**ok, "w": "x", "pic": "/x"}]}]))
        b = self.again().list
        self.assertEqual([(i["kind"], i["pic"], i["w"]) for i in b[0]["items"]], [("link", "", 0)] * 2)


class Fetched(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen = seen = []

        class Site(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                seen.append((self.path, self.headers.get("Cookie")))
                kind, body = {"/page": ("text/html; charset=utf-8", "<title>No</title><meta property='og:title' content='A  “good” one'>"
                                        "<meta property='og:image' content='/pic.png?a=1&amp;b=2'>".encode()),
                              "/pic.png?a=1&b=2": ("image/png", png(300, 600)),
                              "/just.png": ("image/png", png(50, 50))}.get(self.path, ("", b""))
                self.send_response(200 if kind else 404)
                self.send_header("Content-Type", kind or "text/plain")
                self.send_header("Set-Cookie", "a=1")
                self.end_headers()
                self.wfile.write(body)

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.at = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.b = Boards(d / "boards.json", d / "boards")
        self.board = self.b.new("A")

    def test_a_page(self):
        item = self.b.add(self.board, "link", self.at + "/page")
        G.fetch(self.b, item)
        self.assertTrue(turn(lambda: item["pic"]))
        self.assertEqual((item["title"], item["w"], item["h"]), ("A “good” one", 300, 600))
        self.assertEqual([c for _p, c in self.seen], [None] * len(self.seen))

    def test_an_address_that_is_a_picture(self):
        item = self.b.add(self.board, "link", self.at + "/just.png")
        G.fetch(self.b, item)
        self.assertTrue(turn(lambda: item["kind"] == "picture"))

    def test_gone_meanwhile(self):
        item = self.b.add(self.board, "link", self.at + "/page")
        G.fetch(self.b, item)
        self.b.take_out(item)
        turn(lambda: False, 1)
        self.assertFalse(self.b.folder.exists() and list(self.b.folder.iterdir()))

    def test_a_page_cant_point_home(self):
        self.assertEqual(G.picture_at("/a.png", "https://a.example.com/b/"), "https://a.example.com/a.png")
        for src in ("http://192.168.1.1/x", "http://localhost:80/", "http://127.0.0.1/", "file:///etc/passwd", "http://[::1]/", "http://["):
            self.assertEqual(G.picture_at(src, "https://a.example.com/"), "", src)


if __name__ == "__main__":
    unittest.main()
