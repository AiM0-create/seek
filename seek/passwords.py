"""Passwords: kept in the desktop's keyring (libsecret), offered under a
sign-in's boxes, and saved when a sign-in took (forms.js, from Search).

A list never reads a password: one is read when it is picked, shown or copied,
and let go. Nothing is filled until you pick it. A password kept from an https
page is never offered to a plain http one, which anyone on the way could have
written."""

import csv
import hashlib
import io
import json
import os
import secrets
import time
from collections import namedtuple
from pathlib import Path
from urllib.parse import urlsplit

from gi.repository import GLib

from .web import WORLD, base_domain, host_of

SENT_S = 45      # a sign-in still counts as just sent
NAMED_S = 300    # a name given on the step before the password's
SETTLE_MS = 1500  # a page that hid its form may put it back: the server said no
FILE_MOST = 16 << 20
PLAIN = "abcdefghijkmnpqrstuvwxyz23456789"  # no l, o, 0 or 1

Kept = namedtuple("Kept", "host user scheme when")
_secret = None


class Made:
    """A password Seek made for the page in a tab, and who it was kept for."""

    def __init__(self, host, scheme, password):
        self.host, self.scheme, self.password = host, scheme, password
        self.user = None
        self.kept = set()  # the names it was saved under by itself


def libsecret():
    """The Secret module, loaded the first time it's needed, or None."""
    global _secret
    if _secret is None:
        try:
            import gi
            gi.require_version("Secret", "1")
            from gi.repository import Secret
            _secret = Secret
        except (ImportError, ValueError):
            _secret = False
    return _secret or None


def place(url):
    """(host, scheme) a password for `url` is kept under, or None: websites only."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    host = host_of(url.strip()) if parts.scheme.lower() in ("http", "https") else ""
    return (host.lower(), parts.scheme.lower()) if host else None


def strong():
    """A new password: 18 letters and digits in threes of six, about 85 bits,
    with none that look alike and one of each kind sites ask for."""
    while True:
        text = "".join(secrets.choice(PLAIN) for _ in range(18))
        letters = [i for i, c in enumerate(text) if c.isalpha()]
        if any(c.isdigit() for c in text) and len(letters) > 1:
            at = secrets.choice(letters)
            text = text[:at] + text[at].upper() + text[at + 1:]
            return "-".join(text[i:i + 6] for i in range(0, 18, 6))


def matching(rows, host, scheme, wide=True):
    """The accounts for a page: its own host's, then the same site's others,
    each the latest first. `wide` False: its own host's only."""
    fit = [r for r in rows if scheme == "https" or r.scheme == "http"]
    own = [r for r in fit if r.host == host]
    site = base_domain(host)
    others = [r for r in fit if wide and r.host != host and base_domain(r.host) == site]
    return sorted(own, key=lambda r: -r.when) + sorted(others, key=lambda r: -r.when)


def from_csv(text):
    """[(host, user, scheme, password, None)] of another manager's export, and
    how many lines were left out; None if it isn't one."""
    rows = [r for r in csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline="")) if any(r)]
    if not rows:
        return None
    head = [h.strip().lower() for h in rows[0]]

    def column(*names):
        return next((i for i, h in enumerate(head) if h in names), None)

    at = (column("url", "login_uri", "website", "site"), column("username", "login_username", "user", "email"),
          column("password", "login_password"))
    if None in at:
        return None
    out, skipped = [], 0
    for row in rows[1:]:
        where = place(row[at[0]]) if len(row) > max(at) else None
        if where and row[at[2]]:
            out.append((where[0], row[at[1]].strip(), where[1], row[at[2]], None))
        else:
            skipped += 1
    return out, skipped


def _finish(S, res):
    try:
        return S.password_clear_finish(res)
    except GLib.Error:
        return False


