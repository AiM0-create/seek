"""Peek: Shift+click a link and its page opens in a panel over the one you are
reading. Esc, a click outside, or × puts it away; "Open as Tab" moves the very
same page into the column, already loaded."""

import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import GLib, GObject, Graphene, Gtk, Pango  # noqa: E402

from . import motion  # noqa: E402
from .names import display  # noqa: E402
from .scalebin import ScaleBin  # noqa: E402
from .tab import Tab  # noqa: E402
from .web import host_of  # noqa: E402

INSET = 24


class Peek(Gtk.Box):
    """An overlay over the card: a dimmed backdrop and a panel inset 24 px.

    Its Tab is a real Tab that is not in window.tabs, so the column never
    shows it and the window's callbacks ignore it."""

    # The settle spring overshoots 1.0, which opacity refuses: fade clamps.
    @GObject.Property(type=float, default=1.0)
    def fade(self):
        return self._fade

    @fade.setter
    def fade(self, value):
        self._fade = value
        self.set_opacity(max(0.0, min(1.0, value)))

    @property
    def window(self):
        return self._window()

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._fade = 1.0
        self._window = weakref.ref(window)  # the window owns this widget: a strong ref is a cycle through C
        self.tab = None
        self.origin = None
        self.add_css_class("peek-backdrop")
        self.set_hexpand(True)
        self.set_vexpand(True)

        self.panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.panel.add_css_class("peek")
        self.panel.set_overflow(Gtk.Overflow.HIDDEN)
        self.panel.set_vexpand(True)
        self.panel.set_hexpand(True)

        bar = Gtk.Box(spacing=6)
        bar.add_css_class("peek-bar")
        self.host = Gtk.Label(xalign=0)
        self.host.add_css_class("peek-host")
        self.host.set_hexpand(True)
        self.host.set_ellipsize(Pango.EllipsizeMode.START)  # the end of a host says whose it is
        self.lock = Gtk.Image()
        self.lock.set_pixel_size(12)
        self.lock.add_css_class("unsafe")
        bar.append(self.lock)
        bar.append(self.host)
        keep = Gtk.Button(label="Open as Tab")
        keep.add_css_class("peek-keep")
        keep.connect("clicked", lambda *_: self.keep())
        bar.append(keep)
        x = Gtk.Button(icon_name="window-close-symbolic")
        x.add_css_class("peek-close")
        x.set_tooltip_text("Close")
        x.connect("clicked", lambda *_: self.close())
        bar.append(x)
        self.panel.append(bar)

        self._bin = ScaleBin(self.panel)
        for side in ("top", "bottom", "start", "end"):
            getattr(self._bin, f"set_margin_{side}")(INSET)
        self._bin.set_hexpand(True)
        self._bin.set_vexpand(True)
        self.append(self._bin)

        click = Gtk.GestureClick(button=0)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self._on_pressed)
        self.add_controller(click)
        self.set_visible(False)

    def is_open(self):
        return self.tab is not None and self.get_visible()

    # -- opening and closing ------------------------------------------------

    def open(self, uri, from_tab):
        origin = self.origin if (self.tab is not None and from_tab is self.tab) else from_tab
        if self.tab is not None:
            self._discard()  # a second peek replaces the first
        w = self.window
        self.origin = origin
        tab = Tab(w, url=uri)
        tab.page.set_vexpand(True)
        self.tab = tab
        self.panel.append(tab.page)
        self.update()
        self._enter()
        w.app.shield.when_ready(lambda: self.tab is tab and tab.view is None and self._load(tab, uri))

    def _load(self, tab, uri):
        tab.load(uri)
        w = self.window
        w.app.load_queue.shown(id(tab))  # it is in sight: it loads now
        if tab.view is not None:
            GLib.idle_add(lambda: (tab.view is not None and self.tab is tab and tab.view.grab_focus(), False)[1])

    def update(self):
        if self.tab is not None:
            url = self.tab.url or ""
            self.host.set_label(display(host_of(url)) or url)
            self.lock.set_from_icon_name("channel-insecure-symbolic")
            self.lock.set_visible(url.startswith(("http://", "https://")) and not self.tab.safe)

    def _enter(self):
        if motion.reduced():
            self.fade = 1.0
            self._bin.set_property("scale", 1.0)
            self.set_visible(True)
            return
        self.fade = 0.0
        self._bin.set_property("scale", 0.96)
        self.set_visible(True)
        motion.animate(self, motion.prop(self, "fade"), 1.0, "settle", start=0.0)
        motion.animate(self._bin, motion.prop(self._bin, "scale"), 1.0, "settle", start=0.96)

    def _discard(self):
        """Release the tab and destroy its view."""
        tab, self.tab, self.origin = self.tab, None, None
        if tab is None:
            return
        tab.release()
        tab.let_go()
        if tab.page.get_parent() is self.panel:
            self.panel.remove(tab.page)

    def close(self, animate=True):
        if self.tab is None:
            return
        self._discard()
        motion.cancel(self, "fade")
        motion.cancel(self._bin, "scale")
        self.set_visible(False)
        w = self.window
        if w.find_bar.get_visible():
            w.find(w.find_entry.get_text())  # the find bar goes on with the page under it
        if animate:
            active = self.window.active
            if active is not None and active.view is not None and not self.window.field.get_visible():
                active.view.grab_focus()

    def keep(self):
        """Move the same Tab, with its loaded view, into the column after the
        page it was peeked from. Returns it."""
        tab, origin = self.tab, self.origin
        if tab is None:
            return None
        self.tab = self.origin = None
        self.panel.remove(tab.page)
        motion.cancel(self, "fade")
        motion.cancel(self._bin, "scale")
        self.set_visible(False)
        w = self.window
        w.adopt_tab(tab, after=origin)
        w.app.load_queue.shown(id(tab))
        return tab

    def _on_pressed(self, gesture, _n, x, y):
        ok, rect = self.panel.compute_bounds(self)
        if ok and rect.contains_point(Graphene.Point().init(x, y)):
            return
        self.close()
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
