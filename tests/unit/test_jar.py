"""Session cookies: what is brought back, and what is left alone."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("SEEK_PROFILE", tempfile.mkdtemp())

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from seek import jar  # noqa: E402

NOW = 1_800_000_000


def cookie(name="sid", domain="a.com", path="/", **more):
    return {"name": name, "value": "v", "domain": domain, "path": path, "secure": True, "http_only": True, "same_site": 1, **more}


class Stored(unittest.TestCase):
    def test_two_weeks(self):
        for age, n in ((0, 1), (13 * 86400, 1), (15 * 86400, 0), (-30, 1), (-7200, 0)):
            self.assertEqual(len(jar.parse({"saved": NOW - age, "cookies": [cookie()]}, NOW)), n, age)

    def test_not_trusted(self):
        for bad in (None, [], {}, {"saved": "x", "cookies": []}, {"saved": NOW, "cookies": 3}, {"saved": True, "cookies": [cookie()]}):
            self.assertEqual(jar.parse(bad, NOW), [])
        bad = [3, {}, cookie(name=""), cookie(domain=""), cookie(secure=1), cookie(same_site=7), cookie(value=None)]
        self.assertEqual(jar.parse({"saved": NOW, "cookies": bad}, NOW), [])


class Newer(unittest.TestCase):
    def test_same_name_sent_together(self):
        def left(*there):
            return len(jar.missing([cookie(domain="www.a.com", path="/app")], there))

        self.assertEqual(left(), 1)
        for where in (("www.a.com", "/app"), (".A.com", "/"), ("a.com", "/app/x"), ("x.www.a.com", "/")):
            self.assertEqual(left(("sid", *where)), 0, where)
        for where in (("other", "www.a.com", "/app"), ("sid", "b.a.com", "/"), ("sid", "aa.com", "/"), ("sid", "www.a.com", "/apple")):
            self.assertEqual(left(where), 1, where)

    def test_before(self):
        folder = Path(tempfile.mkdtemp())
        j = jar.Jar({"restore_session": True}, folder)
        self.assertEqual(j.before(), [])
        import time
        j._write({"saved": time.time(), "cookies": [cookie(), cookie("other"), cookie("old")]})
        self.assertEqual(j.file.stat().st_mode & 0o777, 0o600)
        db = sqlite3.connect(folder / "cookies.sqlite")
        db.execute("CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, name TEXT, value TEXT, host TEXT, path TEXT, expiry INTEGER)")
        db.execute("INSERT INTO moz_cookies (name, host, path, expiry) VALUES ('sid', '.a.com', '/', ?), ('old', 'a.com', '/', 5)",
                   (int(time.time()) + 99,))
        db.commit()
        db.close()
        self.assertEqual([c["name"] for c in j.before()], ["other", "old"])
        (folder / "cookies.sqlite").write_text("not a database, and long enough to be looked at")
        self.assertEqual(j.before(), [])  # not known what is newer: none
        j.settings["restore_session"] = False
        self.assertEqual(j.before(), [])
        self.assertFalse(j.file.exists())


if __name__ == "__main__":
    unittest.main()
