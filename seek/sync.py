"""Sync, through a folder that something else already carries between your
computers (Drive, Dropbox, Nextcloud, Syncthing, a stick). No account and no
server of ours. Each computer writes only its own two files in it, encrypted
with a key made from a phrase that never leaves your computers: whoever
carries the folder sees how big the files are and when they change.

syncing.py decides what wins. Files are read and written on a thread, as the
folder may be on a slow network; what they say is applied on the main one."""

import base64
import copy
import hashlib
import json
import os
import re
import secrets
import threading
import time
import traceback
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import storage, syncing  # noqa: E402
from .passwords import PLAIN, libsecret  # noqa: E402
from .timer import Timer  # noqa: E402

FILE = storage.DATA / "sync.json"   # where the folder is, and what goes in it; no secret
BASE = storage.DATA / "sync.base"   # what was last agreed on, encrypted as the folder's files are
FOLDER = "Seek Sync"
KEY_FILE = "key.json"
MAGIC = b"SEEKSYNC1\n"
PAD = 64 * 1024      # sizes are rounded up to this
MOST = 64 << 20
NAME = re.compile(r"([0-9a-f]{16})(\.history)?\.seek")
SOON_MS = 5000       # after a change here
CAME_MS = 2000       # after one in the folder
LOOK_S = 60          # for folders that tell of no changes
HISTORY_S = 10 * 60  # history is a big file, and changes with every page
SHARED = ("search_engine", "theme", "darken_pages", "darken_sites", "smooth_scrolling", "sidebar_side", "address_bar",
          "bookmarks_bar", "group_links",
          "peek", "status_line", "https_first", "block_ads", "block_third_party_cookies", "little_window",
          "fill_passwords", "save_passwords", "suggest_passwords", "passwords_never")


class Trouble(Exception):
    """Something to say in the page, in its own words."""


# -- the phrase and the files --------------------------------------------------------

def new_phrase():
    """24 letters and digits, 120 bits: nobody guesses it, however long they
    have the files. That is why Seek makes it and doesn't ask for one."""
    return "-".join("".join(secrets.choice(PLAIN) for _ in range(6)) for _ in range(4))


def plain(phrase):
    return "".join(c for c in phrase.lower() if c in PLAIN)


def derive(phrase, salt):
    return hashlib.scrypt(plain(phrase).encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 << 20, dklen=32)


def seal(key, value, name, pad=PAD):
    """`value` as a file's bytes; `name` is tied in, so one file can't pass for another."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    data = len(data).to_bytes(8, "big") + data
    data += bytes(-len(data) % pad)
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC + name.encode())


def unseal(key, data, name):
    """The value, or None: another key's, another file's, changed on the way."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    at = len(MAGIC) + 12
    if not data.startswith(MAGIC) or len(data) < at + 16:
        return None
    try:
        data = AESGCM(key).decrypt(data[len(MAGIC):at], data[at:], MAGIC + name.encode())
        return json.loads(data[8:8 + int.from_bytes(data[:8], "big")])
    except (InvalidTag, ValueError):
        return None


def read(path):
    """A file's bytes; None if it isn't there, or isn't an ordinary file."""
    try:
        with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            return f.read(MOST) if os.fstat(f.fileno()).st_size <= MOST else None
    except OSError:
        return None


