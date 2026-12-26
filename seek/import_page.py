"""Bringing things over from another browser: the panel, in its own page
(seek://import) and in the welcome. It counts first; nothing is taken until
the button is pressed, and the other browser's files are only read."""

import threading
import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import importer, plate, storage  # noqa: E402
from .bookmarks_page import choose_file  # noqa: E402

RECORD = storage.DATA / "imports.json"
KINDS = (("bookmarks", "Bookmarks"), ("history", "History"), ("passwords", "Passwords"), ("tabs", "Open tabs"))


class ImportPanel(Gtk.Box):
    def __init__(self, page):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.page = page
        self.profiles = importer.profiles()
        self.found = None
        self.want = {"bookmarks": True, "history": True, "passwords": True, "tabs": False}
        self.replace = False
        self.when_brought = lambda: None
        self.card = plate.vbox("plate-card")
        self.append(self.card)
        foot = Gtk.Box(spacing=8)
        self.said = plate.label("", "plate-detail", wrap=True, hexpand=True)
        foot.append(self.said)
        foot.append(plate.pill("From a File…", lambda: choose_file(page, self.said.set_label)))
        self.go = plate.pill("Bring Them In", self.bring, main=True)
        foot.append(self.go)
        self.append(foot)
        self.profile = None
        if self.profiles:
            self._choose(self.profiles[0])
        else:
            self.card.append(plate.line("No other browser found", "Brave, Chrome, Edge and Chromium are looked for. "
                                        "Any other can export its bookmarks to a file"))
            self.go.set_visible(False)

    def _choose(self, profile):
        self.profile, self.found = profile, None
        self._draw()

        def count():
            found = importer.survey(profile)
            GLib.idle_add(lambda: self._counted(profile, found) and False)

        threading.Thread(target=count, name="seek-import", daemon=True).start()

    def _counted(self, profile, found):
        if profile is self.profile:
            self.found = found
            self._draw()

    def _record_key(self):
        """What was brought before is remembered for each of Seek's own profiles."""
        mine = self.page.tab.profile.key
        return self.profile.key + (f" → {mine}" if mine else "")

    def _records(self):
        stored = storage.read_json(RECORD, {})
        return stored if isinstance(stored, dict) else {}

    def _draw(self):
        while (child := self.card.get_first_child()) is not None:
            self.card.remove(child)
        options = [(p, p.browser if p.name in ("Default", p.browser) else f"{p.browser} · {p.name}") for p in self.profiles]
        before = self._records().get(self._record_key())
        before = before if isinstance(before, dict) else None
        detail = "Counting…" if self.found is None else "Its files are only read, never changed"
        if before and isinstance(before.get("when"), (int, float)):
            detail = "Brought before, on " + time.strftime("%-d %B", time.localtime(before["when"]))
        self.card.append(plate.line("From", detail, (plate.dropdown(options, self.profile, self._choose),)))
        total = 0
        for kind, name in KINDS:
            n = 0
            if self.found is not None:
                things = self.found[kind]
                n = (importer.count_bookmarks(things) if kind == "bookmarks" else
                     things if kind == "passwords" else len(things))
            if kind == "passwords" and not self.page.app.passwords.store.available:
                n = 0
            total += n if self.want[kind] else 0
            s = plate.switch(self.want[kind] and n > 0, lambda on, k=kind: self._want(k, on))
            s.set_sensitive(n > 0)
            what = {"bookmarks": "bookmark", "history": "page", "passwords": "password", "tabs": "tab"}[kind]
            self.card.append(plate.line(
                name, "" if self.found is None else f"{n:,} {what}{'' if n == 1 else 's'}" if n else "None", (s,)))
        if before and self.want["bookmarks"]:
            self.card.append(plate.line(
                "Replace the bookmarks brought before", "Yours, and those from elsewhere, stay",
                (plate.switch(self.replace, lambda on: setattr(self, "replace", on)),)))
        self.go.set_sensitive(total > 0)

    def _want(self, kind, on):
        self.want[kind] = on
        self.go.set_sensitive(any(self.want[k] and self.found[k] for k, _n in KINDS))

    def brought(self):
        """Whether anything has come from a browser yet."""
        return bool(self._records())

    def bring(self):
        app, found, key = self.page.app, self.found, self.profile.key
        into = self.page.tab.profile
        said = []
        if self.want["bookmarks"] and found["bookmarks"]:
            if self.replace:
                into.bookmarks.drop_from(key)
            said.append(plate.came(*into.bookmarks.merge(found["bookmarks"], key), "bookmark"))
        if self.want["history"] and found["history"]:
            new = into.history.merge(found["history"])
            said.append(plate.came(new, len(found["history"]) - new, "page") + " in your history")
        if self.want["tabs"] and found["tabs"]:
            w = self.page.window
            for url, title, pinned in found["tabs"]:
                # Asleep until they're looked at.
                w.open_tab(url, select=False, title=title, pinned=pinned, home=url if pinned else None, lazy=True,
                           refresh=False)
            w.refresh_rows()
            n = len(found["tabs"])
            said.append(f"{n} tab{'' if n == 1 else 's'}, asleep")
        records = self._records()
        records[self._record_key()] = {"when": time.time()}
        storage.write_json(RECORD, records)
        self.replace = False
        self._draw()
        self.said.set_label(" · ".join(said))
        self.when_brought()
        if self.want["passwords"] and found["passwords"] and app.passwords.store.available:
            self._bring_passwords(said)

    def _bring_passwords(self, said):
        profile, store = self.profile, self.page.app.passwords.store
        self.go.set_sensitive(False)
        self.said.set_label(" · ".join([*said, "Reading passwords…"]))

        def done(new, updated, had, refused, missed):
            text = plate.came(new, had, "password") + (f", {updated:,} updated" if updated else "")
            if refused:
                text += f", {refused:,} refused by the keyring"
            if missed:
                text += f", {missed:,} couldn't be read"
            self.said.set_label(" · ".join([*said, text]))
            self.go.set_sensitive(True)

        def read():
            try:
                items, missed = importer.read_passwords(profile)
            except ImportError:  # no python3-cryptography
                items, missed = [], self.found["passwords"]
            GLib.idle_add(lambda: store.save_many(items, lambda *n: done(*n, missed)) and False)

        threading.Thread(target=read, name="seek-import", daemon=True).start()


class ImportPage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        body = plate.vbox("plate-column", 18)
        body.append(plate.label("Bring Things Over", "plate-heading"))
        self.panel = ImportPanel(self)
        body.append(self.panel)
        body.append(plate.label("Passwords go into the desktop's keyring, and are listed at seek://passwords.", "plate-detail",
                                wrap=True))
        self.append(self.column(body, 600))
