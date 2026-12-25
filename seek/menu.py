"""A menu whose items are functions: the main one, a space's, a page's Clear."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402


class Menu(Gtk.Popover):
    def __init__(self):
        super().__init__()
        self.empty()

    def empty(self):
        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._box.add_css_class("menu-box")
        self.set_child(self._box)

    def item(self, label, fn, accel=""):
        row = Gtk.Box(spacing=16)
        row.append(Gtk.Label(label=label, xalign=0, hexpand=True))
        if accel:
            a = Gtk.Label(label=accel, xalign=1)
            a.add_css_class("dim")
            row.append(a)
        b = Gtk.Button(child=row)
        b.add_css_class("flat")
        b.add_css_class("menu-item")
        b.connect("clicked", lambda _b: (self.popdown(), fn()))
        self._box.append(b)

    def line(self):
        self._box.append(Gtk.Separator())