def write(path, data):
    tmp = path.with_name(f".{path.name}.tmp")
    with open(tmp, "wb", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def key_file(folder):
    """(salt, check) of a folder that syncs already, or None."""
    data = read(folder / KEY_FILE)
    if data is None:
        return None
    try:
        found = json.loads(data)
        salt, check = base64.b64decode(found["salt"], validate=True), base64.b64decode(found["check"], validate=True)
    except (ValueError, KeyError, TypeError):
        raise Trouble("The folder's key file is damaged") from None
    if found.get("format") != 1 or len(salt) != 16:
        raise Trouble("This folder was made by a newer Seek. Update this one first")
    return salt, check


def set_up(parent, phrase=None):
    """Start in a folder, or with a phrase join what is there. -> (folder, phrase, key)."""
    folder = Path(parent)
    if folder.name != FOLDER:
        folder = folder / FOLDER
    if phrase is None:
        folder.mkdir(mode=0o700, exist_ok=True)
        phrase, salt = new_phrase(), os.urandom(16)
        key = derive(phrase, salt)
        made = {"format": 1, "salt": base64.b64encode(salt).decode(),
                "check": base64.b64encode(seal(key, "seek", KEY_FILE, 64)).decode()}
        with open(folder / KEY_FILE, "x", encoding="utf-8") as f:  # never over another computer's
            json.dump(made, f)
        return folder, phrase, key
    found = key_file(folder)
    if found is None:
        raise Trouble("Nothing syncs in this folder yet")
    key = derive(phrase, found[0])
    if unseal(key, found[1], KEY_FILE) != "seek":
        raise Trouble("That isn't this folder's phrase")
    return folder, "-".join(re.findall(".{1,6}", plain(phrase))), key


def signature(folder):
    """What changes when any file in the folder does."""
    out = []
    try:
        for e in os.scandir(folder):
            if NAME.fullmatch(e.name):
                s = e.stat(follow_symlinks=False)
                out.append((e.name, s.st_mtime_ns, s.st_size))
    except OSError:
        return None
    return sorted(out)


def exchange(folder, key, me, here, state, now, history_due):
    """One pass over the folder: read the others' files, agree, write ours.
    `here`: {"name", "tree", "current", "history" or None}. -> the new state."""
    found = key_file(folder)
    if found is None:
        raise Trouble("The folder isn't there" if not folder.is_dir() else "The folder is empty: is it still being copied?")
    if unseal(key, found[1], KEY_FILE) != "seek":
        raise Trouble("Sync was started again in this folder. Stop it here, then join with the new phrase")
    theirs, histories, computers, unread = [], [], [], 0
    for name in sorted(os.listdir(folder)):
        match = NAME.fullmatch(name)
        if not match or match[1] == me:
            continue
        data = read(folder / name)
        value = unseal(key, data, name) if data else None
        if not isinstance(value, dict) or value.get("format") != 1:
            unread += 1
        elif match[2]:
            histories.append(value.get("history"))
        else:
            theirs.append(syncing.valid(value.get("items")))
            computers.append((str(value.get("name") or "A computer")[:60], value.get("written")))
    tree, current = here["tree"], dict(here["current"])
    base, joined = state.get("items", {}), state.get("joined", [])
    if "bookmarks" not in joined and theirs:
        syncing.adopt(tree, syncing.grown(syncing.live(syncing.merge(*theirs), "bookmarks")))
    current["bookmarks"] = syncing.flat(tree)
    items = syncing.agree(current, base, joined, theirs, me, now)
    ours = f"{me}.seek"
    data = read(folder / ours)
    old = unseal(key, data, ours) if data else None
    if not isinstance(old, dict) or old.get("items") != items or old.get("name") != here["name"]:
        write(folder / ours, seal(key, {"format": 1, "name": here["name"], "written": now, "items": items}, ours))
    history, drop, wrote = None, [], state.get("history_written", 0)
    mine = folder / f"{me}.history.seek"
    if here["history"] is not None:
        visits = here["history"]
        known = state.get("history", {})
        history = syncing.visits([{"visits": visits, **known}, *histories])
        drop = syncing.dropped(visits, history)
        history["gone"] = {u: t for u, t in history["gone"].items() if t >= now - syncing.FORGET_S}
        kept = {"gone": history["gone"], "cleared": history["cleared"]}
        if history_due or kept != known or now - wrote >= HISTORY_S or not mine.exists():
            data = read(mine)
            old = unseal(key, data, mine.name) if data else None
            if not isinstance(old, dict) or old.get("history") != history:
                write(mine, seal(key, {"format": 1, "history": history}, mine.name))
            wrote = now
    elif mine.exists():
        mine.unlink()
    return {"items": items, "joined": list(current), "history_written": wrote, "computers": computers, "unread": unread,
            "history": {k: history[k] for k in ("gone", "cleared")} if history else {},
            "visits": history["visits"] if history else {}, "drop": drop}


# -- the phrase in the keyring ----------------------------------------------------------

def _schema():
    S = libsecret()
    return S.Schema.new("io.github.seek.Sync", S.SchemaFlags.NONE, {"app": S.SchemaAttributeType.STRING})


def keep_phrase(tag, phrase, then):
    S = libsecret()

    def done(_s, res):
        try:
            then(S.password_store_finish(res))
        except GLib.Error:
            then(False)

    S.password_store(_schema(), {"app": tag}, S.COLLECTION_DEFAULT, "Seek: the sync phrase", phrase, None, done)


def kept_phrase(tag, then):
    """then(the phrase), or then(None): it is looked for every minute while it
    isn't given, so a locked keyring is never made to ask."""
    S = libsecret()

    def done(_s, res):
        try:
            then(S.password_lookup_finish(res))
        except GLib.Error:
            then(None)

    def found(_s, res):
        try:
            items = S.password_search_finish(res)
        except GLib.Error:
            items = []
        if not items or any(isinstance(i, S.Item) and i.get_locked() for i in items):
            then(None)
        else:
            S.password_lookup(_schema(), {"app": tag}, None, done)

    S.password_search(_schema(), {"app": tag}, S.SearchFlags.NONE, None, found)


def forget_phrase(tag):
    S = libsecret()

    def done(_s, res):
        try:
            S.password_clear_finish(res)
        except GLib.Error:
            pass

    S.password_clear(_schema(), {"app": tag}, None, done)


# -- in the browser ------------------------------------------------------------------------

class Sync:
    def __init__(self, app):
        self.app = app
        stored = storage.read_json(FILE, {})
        self.place = stored if isinstance(stored, dict) and isinstance(stored.get("folder"), str) \
            and re.fullmatch("[0-9a-f]{16}", str(stored.get("device"))) else None
        self.key = None
        self.phrase = None
        self.state = {}
        self.status = ""
        self.last = None      # when a pass last went well
        self.watchers = []
        self.busy = False     # a pass is on its way
        self._again = False   # something changed since it began
        self._applying = False  # what changes now came from the folder
        self._locked = False    # the keyring, as it was last read
        self._seen = None
        self._forgot = []     # history deleted here, not written down yet
        self._timer = Timer()
        self._monitor = None
        self._look = 0
        self._hooked = False

    @property
    def on(self):
        return self.place is not None

    @property
    def possible(self):
        """Why it can't be used here, or None."""
        if libsecret() is None:
            return "Sync needs the desktop's keyring: sudo apt install gir1.2-secret-1"
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        except ImportError:
            return "Sync needs one more package: sudo apt install python3-cryptography"
        return None

    def includes(self, what):
        return bool(self.place and self.place.get(what))

    def include(self, what, on):
        self.place[what] = on
        storage.write_json(FILE, self.place)
        self.soon(0)

    def _say(self, status):
        self.status = status
        for fn in list(self.watchers):
            fn()

    # -- on and off ------------------------------------------------------------------

    def _thread(self, work, then):
        """then(what work() gives, or the Trouble it met), on the main thread."""
        def run():
            try:
                out = work()
            except Trouble as e:
                out = e
            except FileExistsError:
                out = Trouble("Another computer has just started here. Try again to join it")
            except OSError as e:
                out = Trouble(f"The folder can't be used: {e.strerror}")
            except Exception as e:  # noqa: BLE001  -- or it would be waited for, for ever
                traceback.print_exc()
                out = Trouble(f"Sync failed ({type(e).__name__}). It tries again when something changes")
            GLib.idle_add(lambda: (then(out), False)[1])

        threading.Thread(target=run, name="seek-sync", daemon=True).start()

    def begin(self, parent, phrase, then):
        """Start in the folder, or join with its phrase. then(None or a Trouble)."""
        def ready(out):
            if isinstance(out, Trouble):
                then(out)
                return
            folder, words, key = out

            def stored(ok):
                if not ok:
                    if phrase is None:
                        (folder / KEY_FILE).unlink(missing_ok=True)  # nobody has its phrase
                    then(Trouble("The keyring refused the phrase"))
                    return
                BASE.unlink(missing_ok=True)
                self.place = {"folder": str(folder), "device": secrets.token_hex(8), "history": True, "passwords": False}
                storage.write_json(FILE, self.place)
                self.key, self.phrase, self.state = key, words, {}
                self._start()
                then(None)

            keep_phrase(self.app.passwords.store.tag, words, stored)

        self._thread(lambda: set_up(parent, phrase), ready)

    def wake(self):
        """Seek has started: go on from last time."""
        if not self.on or self.possible:
            return
        self._hook()

        def got(phrase):
            if not self.on or self.key is not None:
                return
            if not phrase:
                self._say("The keyring is locked, or no longer has the phrase")
                return
            self.phrase = phrase

            def open_():
                found = key_file(Path(self.place["folder"]))
                if found is None:
                    raise Trouble("The folder isn't there")
                key = derive(phrase, found[0])
                data = read(BASE)
                return key, (unseal(key, data, BASE.name) if data else None) or {}

            def ready(out):
                if not self.on or self.key is not None:
                    return
                if isinstance(out, Trouble):
                    self._say(str(out))
                    return
                self.key, self.state = out
                self._start()

            self._thread(open_, ready)

        kept_phrase(self.app.passwords.store.tag, got)

    def _hook(self):
        if self._hooked:
            return
        self._hooked = True
        app = self.app
        app.bookmarks.watchers.append(self._changed)
        app.passwords.store.watchers.append(self._changed)
        app.settings.watchers.append(lambda key: key in SHARED and self._changed())
        app.history.on_forget = self._forget
        self._look = GLib.timeout_add_seconds(LOOK_S, self._every)

    def _start(self):
        self._hook()
        try:
            self._monitor = Gio.File.new_for_path(self.place["folder"]).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self._monitor.connect("changed", lambda *_: self.soon(CAME_MS))
        except GLib.Error:
            self._monitor = None  # it is looked at every minute anyway
        self.soon(0)

    def stop(self):
        """Out of the folder. What is on this computer stays, and so does what the others have."""
        if not self.on:
            return
        folder, me = Path(self.place["folder"]), self.place["device"]
        self.place = self.key = self.phrase = None
        self.state, self._forgot, self._seen = {}, [], None
        self._timer.stop()
        if self._monitor is not None:
            self._monitor.cancel()
            self._monitor = None
        FILE.unlink(missing_ok=True)
        BASE.unlink(missing_ok=True)
        forget_phrase(self.app.passwords.store.tag)

        def leave():
            for name in (f"{me}.seek", f"{me}.history.seek"):
                (folder / name).unlink(missing_ok=True)

        self._thread(leave, lambda _out: self._say(""))

    # -- when --------------------------------------------------------------------------

    def _changed(self):
        if self.on and not self._applying:
            self.soon(SOON_MS)

    def _forget(self, urls, since):
        if self.includes("history"):
            now = time.time()
            self._forgot.append(({u: now for u in urls}, []) if urls is not None else ({}, [[since, now]]))
            self.soon(0)

    def _every(self):
        if not self.on:
            return True
        if self.key is None:
            self.wake()  # the keyring was locked, or the folder away
        elif not self.busy:
            folder = Path(self.place["folder"])
            due = time.time() - self.state.get("history_written", 0) >= HISTORY_S and self.includes("history")
            self._thread(lambda: signature(folder), lambda now: (due or now != self._seen) and self.soon(0))
        return True

    def soon(self, wait):
        if self.busy:
            self._again = True
        elif self.on and self.key is not None:
            self._timer.start(max(1, wait), self.go)

    # -- a pass ---------------------------------------------------------------------------

    def go(self):
        if self.busy or not self.on or self.key is None:
            return
        self.busy, self._again = True, False
        if self.includes("passwords"):
            self._read_passwords(self._go)
        else:
            self._go(None)

    def _settings(self):
        return {f"set:{k}": copy.deepcopy(self.app.settings[k]) for k in SHARED}

    def _go(self, passwords):
        place, key = self.place, self.key
        if place is None or key is None:
            self.busy = False
            return
        app, state, now = self.app, self.state, time.time()
        tree = copy.deepcopy(app.bookmarks.tree)
        was = syncing.flat(tree)
        current = {"settings": self._settings()}
        if passwords is not None:
            current["passwords"] = passwords
        forgot, self._forgot = self._forgot, []
        if forgot:
            known = state.get("history", {})
            state = {**state, "history": {
                "gone": {**known.get("gone", {}), **{u: t for gone, _c in forgot for u, t in gone.items()}},
                "cleared": known.get("cleared", []) + [c for _g, cleared in forgot for c in cleared]}}
            self.state = state
        folder, history = Path(place["folder"]), app.history if place.get("history") else None

        def work():
            here = {"name": GLib.get_host_name(), "tree": tree, "current": current,
                    "history": history.table() if history else None}
            out = exchange(folder, key, place["device"], here, state, now, bool(forgot))
            return out, here["history"], signature(folder)

        def done(out):
            self.busy = False
            if self.place is not place:
                return  # stopped meanwhile
            if isinstance(out, Trouble):
                self._say(str(out))
                return
            new, visits, seen = out
            if syncing.flat(app.bookmarks.tree) != was or self._settings() != current["settings"]:
                self.soon(0)  # changed under its hands: over again, with that
                return
            self._seen = seen
            self._apply(new, current, visits)

        self._thread(work, done)

    def _read_passwords(self, then):
        """then({key: [scheme, password]}); then(None) before the first time,
        if the keyring is locked. Only what changed is read from it."""
        base = syncing.live(self.state.get("items", {}), "passwords")
        joined, seen = "passwords" in self.state.get("joined", []), self.state.get("read", {})
        store = self.app.passwords.store
        out, read_ = {}, {}

        def listed(rows):
            self._locked = store.locked
            if store.locked:
                then(base if joined else None)
                return
            left = list(rows)

            def step():
                while left:
                    r = left.pop()
                    key = "pw:" + json.dumps([r.host, r.user])
                    if key in base and seen.get(key) == r.when and base[key][0] == r.scheme:
                        out[key], read_[key] = base[key], r.when
                        continue

                    def got(password, r=r, key=key):
                        if password is not None:
                            out[key], read_[key] = [r.scheme, password], r.when
                        elif key in base:
                            out[key] = base[key]  # not given: that isn't deleted
                        GLib.idle_add(lambda: (step(), False)[1])

                    store.secret(r, got)
                    return
                self.state["read"] = read_
                then(out)

            step()

        store.list(listed)

    def _apply(self, new, before, visits):
        """What the others changed, here."""
        app, items = self.app, new["items"]
        self._applying = True
        try:
            tree = syncing.grown(syncing.live(items, "bookmarks"))
            if tree != app.bookmarks.tree:
                app.bookmarks.tree = tree
                app.bookmarks.changed()
            for key, value in syncing.live(items, "settings").items():
                name = key[4:]
                if name in SHARED and value != app.settings[name] and fits(name, value):
                    app.settings[name] = value
                    app.setting_came(name)
            if visits is not None:
                if new["drop"]:
                    app.history.delete(new["drop"], here=False)
                rows = [(u, *v) for u, v in new["visits"].items() if u not in visits or v[2] > visits[u][2]]
                if rows:
                    app.history.merge(rows)
        finally:
            self._applying = False
        new["read"] = self.state.get("read", {})
        if "passwords" not in before:
            self._agreed(new)
        elif not self._locked:
            self._apply_passwords(new, before["passwords"])
        else:
            # Not kept here yet, so not agreed on: missing here, they would be taken for deleted.
            new["items"] = {**{k: i for k, i in items.items() if not k.startswith("pw:")},
                            **{k: i for k, i in self.state.get("items", {}).items() if k.startswith("pw:")}}
            self._agreed(new)

    def _apply_passwords(self, new, before):
        store, items = self.app.passwords.store, new["items"]
        after = syncing.live(items, "passwords")
        left = [(k, v) for k, v in after.items() if before.get(k) != v] + [(k, None) for k in before if k not in after]
        rows = {"pw:" + json.dumps([r.host, r.user]): r for r in store.rows or ()}
        self.busy = True

        def step():
            if not left:
                self.busy = False
                if self.on:
                    self._agreed(new)
                return
            key, value = left.pop()
            if value is None:
                row = rows.get(key)
                if row is None:
                    step()
                else:
                    store.forget(row, lambda _ok: step())
                return
            try:
                host, user = json.loads(key[3:])
                scheme, password = value
                fine = all(isinstance(x, str) for x in (host, user, password)) and host and scheme in ("http", "https")
            except (ValueError, TypeError):
                fine = False
            if not fine:
                items.pop(key)
                step()
                return

            def saved(ok):
                if not ok:
                    items.pop(key)  # as if never seen: missing here, it would be taken for deleted
                step()

            store.save(host, user, scheme, password, saved, tell=False)

        step()

    def _agreed(self, new):
        self.state = {k: v for k, v in new.items() if k not in ("visits", "drop")}
        try:
            write(BASE, seal(self.key, self.state, BASE.name))
        except OSError:
            pass  # the one before still does: what came since is only agreed on again
        self.last = time.time()
        self._say("")
        if self._again or self._forgot:
            self.soon(SOON_MS)


def fits(name, value):
    """Whether a setting from elsewhere is one this Seek can take."""
    default = storage.DEFAULT_SETTINGS[name]
    if type(value) is not type(default):
        return False
    if name == "search_engine":
        return value in storage.SEARCH_ENGINES or value.startswith("https://") and "{}" in value
    if name == "theme":
        return value in ("system", "light", "dark")
    if name == "sidebar_side":
        return value in ("left", "right", "top", "bottom")
    if name == "passwords_never":
        return all(isinstance(h, str) for h in value)
    if name == "darken_sites":
        return all(isinstance(h, str) and isinstance(on, bool) for h, on in value.items())
    return True
