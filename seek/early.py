"""What Seek does first, before the rest of it is even imported.

GTK and libadwaita are set up straight away, and the icon theme starts
loading on a thread. A big theme (Papirus takes a quarter of a second) would
otherwise load in front of the first frame, at the window's first icon;
this way it loads while Python imports Seek and WebKit and the application
starts up. GtkIconTheme is thread-safe, and the window's own lookups wait
for this load rather than repeat it.

libadwaita is initialised before the theme is asked for because its
initialisation adds icons to the theme, which would throw away a theme
loaded before it.
"""

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk  # noqa: E402

_started = False


def start():
    global _started
    if _started:
        return
    _started = True
    if not Gtk.init_check():
        return  # no display: Gtk.Application reports it
    Adw.init()
    display = Gdk.Display.get_default()
    if display is None:
        return
    theme = Gtk.IconTheme.get_for_display(display)
    threading.Thread(target=theme.has_icon, args=("open-menu-symbolic",), daemon=True).start()
