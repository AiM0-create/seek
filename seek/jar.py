"""Session cookies, kept from one run to the next.

A sign-in without an expiry lives in memory only, so each restart signed you
out of the sites that keep it that way while their tabs came back. The
session cookies of a profile are kept in a file of its own that only you can
read, and set back before the first page loads. Nothing is kept for a private
window, or while Seek starts without last time's tabs; clearing the site data
clears the file too.

The file is good for two weeks. A cookie is not set back if the jar has one
of that name which would go out with it: that one is newer, and a site shown
an old sign-in beside a new one may end both. WebKitGTK doesn't tell when its
network process ends by itself, so what was in memory then is lost."""

import json
import os
import sqlite3
import time

from gi.repository import GLib

from . import motion, storage

KEEP_S = 14 * 24 * 3600
SAVE_S = 5       # after a change; sites set cookies in bursts
STALE_S = 24 * 3600  # the file is written again this often, changed or not
QUIT_MS = 2000   # the longest quitting waits for the last look
FIELDS = {"name": str, "value": str, "domain": str, "path": str, "secure": bool, "http_only": bool, "same_site": int}


def parse(data, now):
    """The cookies of a stored file: none from one too old, or from the future."""
    if not isinstance(data, dict) or type(data.get("saved")) not in (int, float) or not isinstance(data.get("cookies"), list):
        return []
    if not -60 <= now - data["saved"] <= KEEP_S:
        return []
    return [c for c in data["cookies"]
            if isinstance(c, dict) and all(type(c.get(k)) is t for k, t in FIELDS.items())
            and c["name"] and c["domain"] and c["same_site"] in (0, 1, 2)]


def together(a, b):
    """Whether one page could be sent both, going by (domain, path): wider
    than the rule is, as one too few is only a sign-in to do again."""
    ha, hb = (x[0].lower().removeprefix(".") for x in (a, b))
    pa, pb = (x[1].rstrip("/") + "/" for x in (a, b))
    return ((ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha))
            and (pa.startswith(pb) or pb.startswith(pa)))


def missing(back, there):
    """Those of `back` that the jar has nothing like. `there`: (name, domain, path)."""
    names = {}
    for name, *where in there:
        names.setdefault(name, []).append(where)
    return [c for c in back if not any(together((c["domain"], c["path"]), w) for w in names.get(c["name"], ()))]


def lasting(path, now):
    """(name, domain, path) of the cookies with an expiry, from WebKit's own
    file, before it is opened there. None if it can't be read."""
    if not path.exists():
        return []
    try:
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.2)
        try:
            return db.execute("SELECT name, host, path FROM moz_cookies WHERE expiry > ?", (int(now),)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return None


class Jar:
    def __init__(self, settings, folder):
        self.settings = settings
        self.file = folder / "session-cookies.json"
        self._lasting = folder / "cookies.sqlite"
        self._manager = None
        self._timer = None
        self._kept = None     # what the file holds
        self._saved = 0.0     # and since when
        self._dirty = False
        self._age = 0         # raised by forget(): a look begun before it writes nothing

    # -- bringing back ---------------------------------------------------------

    def before(self):
        """What to set back. To be asked before WebKit opens its own file."""
        if not self.settings["restore_session"]:
            self._remove()
            return []
        now = time.time()
        back = parse(storage.read_json(self.file, None), now)
        there = lasting(self._lasting, now) if back else []
        return [] if there is None else missing(back, there)

    def open(self, manager, back):
        """Fill the jar, and follow it from here on. What is set now is in
        place for a page asked for next: WebKit takes them in turn."""
        self._manager = manager
        if back:
            from gi.repository import Soup
            for c in back:
                cookie = Soup.Cookie.new(c["name"], c["value"], c["domain"], c["path"] or "/", -1)
                cookie.set_secure(c["secure"])
                cookie.set_http_only(c["http_only"])
                cookie.set_same_site_policy(Soup.SameSitePolicy(c["same_site"]))
                manager.add_cookie(cookie, None, None)
        manager.connect("changed", lambda _m: self.changed())
        self.changed()

    # -- keeping ---------------------------------------------------------------

    def changed(self):
        self._dirty = True
        if self._timer is None and self._manager is not None:
            self._timer = GLib.timeout_add_seconds(SAVE_S, self._due)

    def _due(self):
        if motion.busy():
            return True  # in a quiet moment
        self._timer = None
        self.look()
        return False

    def look(self, done=None):
        """Read the jar and write the file if it differs. done() after."""
        self._dirty = False
        age = self._age

        def got(manager, res):
            try:
                cookies = manager.get_all_cookies_finish(res)
            except GLib.Error:
                cookies = None
            if cookies is not None and age == self._age:
                self._keep(cookies)
            if done is not None:
                done()

        self._manager.get_all_cookies(None, got)

    @property
    def dirty(self):
        return self._dirty and self._manager is not None

    def _keep(self, cookies):
        if not self.settings["restore_session"]:
            self._remove()
            return
        kept = sorted(({
            "name": c.get_name(), "value": c.get_value() or "", "domain": c.get_domain() or "", "path": c.get_path() or "/",
            "secure": c.get_secure(), "http_only": c.get_http_only(), "same_site": int(c.get_same_site_policy()),
        } for c in cookies if c.get_expires() is None and c.get_name()), key=lambda c: (c["domain"], c["path"], c["name"]))
        now = time.time()
        if kept == self._kept and now - self._saved < STALE_S:
            return
        if not kept:
            self._remove()
            self._kept, self._saved = kept, now
            return
        try:
            self._write({"saved": int(now), "cookies": kept})
        except OSError as e:
            print(f"seek: session cookies not kept: {e.strerror}")
            self.changed()
            return
        self._kept, self._saved = kept, now

    def _write(self, data):
        """As storage.write_json, but nobody else can read it at any moment."""
        tmp = self.file.with_name(self.file.name + ".tmp")
        tmp.unlink(missing_ok=True)
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self.file)

    def _remove(self):
        self.file.unlink(missing_ok=True)
        self._kept = None

    def forget(self):
        """The site data is being cleared."""
        self._age += 1
        self._remove()


def last_look(jars, done):
    """Before quitting: what changed since the last save. done() once it's
    written, or after QUIT_MS."""
    waiting = [j for j in jars if j.dirty]
    if not waiting:
        done()
        return
    left = [len(waiting)]

    def one():
        left[0] -= 1
        if left[0] == 0:
            GLib.source_remove(timer)
            done()

    def late():
        if left[0] > 0:
            left[0] = -1
            done()
        return False

    timer = GLib.timeout_add(QUIT_MS, late)
    for j in waiting:
        j.look(one)
