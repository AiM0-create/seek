"""Ctrl+Tab: the tabs as cards, the last used first, for as long as Ctrl is
held. A quick press goes straight back to the tab before this one."""

import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import pictures  # noqa: E402

MOST = 10
ACROSS = 5
SHOW_MS = 150
CARD_W = 176
EDGE = 16  # a card's padding and border, both sides
ASK_MS = 40  # between two pictures asked for
STILL = 2  # px the pointer moves before it picks a card


def order(tabs, active):
    """The tab in front, the others by when they were left, then those never
    looked at, in the column's order."""
    seen = sorted((t for t in tabs if t is not active and t.left), key=lambda t: t.left, reverse=True)
    rest = [t for t in tabs if t is not active and not t.left]
    return ([active] if active in tabs else []) + seen + rest


class Switcher(Gtk.Box):
    def __init__(self, window):
        super().__init__(visible=False)
        self._window = weakref.ref(window)
        self.add_css_class("switcher")
        self.tabs, self.cards, self.at = [], [], 0
        self._timer = self._asking = None
        self.grid = Gtk.Grid(column_spacing=8, row_spacing=8, hexpand=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.grid.add_css_class("switcher-cards")
        self.append(self.grid)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self.stop())
        self.add_controller(click)

    @property
    def active(self):
        return bool(self.tabs)

    def step(self, by):
        if not self.tabs:
            w = self._window()
            tabs = order(w.tabs, w.active)[:MOST]
            if len(tabs) < 2:
                return
            self.tabs, self.at = tabs, by % len(tabs)
            self._timer = GLib.timeout_add(SHOW_MS, self._time_up)
            return
        self.at = (self.at + by) % len(self.tabs)
        if self.get_visible():
            self._mark()
        else:
            self._show()

    def take(self):
        """Ctrl let go: to the card chosen."""
        tab = self.tabs[self.at] if self.tabs else None
        self.stop()
        w = self._window()
        if tab is not None and tab in w.tabs:
            w.select(tab)

    def stop(self):
        for timer in (self._timer, self._asking):
            if timer is not None:
                GLib.source_remove(timer)
        self._timer = self._asking = None
        self.tabs, self.cards = [], []
        self.set_visible(False)
        while (child := self.grid.get_first_child()) is not None:
            self.grid.remove(child)

    def key(self, keyval, shift):
        """A key while Ctrl is held. True: it was the switcher's."""
        steps = {Gdk.KEY_Tab: -1 if shift else 1, Gdk.KEY_ISO_Left_Tab: -1, Gdk.KEY_Left: -1, Gdk.KEY_Right: 1,
                 Gdk.KEY_Up: -ACROSS, Gdk.KEY_Down: ACROSS}
        if keyval in steps:
            by = steps[keyval]
            if abs(by) == 1 or 0 <= self.at + by < len(self.tabs):
                self.step(by)
        elif keyval == Gdk.KEY_Escape:
            self.stop()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.take()
        elif keyval not in (Gdk.KEY_Control_L, Gdk.KEY_Control_R, Gdk.KEY_Shift_L, Gdk.KEY_Shift_R):
            self.stop()
            return False
        return True

    # -- the cards ------------------------------------------------------------------

    def _time_up(self):
        self._timer = None
        self._show()
        return False

    def _show(self):
        if self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None
        w = self._window()
        across = min(ACROSS, len(self.tabs))
        width = max(96, min(CARD_W, (w.get_width() - 48) // across - 8))
        for i, tab in enumerate(self.tabs):
            card = self._card(i, tab, width)
            self.cards.append(card)
            self.grid.attach(card, i % ACROSS, i // ACROSS, 1, 1)
        self._mark()
        self.set_visible(True)
        missing = [t for t in self.tabs if t.picture is None and t.view is not None]
        if missing:
            self._asking = GLib.timeout_add(ASK_MS, self._ask, missing)

    def _ask(self, missing):
        tab = missing.pop(0)
        pictures.take(tab, lambda: self._picture(tab))
        if missing:
            return True
        self._asking = None
        return False

    def _picture(self, tab):
        if tab in self.tabs and self.cards:
            self.cards[self.tabs.index(tab)].picture.set_paintable(tab.picture)

    def _card(self, i, tab, width):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        room = width - EDGE
        framed, picture = pictures.frame(room, round(room * pictures.SHAPE))
        picture.set_paintable(tab.picture)
        framed.add_css_class("switcher-picture")
        box.append(framed)
        name = Gtk.Box(spacing=6)
        icon = Gtk.Box(valign=Gtk.Align.CENTER)
        icon.set_size_request(16, 16)
        self._window().column.fill_icon(icon, tab)
        name.append(icon)
        title = Gtk.Label(label=tab.display_title, xalign=0, hexpand=True, max_width_chars=1)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        name.append(title)
        box.append(name)
        card = Gtk.Button(child=box, focusable=False, focus_on_click=False)
        card.add_css_class("switcher-card")
        card.picture = picture
        card.connect("clicked", lambda _b: (setattr(self, "at", i), self.take()))
        # The pointer picks a card once it has moved, not by lying there.
        motion, at = Gtk.EventControllerMotion(), []

        def moved(_c, x, y):
            if not at:
                at.extend((x, y))
            elif i != self.at and abs(x - at[0]) + abs(y - at[1]) > STILL:
                self.at = i
                self._mark()

        motion.connect("motion", moved)
        motion.connect("leave", lambda _c: at.clear())
        card.add_controller(motion)
        return card

    def _mark(self):
        for i, card in enumerate(self.cards):
            (card.add_css_class if i == self.at else card.remove_css_class)("on")
