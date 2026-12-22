"""What's new, shown once after an update."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from . import __version__, plate  # noqa: E402

NEWS = {
    "0.2": [
        ("Bring your things over", "Bookmarks, history and open tabs from Brave, Chrome, Edge or Chromium: "
         "Settings, General."),
        ("Bookmarks", "Ctrl+Shift+D keeps a page. A folder named Home fills the new tab's grid."),
        ("Two pages side by side", "Drag a tab to the page's edge, or press Ctrl+Alt+N."),
        ("Ctrl+Tab", "Goes back to the last used tab. Hold it to see them all."),
        ("Links from other apps", "Open in a small window. Keep moves the page into Seek."),
        ("The address above the page", "If you'd like it there: Settings, Appearance."),
    ],
    "0.1": [
        ("Pages keep their icons", "Ad blocking no longer hides things that aren't ads."),
        ("Ads on YouTube", "Skipped, along with SoundCloud's."),
        ("Seek's own pages", "Settings, History and Downloads each have a page you can search."),
        ("Lighter", "Idle tabs sleep when memory runs short, and new filter lists cost the window nothing."),
    ],
}


def show(window):
    plate.load_css()
    box = plate.vbox("news", 16)
    box.append(plate.label("What's new in Seek", "plate-heading"))
    for title, text in NEWS.get(__version__, ()):
        item = plate.vbox(spacing=2)
        item.append(plate.label(title, "plate-title"))
        item.append(plate.label(text, "plate-detail", wrap=True))
        box.append(item)
    d = Adw.Dialog(title="What's new", content_width=420, child=box)
    ok = plate.pill("Continue", d.close, main=True)
    ok.set_halign(Gtk.Align.END)
    box.append(ok)
    d.set_default_widget(ok)
    if window.has_css_class("dark"):
        d.add_css_class("dark")
    d.present(window)
    return d


def due(settings):
    """Whether this is the first start since an update. Said once."""
    seen, settings_new = settings["seen_version"], settings.first_run
    if seen == __version__:
        return False
    settings["seen_version"] = __version__
    return not settings_new and __version__ in NEWS
