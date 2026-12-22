"""Two tabs side by side in the card, with a divider between them."""

import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Graphene, Gtk  # noqa: E402

GUTTER = 7
LEAST = 250     # a page's width; with no room for two, only the one in use shows
CATCH = 15      # the divider snaps to even this close to it
LET_GO = 20     # and stays there until it's this far


def snap(pos, middle, held):
    """(where the divider goes, whether it's held at the middle)."""
    held = abs(pos - middle) <= (LET_GO if held else CATCH)
    return (middle if held else pos), held


def widths(width, ratio):
    """The two pages' widths, or None when there isn't room for both."""
    room = width - GUTTER
    if room < 2 * LEAST:
        return None
    first = max(LEAST, min(room - LEAST, round(room * ratio)))
    return first, room - first


class Pair(Gtk.Widget):
    __gtype_name__ = "SeekPair"

    def __init__(self, window, tabs, ratio=0.5):
        super().__init__(hexpand=True, vexpand=True)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self._window = weakref.ref(window)
        self.tabs = tuple(tabs)
        self.ratio = min(0.9, max(0.1, ratio))
        self.solo = None  # the tab that has it all: its page is in full screen
        self._held = self.ratio == 0.5
        self.divider = Gtk.Box()
        self.divider.add_css_class("split-divider")
        self.divider.set_cursor(Gdk.Cursor.new_from_name("col-resize", None))
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._begin)
        drag.connect("drag-update", self._update)
        drag.connect("drag-end", lambda *_: self._window().app.save_soon())
        self.divider.add_controller(drag)
        for w in (self.tabs[0].page, self.divider, self.tabs[1].page):
            w.set_parent(self)
        # A press in a page makes it the one in use. Only watched.
        press = Gtk.GestureClick(button=0)
        press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", self._pressed)
        self.add_controller(press)

    def other(self, tab):
        return self.tabs[1] if tab is self.tabs[0] else self.tabs[0]

    def take_apart(self):
        for w in (self.tabs[0].page, self.divider, self.tabs[1].page):
            if w.get_parent() is self:
                w.unparent()

    def _alone(self):
        """The one tab to show, or None for both."""
        if self.solo is not None:
            return self.solo
        if widths(self.get_width(), self.ratio) is None:
            active = self._window().active
            return active if active in self.tabs else self.tabs[0]
        return None

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 0, 0, -1, -1
        sizes = [t.page.measure(orientation, -1) for t in self.tabs]
        return max(s[0] for s in sizes), max(s[1] for s in sizes), -1, -1

    def do_size_allocate(self, width, height, baseline):
        alone = self._alone()
        both = widths(width, self.ratio)
        self.divider.set_child_visible(alone is None)
        x = 0
        for i, tab in enumerate(self.tabs):
            page = tab.page
            if page.get_parent() is not self:
                continue
            page.set_child_visible(alone is None or alone is tab)
            if alone is not None:
                if alone is tab:
                    self._put(page, 0, width, height)
                continue
            self._put(page, x, both[i], height)
            x += both[i]
            if i == 0:
                self._put(self.divider, x, GUTTER, height)
                x += GUTTER

    @staticmethod
    def _put(widget, x, width, height):
        rect = Gdk.Rectangle()
        rect.x, rect.y = x, 0
        rect.width = max(width, widget.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        rect.height = max(height, widget.measure(Gtk.Orientation.VERTICAL, rect.width)[0])
        widget.size_allocate(rect, -1)

    # -- the divider -----------------------------------------------------------------

    def _x(self, x):
        ok, p = self.divider.compute_point(self, Graphene.Point().init(x, 0))
        return p.x if ok else x

    def _begin(self, _gesture, x, _y):
        both = widths(self.get_width(), self.ratio)
        self._from = (both[0], self._x(x)) if both else None

    def _update(self, gesture, dx, _dy):
        ok, sx, _sy = gesture.get_start_point()
        if ok and self._from is not None:
            start, at = self._from
            self.move_to(start + self._x(sx + dx) - at)

    def move_to(self, first):
        """The first page `first` wide, or even when that is close."""
        room = self.get_width() - GUTTER
        if room < 2 * LEAST:
            return
        pos, self._held = snap(first, room / 2, self._held)
        self.ratio = 0.5 if self._held else max(LEAST, min(room - LEAST, pos)) / room
        self.queue_allocate()

    def _pressed(self, _gesture, _n, x, _y):
        both = widths(self.get_width(), self.ratio)
        w = self._window()
        if self._alone() is not None or both is None or w is None:
            return
        tab = self.tabs[0] if x < both[0] else self.tabs[1] if x >= both[0] + GUTTER else None
        if tab is not None and tab is not w.active:
            w.select(tab)
