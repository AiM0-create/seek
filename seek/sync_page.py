"""seek://sync: starting it, joining it from another computer, and what goes."""

import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import plate  # noqa: E402
from .sync import FOLDER, KEY_FILE, Trouble  # noqa: E402

HIDDEN = " ".join(["••••••"] * 4)


def ago(when):
    if type(when) not in (int, float):
        return "Never seen"
    s = time.time() - when
    if s < 90:
        return "Just now"
    if s < 5400:
        return f"{round(s / 60)} minutes ago"
    return time.strftime("%-d %B, %H:%M", time.localtime(when))


class SyncPage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        self.sync = tab.window.app.sync
        self.folder = None   # chosen, and in use already: its phrase is asked for
        self.shown = False   # the phrase
        self.said = ""
        self.body = plate.vbox("plate-column", 18)
        self.append(self.column(self.body))
        self.watch(self.sync)
        self.connect("map", lambda *_: self.fill())

    def fill(self):
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)
        self.body.append(plate.label("Sync", "plate-heading"))
        s = self.sync
        if s.possible:
            self.body.append(plate.label(s.possible, "plate-detail", wrap=True))
        elif s.on:
            self._on(s)
        elif self.folder is not None:
            self._join()
        else:
            self._off()
        if self.said:
            self.body.append(plate.label(self.said, "plate-detail", wrap=True))

    def _card(self, name, *rows):
        self.body.append(plate.label(name, "plate-group"))
        card = plate.vbox("plate-card")
        for r in rows:
            card.append(r)
        self.body.append(card)

    # -- off -----------------------------------------------------------------------

    def _off(self):
        self.start = plate.pill("Choose a Folder…", self._choose, main=True)
        self._card("Your bookmarks, history and settings on all your computers", plate.line(
            "Use a folder you share already", "One that Google Drive, Dropbox, Nextcloud or Syncthing keeps the same on "
            "each computer. Seek writes only encrypted files there", (self.start,)))
        self.body.append(plate.label("Choose the same folder on every computer. The first one gives you a phrase, and "
                                     "the others ask for it.", "plate-detail", wrap=True))

    def _choose(self):
        def chosen(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:
                return  # put away without choosing
            if folder is not None and folder.get_path():
                self.use(folder.get_path())

        Gtk.FileDialog(title="The folder your computers share", initial_folder=Gio.File.new_for_path(str(Path.home()))
                       ).select_folder(self.window, None, chosen)

    def use(self, path):
        folder = Path(path)
        if folder.name != FOLDER:
            folder = folder / FOLDER
        self.said = ""
        if (folder / KEY_FILE).exists():
            self.folder = path
            self.fill()
            self.entry.grab_focus()
        else:
            self._begin(path, None)

    def _join(self):
        self.entry = Gtk.Entry(placeholder_text="The phrase from your other computer", width_chars=32, valign=Gtk.Align.CENTER)
        self.entry.connect("activate", lambda _e: self.join())
        self._card("This folder syncs already", plate.line(
            "Its phrase", "On your other computer: Settings, Sync, Show", (self.entry, plate.pill("Join", self.join, main=True))))

    def join(self):
        if self.entry.get_text().strip():
            self._begin(self.folder, self.entry.get_text())

    def _begin(self, path, phrase):
        self.said = "Starting…"

        def done(trouble):
            if self.tab is None or self.tab.native is not self:
                return
            self.said = str(trouble) if isinstance(trouble, Trouble) else ""
            if trouble is None:
                self.folder, self.shown = None, phrase is None  # to be written down, where it is new
            self.fill()

        self.sync.begin(path, phrase, done)

    # -- on --------------------------------------------------------------------------

    def _on(self, s):
        state = s.status or (f"Up to date · {ago(s.last)}" if s.last else "Reading the folder…")
        self._card("Folder", plate.line(s.place["folder"], state, (plate.pill("Sync Now", lambda: s.soon(0)),)))
        phrase = s.phrase or ""
        ends = [plate.pill("Hide" if self.shown else "Show", self._show)]
        if self.shown:
            ends.insert(0, plate.pill("Copy", self._copy))
        self._card("To join from another computer", plate.line(
            phrase if self.shown and phrase else HIDDEN,
            "Write it down and keep it safe. Whoever has it and the folder can read what is synced", ends))
        self._card("What goes", plate.line("Bookmarks and settings", "How much memory tabs may use, and folders, stay each "
                                                                     "computer's own"),
                   plate.line("History", "Clearing it here clears it on all of them",
                              (plate.switch(s.includes("history"), lambda on: s.include("history", on)),)),
                   plate.line("Passwords", "From this computer's keyring to the others'. Turn it on for each",
                              (plate.switch(s.includes("passwords"), self._passwords),)))
        others = s.state.get("computers", [])
        rows = [plate.line(name, ago(when)) for name, when in others]
        self._card("Your other computers", *(rows or [plate.line("None yet", "Choose the same folder in Seek on another one")]))
        end = plate.pill("Stop on This Computer…", self._stop)
        end.set_halign(Gtk.Align.START)
        self.body.append(end)

    def _show(self):
        self.shown = not self.shown
        self.fill()

    def _copy(self):
        self.get_clipboard().set(self.sync.phrase or "")
        self.window.toast("Phrase copied")

    def _passwords(self, on):
        self.sync.include("passwords", on)

    def _stop(self):
        def stop():
            self.shown = False
            self.sync.stop()

        plate.sure(self.window, "Stop syncing here?", "What is on this computer stays. Your other computers go on without it.",
                   "Stop", stop)
