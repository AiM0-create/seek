"""The little window: a link from another app, in a window of its own. Keep
moves its page, as it is, into the main window."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import dots  # noqa: E402
from .window import BrowserWindow  # noqa: E402

SIZE = (900, 640)
LEAST = (420, 320)


class LittleWindow(BrowserWindow):
    """A browser window with one tab, no column, and the bar above the page.
    What would be another tab opens in the main window."""

    little = True

    def __init__(self, app, url):
        mains = app.main_windows()  # signed in as the space last used
        super().__init__(app, mains[-1].profile if mains else app.profile_named(app.spaces.list[0].profile))
        self.add_css_class("little")
        self.set_size_request(*LEAST)
        size = app.settings["little_size"]
        good = isinstance(size, list) and len(size) == 2 and all(type(n) is int and 0 < n < 10000 for n in size)
        self.set_default_size(*(size if good else SIZE))
        keep = Gtk.Button(label="Keep in Seek", valign=Gtk.Align.CENTER,
                          tooltip_text="Move this page to the main window (Ctrl+Enter)")
        keep.add_css_class("keep")
        keep.connect("clicked", lambda _b: self.keep())
        self.bar.row.append(keep)
        controls = Gtk.WindowControls(side=Gtk.PackType.END, valign=Gtk.Align.CENTER)
        self.bar.row.append(controls)
        dots.watch(controls, self.bar)
        BrowserWindow.fold(self, True)
        self.bar.tabs.set_visible(False)  # it has none
        BrowserWindow.open_tab(self, url)

    def keep(self):
        tab = self.active
        if tab is None:
            return
        self.peek_panel.close(animate=False)
        main = self.app.main_window(self.profile)
        self.take_out(tab)  # empty now, it closes
        main.adopt_tab(tab)
        main.present()

    # -- what it does its own way -----------------------------------------------------

    def fold(self, folded):
        BrowserWindow.fold(self, True)

    def show_bar(self):
        self.bar.set_visible(True)  # its address is all that says where it is

    def _on_root_motion(self, *_):
        pass  # no column to bring out

    def open_tab(self, url, select=True, **how):
        main = self.app.main_window(self.profile)
        how.pop("after", None)
        tab = main.open_tab(url, select=select, **how)
        if select:
            main.present()
        return tab

    def open_page(self, page):
        main = self.app.main_window(self.profile)
        tab = main.open_page(page)
        main.present()
        return tab

    def toggle_pin(self, _tab):
        self.toast("Keep the page first: pins live in the main window")

    def drop_space(self, space):
        if self.app.spaces.using(self.profile.key) == [space]:
            self.close()

    def _emptied(self):
        GLib.idle_add(lambda: self.close() and False)

    def _on_key(self, ctrl, keyval, code, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gtk.accelerator_get_default_mod_mask() == \
                Gdk.ModifierType.CONTROL_MASK and not self.field.get_visible():
            self.keep()
            return True
        return BrowserWindow._on_key(self, ctrl, keyval, code, state)

    def _on_close_request(self, *args):
        width, height = self.get_width(), self.get_height()
        if width >= LEAST[0] and height >= LEAST[1] and not self.is_maximized() and not self.is_fullscreen():
            self.app.settings["little_size"] = [width, height]
        return BrowserWindow._on_close_request(self, *args)
