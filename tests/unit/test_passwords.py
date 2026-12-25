"""Passwords: which account goes where, other managers' files, and what a
made-up Brave profile holds. The keyring is a file of the test's own."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())
os.environ["SECRET_BACKEND"] = "file"
os.environ["SECRET_FILE_TEST_PATH"] = os.path.join(tempfile.mkdtemp(), "test.keyring")
os.environ["SECRET_FILE_TEST_PASSWORD"] = "test"

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # noqa: E402
from gi.repository import GLib  # noqa: E402

from seek import importer as I  # noqa: E402
from seek.passwords import Kept, Store, from_csv, matching, place, strong  # noqa: E402


def wait(ask):
    """What ask(then) answers with."""
    got, loop = [], GLib.MainLoop()
    stop = GLib.timeout_add_seconds(10, loop.quit)
    ask(lambda *a: (got.append(a), loop.quit()))
    if not got:
        loop.run()
    GLib.source_remove(stop)
    return got[0] if len(got[0]) > 1 else got[0][0]


class Which(unittest.TestCase):
    ROWS = [Kept("example.com", "a", "https", 1), Kept("mail.example.com", "b", "https", 9),
            Kept("example.com", "c", "http", 5), Kept("example.org", "d", "https", 7)]

    def users(self, *a, **k):
        return [r.user for r in matching(self.ROWS, *a, **k)]

    def test_own_host_first_then_the_site(self):
        self.assertEqual(self.users("example.com", "https"), ["c", "a", "b"])
        self.assertEqual(self.users("mail.example.com", "https", wide=False), ["b"])
        self.assertEqual(self.users("notexample.com", "https"), [])

    def test_https_ones_never_to_http(self):
        self.assertEqual(self.users("example.com", "http"), ["c"])

    def test_sites_sharing_a_suffix_are_apart(self):
        rows = [Kept("one.github.io", "a", "https", 1), Kept("one.co.uk", "b", "https", 1)]
        self.assertEqual(matching(rows, "two.github.io", "https") + matching(rows, "two.co.uk", "https"), [])

    def test_place(self):
        self.assertEqual(place("https://www.Example.com/login"), ("example.com", "https"))
        for url in ("android://x@com.app/", "file:///a", "seek://settings", "", None, "http://[bad"):
            self.assertIsNone(place(url))


class Files(unittest.TestCase):
    def test_csv(self):
        got, skipped = from_csv('\ufeffname,URL,Username,Password\r\nA,https://a.com/login,me," p,\"\"1\n2 "\r\n'
                                "B,android://x/,me,x\r\nC,https://c.com/,me,\r\n")
        self.assertEqual((got, skipped), ([("a.com", "me", "https", ' p,"1\n2 ', None)], 2))
        self.assertIsNone(from_csv("one,two\n1,2\n"))
        self.assertIsNone(from_csv(""))


class Keyring(unittest.TestCase):
    def setUp(self):
        self.s = Store()
        for r in wait(self.s.list):
            wait(lambda then, r=r: self.s.forget(r, then))

    def names(self):
        return sorted((r.host, r.user, r.scheme) for r in wait(self.s.list))

    def test_there_and_back(self):
        self.assertTrue(wait(lambda then: self.s.save("a.com", "me", "http", " é\u0301 ", then)))
        kept = wait(self.s.list)[0]
        self.assertEqual(wait(lambda then: self.s.secret(kept, then)), " é\u0301 ")
        wait(lambda then: self.s.save("a.com", "me", "https", "new", then))
        self.assertEqual(self.names(), [("a.com", "me", "https")])
        self.assertNotIn("new", repr(self.s.rows))

    def test_another_profile_sees_nothing(self):
        wait(lambda then: self.s.save("a.com", "me", "https", "x", then))
        other = Store()
        other.tag = "seek"
        self.assertEqual(wait(other.list), [])

    def test_twice_brings_nothing_twice(self):
        items = [("a.com", "me", "http", "old", 5), ("a.com", "me", "https", "x", 5), ("b.com", "", "https", "y", None)]
        self.assertEqual(wait(lambda then: self.s.save_many(items, then)), (2, 0, 0, 0))
        self.assertEqual(wait(lambda then: self.s.save_many(items, then)), (0, 0, 2, 0))
        self.assertEqual(self.names(), [("a.com", "me", "https"), ("b.com", "", "https")])
        # Older than what is here: not taken. A file says no date: taken.
        self.assertEqual(wait(lambda then: self.s.save_many([("a.com", "me", "https", "older", 5)], then)), (0, 0, 1, 0))
        self.assertEqual(wait(lambda then: self.s.save_many([("a.com", "me", "https", "z", None)], then)), (0, 1, 0, 0))


def wrapped(text, version=b"v10", passphrase=b"peanuts", before=b""):
    plain = before + text.encode()
    pad = 16 - len(plain) % 16
    e = Cipher(algorithms.AES(I._key(passphrase)), modes.CBC(b" " * 16)).encryptor()
    return version + e.update(plain + bytes([pad]) * pad) + e.finalize()


class Brave(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.p = I.Profile("Brave", root, root / "Default", "Default")
        self.p.path.mkdir()

    def write(self, name, rows):
        db = sqlite3.connect(self.p.path / name)
        db.execute("CREATE TABLE logins(origin_url, username_value, password_value, blacklisted_by_user, date_created, "
                   "date_password_modified)")
        db.executemany("INSERT INTO logins VALUES(?,?,?,?,?,?)", rows)
        db.commit()
        db.close()

    def test_read(self):
        real, I._keyring_passphrase = I._keyring_passphrase, lambda browser: "made up" if browser == "Brave" else None
        self.addCleanup(setattr, I, "_keyring_passphrase", real)
        at = int((1000 + I.SINCE_1601) * 1e6)
        self.write("Login Data", [
            ("https://www.a.com/login", "me", wrapped("pass wörd"), 0, at, 0),
            ("https://b.com/", "you", wrapped("x" * 16, b"v11", b"made up", b"\xff" * 32), 0, at, at + 5_000_000),
            ("https://never.com/", "", b"", 1, at, 0),
            ("https://clear.com/", "me", b"in the clear", 0, at, 0),
            ("https://wrong.com/", "me", wrapped("x", b"v11", b"another"), 0, at, 0),
            ("android://x/", "me", wrapped("x"), 0, at, 0)])
        self.write("Login Data For Account", [("http://c.com/", "me", wrapped("c"), 0, at, 0)])
        self.assertEqual(I.count_passwords(self.p), 6)
        got, missed = I.read_passwords(self.p)
        self.assertEqual([g[:4] for g in got], [("a.com", "me", "https", "pass wörd"), ("b.com", "you", "https", "x" * 16),
                                                ("c.com", "me", "http", "c")])
        self.assertEqual([round(g[4]) for g in got], [1000, 1005, 1000])
        self.assertEqual(missed, 3)

    def test_nothing_there(self):
        self.assertEqual((I.count_passwords(self.p), I.read_passwords(self.p)), (0, ([], 0)))


class StrongTests(unittest.TestCase):
    def test_what_sites_ask_for(self):
        some = {strong() for _ in range(300)}
        self.assertEqual(len(some), 300)
        for p in some:
            self.assertRegex(p, r"^[A-Za-z2-9]{6}(-[A-Za-z2-9]{6}){2}$")
            self.assertTrue(any(c.isupper() for c in p) and any(c.islower() for c in p) and any(c.isdigit() for c in p))


if __name__ == "__main__":
    unittest.main()
