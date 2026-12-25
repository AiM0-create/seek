"""The picture over a tab that is waking, so its page doesn't come back as a
blank. Taken as it falls asleep and kept in a cache folder emptied at launch;
never for a private tab."""

import shutil
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, WebKit  # noqa: E402

from . import storage  # noqa: E402
from .timer import Timer  # noqa: E402

DIR = storage.CACHE / "covers"
LONGEST_MS = 4000       # over a page that is slow to come
AFTER_COMMIT_MS = 450   # by then a page has something to show


def start():
    shutil.rmtree(DIR, ignore_errors=True)


def path_of(tab):
    return DIR / f"{id(tab)}.jpg"


def save(tab, then):
    """Picture the tab's page, then go on with then(), whatever came of it."""
    view = tab.view
    if tab.profile.private or view.get_width() <= 0:
        then()
        return

    def got(v, res):
        try:
            texture = v.get_snapshot_finish(res)
        except GLib.Error:
            texture = None
        if texture is not None and texture.get_width() > 8 and texture.get_height() > 8:
            path = path_of(tab)

            def write():
                try:
                    DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
                    page = Gdk.pixbuf_get_from_texture(texture)
                    w, h = page.get_width(), page.get_height()
                    solid = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, w, h)  # JPEG has no clear pixels
                    solid.fill(0xFFFFFFFF)
                    page.composite(solid, 0, 0, w, h, 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
                    solid.savev(str(path), "jpeg", ["quality"], ["80"])
                except (GLib.Error, OSError, AttributeError):
                    path.unlink(missing_ok=True)

            threading.Thread(target=write, name="seek-cover", daemon=True).start()
        then()

    view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE, None, got)


def forget(tab):
    path_of(tab).unlink(missing_ok=True)


class Cover(Gtk.Picture):
    """A window's: over its pages, showing the one that is waking as it was."""

    def __init__(self):
        super().__init__(content_fit=Gtk.ContentFit.COVER, can_target=False, visible=False)
        self.of = None  # the tab
        self._timer = Timer()

    def lay(self, tab):
        self.lift()
        path = path_of(tab)
        if tab.pair is None and path.exists():
            self.set_filename(str(path))
            self.set_visible(True)
            self.of = tab
            self._timer.start(LONGEST_MS, self.lift)

    def lift(self, after=0):
        """Take it off, at once or in a moment."""
        if after:
            self._timer.start(after, self.lift)
            return
        self._timer.stop()
        self.of = None
        self.set_visible(False)
        self.set_paintable(None)