class Store:
    """What the keyring holds for Seek. Every call answers later, through a
    function: the keyring may have to ask for its password first."""

    def __init__(self):
        self.rows = None  # [Kept], once listed
        self.locked = False
        self.watchers = []
        # Another profile (SEEK_PROFILE) has passwords of its own.
        profile = os.environ.get("SEEK_PROFILE")
        self.tag = "seek" + (f":{hashlib.sha256(profile.encode()).hexdigest()[:12]}" if profile else "")
        self._schema = None

    @property
    def available(self):
        return libsecret() is not None

    @property
    def schema(self):
        if self._schema is None:
            S = libsecret()
            text = S.SchemaAttributeType.STRING
            self._schema = S.Schema.new("io.github.seek.Password", S.SchemaFlags.NONE,
                                        {"app": text, "host": text, "user": text, "scheme": text})
        return self._schema

    def _attributes(self, host, user, scheme):
        return {"app": self.tag, "host": host, "user": user, "scheme": scheme}

    def list(self, then, unlock=False):
        """then(rows): every account, without its password."""
        S = libsecret()
        if S is None:
            then([])
            return

        def got(_source, res):
            try:
                items = S.password_search_finish(res)
            except GLib.Error:
                items = []
            rows, self.locked = [], False
            for i in items or ():
                if isinstance(i, S.Item) and i.get_locked():
                    self.locked = True
                    continue
                a = i.get_attributes()
                if a.get("host"):
                    rows.append(Kept(a["host"], a.get("user", ""), a.get("scheme", "https"), i.get_modified()))
            self.rows = rows
            then(rows)

        flags = S.SearchFlags.ALL | (S.SearchFlags.UNLOCK if unlock else S.SearchFlags.NONE)
        S.password_search(self.schema, {"app": self.tag}, flags, None, got)

    def known(self, then):
        """then(rows), from memory when they were listed before."""
        if self.rows is not None and not self.locked:
            then(self.rows)
        else:
            self.list(then)

    def secret(self, kept, then):
        """then(password), or then(None)."""
        S = libsecret()

        def got(_source, res):
            try:
                password = S.password_lookup_finish(res)
            except GLib.Error:
                password = None
            then(password)

        S.password_lookup(self.schema, self._attributes(kept.host, kept.user, kept.scheme), None, got)

    def save(self, host, user, scheme, password, then=None, tell=True):
        """Keep it, exactly as typed. The same account is written over."""
        S = libsecret()

        def done(_source, res):
            try:
                ok = S.password_store_finish(res)
            except GLib.Error:
                ok = False
            if ok:
                # One entry an account: kept from http before and https now, or the other way round.
                other = "http" if scheme == "https" else "https"
                S.password_clear(self.schema, self._attributes(host, user, other), None, lambda _s, r: _finish(S, r))
            if ok and self.rows is not None:
                self.rows = [r for r in self.rows if (r.host, r.user) != (host, user)]
                self.rows.append(Kept(host, user, scheme, int(time.time())))
            if ok and tell:
                self._tell()
            if then:
                then(ok)

        label = f"Seek: {user} on {host}" if user else f"Seek: {host}"
        S.password_store(self.schema, self._attributes(host, user, scheme), S.COLLECTION_DEFAULT, label, password, None, done)

    def forget(self, kept, then=None):
        S = libsecret()

        def done(_source, res):
            ok = _finish(S, res)
            if ok and self.rows is not None:
                self.rows = [r for r in self.rows if r[:3] != kept[:3]]
            self._tell()
            if then:
                then(ok)

        S.password_clear(self.schema, self._attributes(kept.host, kept.user, kept.scheme), None, done)

    def save_many(self, items, then):
        """Bring in [(host, user, scheme, password, when changed or None)], then
        then(new, updated, already here, refused). One changed here since is kept."""
        count = {"new": 0, "updated": 0, "had": 0, "refused": 0}
        # The same account over http and https is one, the https one's.
        left = list({(i[0], i[1]): i for i in sorted(items, key=lambda i: i[2])}.values())

        def step():
            if not left:
                self._tell()
                then(*count.values())
                return
            host, user, scheme, password, when = left.pop(0)
            old = next((r for r in self.rows or () if (r.host, r.user) == (host, user)), None)
            if old and old.scheme == "https":
                scheme = "https"  # never offered to http because of an old entry elsewhere

            def saved(ok):
                count["refused" if not ok else "updated" if old else "new"] += 1
                step()

            def compare(mine):
                if mine == password or mine is not None and when is not None and when <= old.when:
                    count["had"] += 1
                    step()
                else:
                    self.save(host, user, scheme, password, saved, tell=False)

            if old:
                self.secret(old, compare)
            else:
                self.save(host, user, scheme, password, saved, tell=False)

        self.list(lambda _rows: step(), unlock=True)

    def _tell(self):
        for fn in list(self.watchers):
            fn()


