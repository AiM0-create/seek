"""The card beside a pin the pointer rests on: a picture, the title, the
site. Nothing is loaded or woken to make one."""

import re
import weakref

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from . import pictures  # noqa: E402
from .web import bare, host_of  # noqa: E402

REST_MS = 600
NEXT_MS = 80   # from one pin to the next, with a card up
GRACE_MS = 120
WIDTH, HEIGHT = 260, 161


def status(tab):
    """"mail.example · 3 unread · Asleep"."""
    parts = [host_of(tab.url) or bare(tab.url)]
    unread = re.match(r"\((\d+)\+?\)", tab.title or "")
    if unread:
        parts.append(f"{unread[1]} unread")
    if tab.asleep:
        parts.append("Asleep")
    return " · ".join(p for p in parts if p)


class Preview(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, visible=False, can_target=False,
                         halign=Gtk.Align.START, valign=Gtk.Align.START)
        self._window = weakref.ref(window)
        self.add_css_class("preview")
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.tab = None
        self._timer = None
        self.framed, self.picture = pictures.frame(WIDTH, HEIGHT)
        self.append(self.framed)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        words.add_css_class("preview-words")
        self.title, self.detail = Gtk.Label(xalign=0), Gtk.Label(xalign=0)
        for label, css in ((self.title, "preview-title"), (self.detail, "preview-detail")):
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(1)
            label.set_hexpand(True)
            label.add_css_class(css)
            words.append(label)
        words.set_size_request(WIDTH, -1)
        self.append(words)

    def over(self, tab):
        """The pointer is on this tab's pin (None: it left)."""
        self._stop()
        if tab is None:
            if self.get_visible():
                self._timer = GLib.timeout_add(GRACE_MS, self._later, None)
        else:
            self._timer = GLib.timeout_add(NEXT_MS if self.get_visible() else REST_MS, self._later, tab)

    def hide(self):
        self._stop()
        self.set_visible(False)
        self.tab = None

    def _stop(self):
        if self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None

    def _later(self, tab):
        self._timer = None
        if tab is None:
            self.hide()
        else:
            self._show(tab)
        return False

    def _show(self, tab):
        w = self._window()
        anchor = w.column.anchor_for(tab)
        ok, b = anchor.compute_bounds(w.root) if anchor is not None and anchor.get_mapped() else (False, None)
        if not ok or w.site_card_open():
            return
        self.tab = tab
        self._fill()
        left = w.column.side == "left"
        x = b.get_x() + b.get_width() + 8 if left else b.get_x() - WIDTH - 10
        self.set_margin_start(max(0, int(x)))
        self.set_margin_top(max(0, int(b.get_y())))
        self.set_visible(True)
        if tab.view is not None:
            pictures.take(tab, lambda: self.tab is tab and self._fill())

    def _fill(self):
        tab = self.tab
        self.picture.set_paintable(tab.picture)
        self.framed.set_visible(tab.picture is not None)
        self.title.set_label(tab.display_title)
        self.detail.set_label(status(tab))
