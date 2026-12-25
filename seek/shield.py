"""The ad blocker: Brave's filter engine, enforced inside WebKit.

The same filter lists Brave ships with (EasyList, EasyPrivacy, uBlock Origin's
filters and Brave's own) are turned into WebKit content-blocker rules by
`seek-adblock`, a small program built on Brave's adblock-rust. WebKit then
applies those rules in its network stack, before a request is made and before
a stylesheet is applied -- so an ad never downloads and there is nothing for
JavaScript to do while the page runs.

The rules are two WebKit lists: "ads" (requests) and "hides" (elements), each
under WebKit's limit of 150,000. They are separate because an exception in
WebKit undoes everything before it in its list, and one that lets a request
through must not bring back what is hidden (see adblock-compiler).

Some ads no rule can stop: the site's own scripts put them there. For those
the lists name small scripts to run on that site alone ("scriptlets"). Seek has
its own of these (scriptlets.js); seek-adblock writes down which site gets which
in PAGES, and the helper in the page's process (page-helper) runs them before
the page's first script. A site no list names gets nothing.

Compiling them takes WebKit several seconds and hundreds of megabytes, so it is
done in a process of its own (compile.py) and only when a list has changed; at
launch the compiled copy is loaded from disk in a few milliseconds.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import GLib, WebKit  # noqa: E402

from . import memory, motion, storage  # noqa: E402

LISTS = {
    "easylist": "https://easylist.to/easylist/easylist.txt",
    "easyprivacy": "https://easylist.to/easylist/easyprivacy.txt",
    "ublock-filters": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/filters.txt",
    "ublock-privacy": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/privacy.txt",
    "ublock-quick-fixes": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/quick-fixes.txt",
    "ublock-unbreak": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/unbreak.txt",
    "brave-specific": "https://raw.githubusercontent.com/brave/adblock-lists/master/brave-lists/brave-specific.txt",
    "brave-unbreak": "https://raw.githubusercontent.com/brave/adblock-lists/master/brave-unbreak.txt",
    "easylist-cookie": "https://secure.fanboy.co.nz/fanboy-cookiemonster.txt",
    "ublock-cookies": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/annoyances-cookies.txt",
}
GROUPS = ("ads", "hides")  # what seek-adblock writes: rules-<group>.json
OLD_FILTERS = ("seek-shield-cookies",)  # from a Seek that split the lists another way
# Raised when the same lists would give other rules.
FORMAT = 3

ROOT = storage.DATA / "adblock"
LIST_DIR = ROOT / "lists"
STORE_DIR = ROOT / "compiled"
STAMP = ROOT / "updated"
ALLOW_FILE = ROOT / "allowed-sites.json"
PAGES = ROOT / "pages"  # the one folder in here that pages' processes can read
MOST_BYTES = 32 << 20  # in one list; the biggest is about 2 MB
QUIET_POLL_MS = 250  # how often new rules look for a moment between animations


def filter_id(group):
    return f"seek-shield-{group}"


def compiler_path():
    here = Path(__file__).resolve().parent.parent
    for candidate in (
        os.environ.get("SEEK_ADBLOCK"),
        here / "adblock-compiler" / "target" / "release" / "seek-adblock",
        shutil.which("seek-adblock"),
    ):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Seek/0.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        if not r.geturl().startswith("https://"):
            raise OSError("sent on to an address that isn't secure")
        data = r.read(MOST_BYTES + 1)
        if len(data) > MOST_BYTES:
            raise OSError("too big to be a filter list")
        return data


def keep(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def fetch_list(name, url):
    """One list into LIST_DIR, with the files it includes beside it (most of
    uBlock's filters are in those) as NAME--FILE. Offline, or answered with
    something that isn't a list, the copy from last time stays."""
    dest = LIST_DIR / f"{name}.txt"
    try:
        data = download(url)
        if len(data) > 100 and not data.lstrip()[:1] == b"<":
            keep(dest, data)
    except OSError:
        pass
    if not dest.exists():
        return None
    for inner in re.findall(r"^!#include (\S+)\s*$", dest.read_text(errors="replace"), re.M):
        if "://" in inner or ".." in inner:
            continue
        try:
            data = download(url.rsplit("/", 1)[0] + "/" + inner)
            if data.lstrip()[:1] != b"<":
                keep(LIST_DIR / f"{name}--{inner.replace('/', '_')}", data)
        except OSError:
            pass
    return dest


def fingerprint(compiler):
    """Changes when the compiled rules would: the lists, or what converts them."""
    h = hashlib.sha256(f"{FORMAT}".encode())
    h.update(Path(compiler).read_bytes())
    for path in sorted(LIST_DIR.glob("*.txt")):
        h.update(path.name.encode())
        # Without the comments: every list has the time it was made in one.
        h.update(re.sub(rb"(?m)^! .*\n?", b"", path.read_bytes()))
    return h.hexdigest()[:16]


def read_stamp():
    """(when the lists were last refreshed, rules, fingerprint), or None."""
    try:
        when, total, mark = STAMP.read_text().split()[:3]
        return float(when), int(total), mark
    except (OSError, ValueError):
        return None


class Shield:
    def __init__(self, settings):
        self.settings = settings
        LIST_DIR.mkdir(parents=True, exist_ok=True)
        STORE_DIR.mkdir(parents=True, exist_ok=True)
        self.store = WebKit.UserContentFilterStore.new(str(STORE_DIR))
        self.filters = {}  # group -> compiled WebKit filter
        self.managers = []  # UserContentManagers that carry the filters
        self.ready = False
        self._waiting = []
        self._to_load = 0
        self._refreshing = False
        self.status = "Loading"
        self.allowed = set(storage.read_json(ALLOW_FILE, []))
        self.on_status = None
        self._tell_pages()
        settings.watchers.append(lambda key: self._tell_pages() if key == "block_ads" else None)

    @property
    def filter(self):
        """The ads list, once there is one (what the tests wait for)."""
        return self.filters.get("ads")

    # -- the sites you've turned it off for ---------------------------------

    def is_allowed(self, host):
        host = (host or "").removeprefix("www.")
        return any(host == a or host.endswith("." + a) for a in self.allowed)

    def set_allowed(self, host, allowed):
        host = (host or "").removeprefix("www.")
        if not host:
            return
        (self.allowed.add if allowed else self.allowed.discard)(host)
        storage.write_json(ALLOW_FILE, sorted(self.allowed))
        self._tell_pages()

    def _tell_pages(self):
        """Where the lists' scripts don't run, for the helper in each page."""
        PAGES.mkdir(parents=True, exist_ok=True)
        keep(PAGES / "off", "\n".join(sorted(self.allowed) if self.settings["block_ads"] else ["*"]).encode())

    # -- loading and refreshing ---------------------------------------------

    def attach(self, manager):
        self.managers.append(manager)
        for flt in self.filters.values():
            manager.add_filter(flt)

    def detach(self, manager):
        if manager in self.managers:
            self.managers.remove(manager)

    def start(self):
        self._to_load = len(GROUPS)
        for group in GROUPS:
            self.store.load(filter_id(group), None, self._loaded, group)
        # Gives up waiting after a second: a page is better late with ads than
        # not at all.
        GLib.timeout_add(1000, self._give_up_waiting)

    def when_ready(self, callback):
        """Run callback once the rules are in place (or a second has gone by)."""
        if self.ready:
            callback()
        else:
            self._waiting.append(callback)

    def _set_ready(self):
        if self.ready:
            return
        self.ready = True
        waiting, self._waiting = self._waiting, []
        for cb in waiting:
            cb()

    def _give_up_waiting(self):
        self._set_ready()
        return False

    def _loaded(self, store, result, group):
        try:
            self.filters[group] = store.load_finish(result)
        except GLib.Error:
            pass
        self._to_load -= 1
        if self._to_load:
            return
        self._apply()
        if self.filters:
            self._set_status(f"On · {self._rule_count()} rules")
        else:
            self._set_status("Downloading filter lists…")
        self._set_ready()
        if self._stale() or len(self.filters) < len(GROUPS) or not (PAGES / "pages.bin").exists():
            self.refresh()

    def rule_count(self):
        """How many rules the lists last compiled to ("164,327"), or None."""
        count = self._rule_count()
        return count if self.filters and count[:1].isdigit() else None

    def _rule_count(self):
        stamp = read_stamp()
        return f"{stamp[1]:,}" if stamp else "Brave"

    def _stale(self):
        stamp = read_stamp()
        return stamp is None or time.time() - stamp[0] > self.settings["adblock_refresh_days"] * 86400

    def _apply(self):
        for m in self.managers:
            m.remove_all_filters()
            for flt in self.filters.values():
                m.add_filter(flt)

    def _set_status(self, text):
        self.status = text
        if self.on_status:
            self.on_status(text)

    def refresh(self):
        if self._refreshing:
            return
        self._refreshing = True
        threading.Thread(target=self._download_and_convert, daemon=True).start()

    def _fail(self, text):
        self._refreshing = False
        if not self.filters:
            self._set_status(text)
        return False

    def _download_and_convert(self):
        """On a thread: everything but putting the new rules into the pages."""
        compiler = compiler_path()
        if not compiler:
            GLib.idle_add(self._fail, "Off: seek-adblock not built (see README)")
            return
        paths = [p for p in (fetch_list(*item) for item in LISTS.items()) if p]
        if not paths:
            GLib.idle_add(self._fail, "Off: couldn't download filter lists")
            return
        mark, stamp = fingerprint(compiler), read_stamp()
        if stamp and stamp[2] == mark and len(self.filters) == len(GROUPS) and (PAGES / "pages.bin").exists():
            STAMP.write_text(f"{time.time()} {stamp[1]} {mark}")
            GLib.idle_add(self._unchanged)
            return
        rules = [ROOT / f"rules-{group}.json" for group in GROUPS]
        try:
            out = subprocess.run([compiler, str(ROOT), *map(str, paths)],
                                 capture_output=True, text=True, timeout=300)
            if out.returncode:
                raise subprocess.SubprocessError(out.stderr)
            total = sum(map(int, out.stdout.split()))
            GLib.idle_add(self._set_status, "Compiling rules…")
            done = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("compile.py")), str(STORE_DIR),
                 *(f"{filter_id(g)}={r}" for g, r in zip(GROUPS, rules))],
                capture_output=True, text=True, timeout=600)
            if done.returncode:
                raise subprocess.SubprocessError(done.stderr)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            print(f"seek: the filter rules could not be made: {e}", file=sys.stderr)
            GLib.idle_add(self._fail, "Off: the filter lists couldn't be compiled")
            return
        finally:
            for path in rules:  # 20 MB of JSON nothing reads again
                path.unlink(missing_ok=True)
        STAMP.write_text(f"{time.time()} {total} {mark}")
        GLib.idle_add(self._load_new)

    def _unchanged(self):
        self._refreshing = False
        self._set_status(f"On · {self._rule_count()} rules")
        return False

    def _load_new(self):
        """The new rules, compiled on disk: into the pages between animations."""
        new, left = {}, list(GROUPS)

        def put_in():
            if motion.busy():
                GLib.timeout_add(QUIET_POLL_MS, lambda: (put_in(), False)[1])
                return
            self.filters.update(new)
            self._apply()
            memory.trim()
            for old in OLD_FILTERS:
                self.store.remove(old, None, lambda store, res: _quietly(store.remove_finish, res))
            self._unchanged()

        def loaded(store, result, group):
            try:
                new[group] = store.load_finish(result)
            except GLib.Error as e:
                print(f"seek: the new {group} rules didn't load: {e.message}", file=sys.stderr)
            left.remove(group)
            if not left:
                put_in()

        for group in GROUPS:
            self.store.load(filter_id(group), None, loaded, group)
        return False


def _quietly(finish, result):
    try:
        finish(result)
    except GLib.Error:
        pass