class Passwords:
    """Between the pages, the store and the window."""

    def __init__(self, app):
        self.app = app
        self.store = Store()
        self._script = None

    @property
    def active(self):
        s = self.app.settings
        return (s["fill_passwords"] or s["save_passwords"]) and self.store.available

    # -- pages ---------------------------------------------------------------------

    def page_came(self, tab):
        """A new page is in the tab: the form script goes in."""
        tab.window.signin.close(tab)
        tab.moved_on = True
        if tab.made is not None:  # gone with no form seen going out
            made, tab.made = tab.made, None
            if made.user is None:
                tab.window.signin.offer(made.host, "", made.scheme, made.password, False)
        # The page that is there, not the address being gone to.
        tab.signin_url = tab.view.get_uri() if tab.view is not None else None
        if not place(tab.signin_url) or not self.active:
            return
        if self._script is None:
            self._script = Path(__file__).with_name("forms.js").read_text(encoding="utf-8")
        # The token says which tab speaks: a page's process knows its own only.
        if tab.token is None:
            tab.token = secrets.token_hex(16)
        tab.run(f"window.__seekToken = {json.dumps(tab.token)};\n(() => {{ const go = () => {{ {self._script} }};"
                "if (document.documentElement) return go();"
                "new MutationObserver((_, o) => { if (document.documentElement) { o.disconnect(); go(); } })"
                ".observe(document, { childList: true }); })()")

    def heard(self, msg):
        token = msg.get("token")
        tab = next((t for t in self.app.every_tab() if token and t.token == token), None)
        where = tab and place(tab.signin_url)
        if not where:
            return
        kind = msg.get("kind")
        user = msg.get("user") if isinstance(msg.get("user"), str) else ""
        if kind == "focus":
            self._caret(tab, where, msg)
        elif kind == "name" and 0 < len(user) <= 256:
            tab.named = (base_domain(where[0]), user, time.monotonic())
        elif kind == "submit" and isinstance(msg.get("password"), str) and msg["password"]:
            if not user and tab.named and tab.named[0] == base_domain(where[0]) and time.monotonic() - tab.named[2] < NAMED_S:
                user = tab.named[1]
            tab.sent = (*where, user, msg["password"], time.monotonic())
            tab.moved_on = False
            if tab.made is not None:
                if msg["password"] == tab.made.password:
                    self._keep_made(tab, tab.made, user)
                else:
                    tab.made = None  # written over by hand
        elif kind == "settled" and tab.sent:
            sent = tab.sent
            GLib.timeout_add(SETTLE_MS, lambda: tab.sent is sent and self.settle(tab) and False)

    def form_sent(self, tab):
        """A form is on its way out: what its boxes hold is read while they're there."""
        if tab.token:
            tab.run("window.__seekForms && window.__seekForms.sent()")

    def settle(self, tab):
        """The page after a sign-in is here, or its form has gone. With no
        password box left, the sign-in took, and only then is it worth
        keeping; with one, it was refused."""
        if tab.sent is None:
            return
        if time.monotonic() - tab.sent[4] > SENT_S:
            tab.sent = None
            return

        def asked(still):
            sent = tab.sent
            if sent is None or tab.view is None:
                return
            tab.sent = None
            if still is None or still.to_boolean():
                return
            tab.named = None
            self._took(tab, *sent[:4])

        tab.run("!!(window.__seekForms && window.__seekForms.hasPassword())", asked)

    def _keep_made(self, tab, made, user):
        """A password Seek made is kept as it goes out, before the site has
        answered: nobody else knows it. Where the account has one already,
        that is asked: it is still the right one if the site says no. Any
        button may look like the form's: sent again under another name, it
        is kept under that one instead."""
        if made.user == user:
            return
        before, made.user = made.user, user
        signin = tab.window.signin

        def known(rows):
            old = any((r.host, r.user) == (made.host, user) for r in rows)
            if old or self.store.locked:
                signin.offer(made.host, user, made.scheme, made.password, old)
            else:
                self.store.save(made.host, user, made.scheme, made.password, saved)

        def saved(ok):
            if not ok:
                signin.offer(made.host, user, made.scheme, made.password, False)
                return
            tab.window.toast("Password saved in your keyring")
            row = next((r for r in self.store.rows or () if (r.host, r.user) == (made.host, before)), None)
            if row is not None and before in made.kept:
                self.store.forget(row)
            made.kept.add(user)

        self.store.known(known)

    def _took(self, tab, host, scheme, user, password):
        s = self.app.settings
        if not s["save_passwords"] or tab.profile.private or host in s["passwords_never"]:
            return

        def known(rows):
            old = next((r for r in rows if (r.host, r.user) == (host, user)), None)

            def compare(mine):
                if mine == password:
                    self.store.save(host, user, scheme, password, tell=False)  # the last used comes first
                else:
                    tab.window.signin.offer(host, user, scheme, password, old is not None)

            if old:
                self.store.secret(old, compare)
            else:
                compare(None)

        self.store.known(known)

    def never(self, host):
        s = self.app.settings
        s["passwords_never"] = sorted({*s["passwords_never"], host})

    # -- filling -------------------------------------------------------------------

    def _caret(self, tab, where, msg):
        signin = tab.window.signin
        rect = msg.get("rect")
        if not (isinstance(rect, list) and len(rect) == 4 and all(type(n) in (int, float) for n in rect)):
            signin.close(tab, soon=True)
            return
        s = self.app.settings
        fresh = (msg.get("fresh") is True and s["suggest_passwords"] and s["save_passwords"]
                 and not tab.profile.private and where[0] not in s["passwords_never"])
        fills = s["fill_passwords"] and msg.get("only") is not True
        if not (fresh or fills):
            return
        tab.caret = caret = (rect, msg.get("name") is True)

        def known(rows):
            if tab.caret is not caret or tab.view is None or place(tab.signin_url) != where:
                return
            fit = matching(rows, *where, wide=msg.get("wide") is True) if fills else []
            locked = fills and self.store.locked
            if fit or locked or fresh:
                signin.hang(tab, rect, fit, caret[1], locked, fresh)
            else:
                signin.close(tab)

        self.store.known(known)

    def fill(self, tab, url, kept, name_only):
        """Put an account into the page it was picked for, and no other."""
        def put(password):
            if password is None:
                tab.window.toast("The keyring didn't give it")
            elif tab.view is not None and tab.signin_url == url:
                self._call(tab, "fill(url, user, password)", {"url": url, "user": kept.user, "password": password})
                self.store.save(kept.host, kept.user, kept.scheme, password, tell=False)

        if tab.view is None or tab.signin_url != url:
            return
        if name_only:
            self._call(tab, "name(url, user)", {"url": url, "user": kept.user})
        else:
            self.store.secret(kept, put)

    def suggest(self, tab, url):
        """Put a new strong password into the page's boxes for one."""
        where = place(url)
        if tab.view is None or tab.signin_url != url or not where:
            return
        password = strong()

        def put(worked):
            if worked:
                tab.made = Made(*where, password)

        self._call(tab, "strong(url, password)", {"url": url, "password": password}, put,
                   "This site doesn't take the password Seek made")

    def _call(self, tab, call, values, then=None, refused="The sign-in's boxes aren't there any more"):
        def done(v, res):
            try:
                worked = v.call_async_javascript_function_finish(res).to_boolean()
            except GLib.Error:
                worked = False
            if not worked:
                tab.window.toast(refused)
            if then:
                then(worked)

        # Handed over as arguments, never written into the script.
        args = GLib.Variant("a{sv}", {k: GLib.Variant("s", v) for k, v in values.items()})
        tab.view.call_async_javascript_function(
            f"return !!(window.__seekForms && window.__seekForms.{call});", -1, args, WORLD, None, None, done)
