"""The ad blocker: Brave's filter engine, enforced inside WebKit.

The same filter lists Brave ships with (EasyList, EasyPrivacy, uBlock Origin's
filters and Brave's own) are turned into WebKit content-blocker rules by
`seek-adblock`, a small program built on Brave's adblock-rust. WebKit then
applies those rules in its network stack, before a request is made and before
a stylesheet is applied -- so an ad never downloads and there is nothing for
JavaScript to do while the page runs.

WebKit takes at most 150,000 rules in one list, so the rules are kept as two
lists: ads and trackers, and cookie notices (Brave's "block cookie consent
notices"). Each list's exceptions sit with the rules they undo.

Compiling ~140k rules takes WebKit about ten seconds, so it happens only when
the lists are refreshed, in the background; at launch the compiled copy is
loaded from disk in a few milliseconds.
"""

import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import GLib, WebKit  # noqa: E402

from . import motion, storage  # noqa: E402

# Each group becomes one WebKit content filter.
GROUPS = {
    "ads": {
        "easylist": "https://easylist.to/easylist/easylist.txt",
        "easyprivacy": "https://easylist.to/easylist/easyprivacy.txt",
        "ublock-filters": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/filters.txt",
        "ublock-privacy": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/privacy.txt",
        "ublock-quick-fixes": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/quick-fixes.txt",
        "ublock-unbreak": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/unbreak.txt",
        "brave-specific": "https://raw.githubusercontent.com/brave/adblock-lists/master/brave-lists/brave-specific.txt",
        "brave-unbreak": "https://raw.githubusercontent.com/brave/adblock-lists/master/brave-unbreak.txt",
    },
    "cookies": {
        "easylist-cookie": "https://secure.fanboy.co.nz/fanboy-cookiemonster.txt",
        "ublock-cookies": "https://raw.githubusercontent.com/uBlockOrigin/uAssets/master/filters/annoyances-cookies.txt",
    },
}

ROOT = storage.DATA / "adblock"
LIST_DIR = ROOT / "lists"
STORE_DIR = ROOT / "compiled"
STAMP = ROOT / "updated"
ALLOW_FILE = ROOT / "allowed-sites.json"
# WebKit reads a list on the main loop (half a second or more for the ads
# list) and then compiles it on a thread for several seconds more: a list
# goes to WebKit only after this long without an animation, and the compiled
# list goes into the pages only between animations.
HAND_OFF_IDLE_S = 10.0
QUIET_POLL_MS = 250  # how often they look for that moment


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

    # -- loading and refreshing ---------------------------------------------

    def attach(self, manager):
        self.managers.append(manager)
        for flt in self.filters.values():
            manager.add_filter(flt)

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
        if self._stale() or len(self.filters) < len(GROUPS):
            self.refresh()

    def rule_count(self):
        """How many rules the lists last compiled to ("164,327"), or None."""
        count = self._rule_count()
        return count if self.filters and count[:1].isdigit() else None

    def _rule_count(self):
        try:
            return f"{int(STAMP.read_text().split()[1]):,}"
        except (OSError, ValueError, IndexError):
            return "Brave"

    def _stale(self):
        try:
            when = float(STAMP.read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return True
        return time.time() - when > self.settings["adblock_refresh_days"] * 86400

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
        compiler = compiler_path()
        if not compiler:
            GLib.idle_add(self._fail, "Off: seek-adblock not built (see README)")
            return
        outputs = {}
        for group, lists in GROUPS.items():
            paths = []
            for name, url in lists.items():
                dest = LIST_DIR / f"{name}.txt"
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "Seek/0.1"})
                    with urllib.request.urlopen(req, timeout=60) as r:
                        data = r.read()
                    if len(data) > 100:
                        tmp = dest.with_suffix(".tmp")
                        tmp.write_bytes(data)
                        os.replace(tmp, dest)
                except OSError:
                    pass  # offline: keep using the copy from last time, if any
                if dest.exists():
                    paths.append(str(dest))
            if not paths:
                continue
            out_json = ROOT / f"rules-{group}.json"
            try:
                out = subprocess.run(
                    [compiler, str(out_json), *paths], capture_output=True, text=True, timeout=300
                )
            except (OSError, subprocess.TimeoutExpired):
                continue
            if out.returncode == 0 and out.stdout:
                outputs[group] = (out_json, int(out.stdout.split()[0]))
        if not outputs:
            GLib.idle_add(self._fail, "Off: couldn't download filter lists")
            return
        GLib.idle_add(self._compile, outputs)

    def _compile(self, outputs):
        """Hand each group's rules to WebKit, one after the other."""
        self._set_status("Compiling rules…")
        pending = list(outputs.items())
        total = sum(n for _, n in outputs.values())

        def later(fn):
            GLib.timeout_add(QUIET_POLL_MS, lambda: (fn(), False)[1])

        def next_one():
            if pending and motion.idle_for() < HAND_OFF_IDLE_S:
                later(next_one)
                return
            if not pending:
                self._apply()
                STAMP.write_text(f"{time.time()} {total}")
                self._set_status(f"On · {total:,} rules")
                self._refreshing = False
                return
            group, (path, _n) = pending.pop(0)

            def done(store, result):
                try:
                    flt = store.save_finish(result)
                except GLib.Error as e:
                    print(f"seek: WebKit refused the {group} rules: {e.message}")
                    flt = None

                def put_in():
                    if motion.busy():
                        later(put_in)
                        return
                    if flt is not None:
                        self.filters[group] = flt
                        self._apply()
                    next_one()

                put_in()

            self.store.save(filter_id(group), GLib.Bytes.new(path.read_bytes()), None, done)

        next_one()
        return False
