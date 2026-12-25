"""seek://downloads: what is on its way, and what came."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from . import downloads as D  # noqa: E402
from . import plate  # noqa: E402
from .timer import Timer  # noqa: E402
from .web import bare  # noqa: E402


class DownloadsPage(plate.Listed):
    def __init__(self, tab):
        self.rows = []  # [(item, row, progress bar)]
        self._shown = None
        self._timer = Timer()
        self.clear = plate.pill("Clear List", lambda: self.app.downloads.forget_all())
        folder = plate.pill("Open Folder", self._open_folder)
        super().__init__(tab, "Downloads", "Search your downloads", self.clear, plate.pill("Folders…", self._folders), folder)
        self.watch(self.app.downloads)
        self.connect("unmap", lambda *_: self._timer.stop())

    def gone(self):
        self._timer.stop()
        super().gone()

    def fill(self):
        if not self.get_mapped():
            return
        words = self.words()
        items = [i for i in self.app.downloads.items if all(w in f"{i.name} {i.url}".lower() for w in words)]
        if self.tab.profile.private is False:
            items = [i for i in items if not i.private]
        shown = [(i, i.state) for i in items]
        if shown != self._shown:
            self._shown = shown
            self._build(items, bool(words))
        self._tick()

    def _tick(self):
        """While something is on its way, how far it is."""
        self._refresh()
        if any(i.state == D.UNDERWAY for i, *_ in self.rows):
            self._timer.start(500, self._tick)

    def _refresh(self):
        for item, row, bar in self.rows:
            where = "" if item.state == D.UNDERWAY else f" · {bare(item.url).split('/', 1)[0]}"
            row.detail.set_label(item.status() + where)
            row.detail.set_visible(True)
            if bar is not None:
                if item.fraction is None:
                    bar.pulse()
                else:
                    bar.set_fraction(item.fraction)

    def _build(self, items, searching):
        self.empty()
        self.rows = []
        now = [i for i in items if i.state == D.UNDERWAY]
        before = [i for i in items if i.state != D.UNDERWAY]
        self.clear.set_sensitive(bool(before))
        if not items:
            self.nothing("Nothing matches" if searching else "Files you download are listed here")
        for name, some in (("Current downloads", now), ("Completed", before)):
            if some:
                card = self.group(name)
                for item in some:
                    card.append(self._row(item))

    def _row(self, item):
        d = self.app.downloads
        kind, _sure = Gio.content_type_guess(item.name, None)
        icon = Gtk.Image(gicon=Gio.content_type_get_icon(kind), pixel_size=28)
        there = item.state == D.DONE and os.path.exists(item.path)
        if item.state == D.UNDERWAY:
            ends = (plate.pill("Stop", lambda: d.stop(item)),)
        elif there:
            ends = (plate.pill("Open", lambda: self._launch(item, False)),
                    plate.door("folder-symbolic", "Show in its folder", lambda: self._launch(item, True)))
        else:
            ends = (plate.pill("Download Again" if item.state == D.DONE else "Retry", lambda: d.retry(item)),)
        if item.state != D.UNDERWAY:
            ends += (plate.door("window-close-symbolic", "Remove from this list", lambda: d.forget(item)),)
        row = plate.line(item.name, item.status(), ends, icon)
        bar = None
        if item.state == D.UNDERWAY:
            bar = Gtk.ProgressBar(margin_top=5)
            row.title.get_parent().append(bar)
        elif there:
            drag = Gtk.DragSource(actions=Gdk.DragAction.COPY)
            files = Gdk.FileList.new_from_list([Gio.File.new_for_path(item.path)])
            value = GObject.Value(Gdk.FileList, files)
            drag.set_content(Gdk.ContentProvider.new_for_value(value))
            row.add_controller(drag)
        self.rows.append((item, row, bar))
        return row

    def _launch(self, item, folder):
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(item.path))
        window = self.window

        def done(l, res):
            try:
                (l.open_containing_folder_finish if folder else l.launch_finish)(res)
            except GLib.Error:
                window.toast("Couldn't open the folder" if folder else f"No app opens {item.name}")

        (launcher.open_containing_folder if folder else launcher.launch)(window, None, done)

    def _folders(self):
        from .folders_card import manage
        return manage(self.window)

    def _open_folder(self):
        folder = self.app.downloads.folder()
        Gtk.FileLauncher.new(Gio.File.new_for_path(str(folder))).launch(self.window, None, None)
