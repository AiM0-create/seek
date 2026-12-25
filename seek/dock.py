"""Ubuntu's dock, and Dash to Dock: where it is and how high, when it hides
and comes out over the windows. Tabs on the same edge step clear of it."""

import os

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, Gtk  # noqa: E402

SCHEMA = "org.gnome.shell.extensions.dash-to-dock"
SHELL = "org.gnome.shell"
ROUND = 28  # what is round its icons, and a little room
_kept = {}


def _settings(schema):
    if schema not in _kept:
        source = Gio.SettingsSchemaSource.get_default()
        _kept[schema] = Gio.Settings.new(schema) if source is not None and source.lookup(schema, True) else None
    return _kept[schema]


def _running():
    shell = _settings(SHELL)
    if shell is None:
        return False
    on, off = (" ".join(shell.get_strv(k)) for k in ("enabled-extensions", "disabled-extensions"))
    ours = "ubuntu" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    return "dash-to-dock@" in on or "ubuntu-dock@" in on or (ours and "ubuntu-dock@" not in off)


def reach(side):
    """How far a hiding dock comes in over a window from `side`; 0: none does."""
    s = _settings(SCHEMA)
    if s is None or s.get_boolean("dock-fixed") or s.get_string("dock-position").lower() != side or not _running():
        return 0
    return s.get_int("dash-max-icon-size") + ROUND


class Lift:
    """Moves a widget in from its edge, over the page: nothing is laid out anew."""

    def __init__(self, widget):
        self.widget, self.by, self._css = widget, 0, None

    def to(self, side, by):
        if by == self.by:
            return
        self.by = by
        if by:
            if self._css is None:
                self._css = Gtk.CssProvider()
                Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self._css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2)
            x, y = {"left": (by, 0), "right": (-by, 0), "top": (0, by), "bottom": (0, -by)}[side]
            self._css.load_from_string(f".column.lifted {{ transform: translate({x}px, {y}px); }}")
            self.widget.add_css_class("lifted")
        else:
            self.widget.remove_css_class("lifted")
