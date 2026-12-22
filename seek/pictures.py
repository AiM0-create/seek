"""Small pictures of pages, for the Ctrl+Tab cards and a pin's preview. In
memory only, and only for the tabs left last."""

import threading

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, WebKit  # noqa: E402

WIDTH = 352
SHAPE = 0.62  # height over width
KEPT = 10


def take(tab, done=None):
    """Picture the tab's page as it is now. A sleeping tab is left asleep."""
    view = tab.view
    if view is None or tab.floating or view.get_width() <= 0 or tab.url == "about:blank":
        return

    def got(v, res):
        try:
            texture = v.get_snapshot_finish(res)
        except GLib.Error:
            return

        def keep(small):
            if small is not None and tab.view is v:
                tab.picture = small
                if done is not None:
                    done()
            return False

        # Copying and shrinking a whole page takes longer than a frame.
        threading.Thread(target=lambda: GLib.idle_add(keep, _small(texture)), name="seek-picture", daemon=True).start()

    view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE, None, got)


def _small(texture):
    """The top of the page, WIDTH wide."""
    w, h = texture.get_width(), texture.get_height()
    if w < 8 or h < 8:
        return None
    pixels = Gdk.pixbuf_get_from_texture(texture)
    if pixels is None:
        return None
    pixels = pixels.new_subpixbuf(0, 0, w, min(h, round(w * SHAPE)))
    scale = min(1.0, WIDTH / w)
    small = pixels.scale_simple(max(1, round(w * scale)), max(1, round(pixels.get_height() * scale)),
                                GdkPixbuf.InterpType.BILINEAR)
    return Gdk.Texture.new_for_pixbuf(small)


def frame(width, height):
    """(widget, its Gtk.Picture): the picture filling exactly this room,
    whatever its own size."""
    picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER)
    room = Gtk.Box()
    room.set_size_request(width, height)
    over = Gtk.Overlay(child=room, overflow=Gtk.Overflow.HIDDEN)
    over.add_overlay(picture)
    return over, picture


def forget(tabs):
    """Keep the pictures of the tabs left last, and drop the rest."""
    kept = sorted((t for t in tabs if t.picture is not None), key=lambda t: t.left, reverse=True)
    for t in kept[KEPT:]:
        t.picture = None
