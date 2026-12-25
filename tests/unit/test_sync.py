import json
import os
import tempfile
import unittest
from pathlib import Path

from seek import sync as S


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.folder, self.phrase, self.key = S.set_up(self.dir)

    def go(self, me, state, tree=(), visits=None, passwords=None, now=100.0, key=None):
        current = {"settings": {"set:theme": "dark"}}
        if passwords is not None:
            current["passwords"] = passwords
        here = {"name": me[0], "tree": list(tree), "current": current, "history": visits}
        return S.exchange(self.folder, key or self.key, me, here, state, now, True)

    def test_the_phrase(self):
        self.assertRegex(self.phrase, r"^[a-z2-9]{6}(-[a-z2-9]{6}){3}$")
        _f, phrase, key = S.set_up(self.dir, f"  {self.phrase.upper().replace('-', ' ')}\n")
        self.assertEqual((phrase, key), (self.phrase, self.key))
        with self.assertRaises(S.Trouble):
            S.set_up(self.dir, S.new_phrase())
        with self.assertRaises(FileExistsError):
            S.set_up(self.dir)  # never over the first one's key
        with self.assertRaises(S.Trouble):
            S.set_up(tempfile.mkdtemp(), self.phrase)

    def test_two_computers(self):
        a, b = "a" * 16, "b" * 16
        mark = {"id": "1", "title": "Zebra-title", "url": "https://zebra.example/"}
        one = self.go(a, {}, [mark], {"https://seen.example/": ["Seen", 1, 50.0]}, {"pw:x": ["https", "Zebra-secret"]})
        two = self.go(b, {}, [], {}, {})
        self.assertIn("bm:1", two["items"])
        self.assertEqual(two["items"]["pw:x"][0], ["https", "Zebra-secret"])
        self.assertEqual(two["visits"], {"https://seen.example/": ["Seen", 1, 50.0]})
        self.assertEqual([c[0] for c in two["computers"]], ["a"])
        everything = b"".join(f.read_bytes() for f in self.folder.iterdir())
        for word in (b"ebra", b"seen", b"theme", b"bookmark", self.phrase.encode()):
            self.assertNotIn(word, everything)
        for f in self.folder.glob("*.seek"):
            self.assertLess(f.stat().st_size % S.PAD, 64)  # sizes tell little
        # At rest, a file isn't written again.
        before = (self.folder / f"{a}.seek").stat().st_mtime_ns
        self.go(a, one, [mark], {"https://seen.example/": ["Seen", 1, 50.0]}, {"pw:x": ["https", "Zebra-secret"]}, 200.0)
        self.assertEqual((self.folder / f"{a}.seek").stat().st_mtime_ns, before)

    def test_history_cleared_elsewhere_goes_here(self):
        a, b = "a" * 16, "b" * 16
        self.go(a, {"history": {"gone": {}, "cleared": [[0, 90.0]]}}, visits={})
        out = self.go(b, {}, visits={"https://old/": ["", 1, 50.0], "https://new/": ["", 1, 95.0]})
        self.assertEqual((out["drop"], list(out["visits"])), (["https://old/"], ["https://new/"]))

    def test_meddled_with(self):
        a, b = "a" * 16, "b" * 16
        self.go(a, {}, [{"id": "1", "title": "T", "url": "https://t/"}])
        file = self.folder / f"{a}.seek"
        good = file.read_bytes()
        for bad in (good[:-1] + bytes([good[-1] ^ 1]), b"", b"junk", good[:20]):
            file.write_bytes(bad)
            out = self.go(b, {})
            self.assertEqual((out["computers"], out["unread"]), ([], 1))
        file.write_bytes(good)
        os.rename(file, self.folder / f"{'c' * 16}.seek")  # one computer's passed off as another's
        self.assertEqual(self.go(b, {})["unread"], 1)
        os.unlink(self.folder / f"{'c' * 16}.seek")
        secret = self.dir / "secret"
        secret.write_bytes(good)
        os.symlink(secret, file)
        self.assertEqual(self.go(b, {})["computers"], [])

    def test_a_folder_that_went_away(self):
        with self.assertRaises(S.Trouble):
            S.exchange(self.dir / "gone", self.key, "a" * 16, {}, {}, 1, False)
        self.assertFalse((self.dir / "gone").exists())
        (self.folder / S.KEY_FILE).unlink()
        with self.assertRaises(S.Trouble):
            self.go("a" * 16, {})
        S.set_up(self.dir)
        with self.assertRaises(S.Trouble):
            self.go("a" * 16, {})  # the old key

    def test_settings_from_elsewhere(self):
        for name, value, ok in (("theme", "dark", True), ("theme", "pink", False), ("search_engine", "https://x/?q={}", True),
                                ("search_engine", "javascript:{}", False), ("peek", "yes", False),
                                ("passwords_never", ["a"], True), ("passwords_never", [1], False), ("darken_sites", {"a": 1}, False)):
            self.assertEqual(S.fits(name, value), ok, (name, value))
        self.assertTrue(set(S.SHARED) <= set(S.storage.DEFAULT_SETTINGS))
        self.assertTrue(json.dumps(S.SHARED))


if __name__ == "__main__":
    unittest.main()
