"""What a window does with the page in front: reading mode, bookmarks, boards,
the panel for questions, zoom, printing. A part of BrowserWindow (window.py)."""

import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, Gtk, WebKit  # noqa: E402

from . import storage  # noqa: E402
from .address import clean  # noqa: E402
from .web import HERE, host_of  # noqa: E402


class PageActions:
    # -- page actions ---------------------------------------------------------------

    def toggle_reader(self, tab=None):
        tab = tab or self.page_tab()
        if not tab or not tab.view:
            return
        if tab.reading:
            tab.reading = False
            tab.view.reload()
            return

        def done(val):
            if val is not None and val.to_boolean():
                tab.reading = True
                self.app.dusk.let_go(tab)  # the reader has a dark look of its own
            else:
                self.toast("Couldn't find an article on this page")

        tab.run((HERE / "reader.js").read_text(), done)

    def start_hiding(self, tab=None):
        tab = tab or self.page_tab()
        if tab and tab.view:
            self.app.picking = tab
            tab.run("__seek.picker()")
            tab.view.grab_focus()

    def bookmark(self, tab=None):
        """Keep the page in the bookmarks, and show its card (marks.py)."""
        tab = tab or self.page_tab()
        if tab is None or not tab.url.startswith(("http://", "https://", "file://")):
            return
        from .marks import save_card
        self.close_site_card()
        if self._mark_card is not None:
            self._mark_card.popdown()  # the keys again: the card goes
            return None
        self._mark_card = card = save_card(self, tab)
        if card is not None:
            card.connect("closed", lambda _p: setattr(self, "_mark_card", None))
        return card

    def save_to_board(self, tab=None, picture="", link=""):
        """The page, or a picture or link of it, on a board (pin.py)."""
        tab = tab or self.page_tab()
        if tab is None:
            return None
        from .pin import save_card
        self.close_site_card()
        return save_card(self, tab, picture, link)

    def bookmark_all(self):
        from .marks import save_tabs
        return save_tabs(self)

    def show_marks(self, on):
        """The bookmarks bar above the page, made the first time it's on."""
        if on and self.marks_bar is None:
            from .marks import MarksBar
            self.marks_bar = MarksBar(self)
            self.bar.get_parent().insert_child_after(self.marks_bar, self.bar)
        if self.marks_bar is not None:
            self.marks_bar.set_visible(bool(on))
            self.marks_bar.follow(self.profile.bookmarks if on else None)

    def show_aside(self, on=None):
        """The panel that asks a model about the page: shown, put away, or the other of the two."""
        shown = self.aside is not None and self.aside.get_visible()
        if (on := not shown if on is None else on) == shown:
            return
        if on:
            if self.aside is None:
                from .aside import Aside
                self.aside = Aside(self)
                self.beside.append(self.aside)
            self.aside.set_visible(True)
            self.aside.focus()
        else:
            self.aside.set_visible(False)
            tab = self.page_tab()
            if tab is not None and tab.view is not None:
                tab.view.grab_focus()

    def copy_url(self, tab=None):
        tab = tab or self.page_tab()
        if tab and tab.url:
            self.get_display().get_clipboard().set(tab.url)
            self.toast("Address copied")

    def copy_clean(self, url=None):
        """The address without what only tells the site who shared it."""
        tab = self.page_tab()
        url = url or (tab.url if tab is not None else "")
        if url:
            self.get_display().get_clipboard().set(clean(url))
            self.toast("Clean link copied")

    def zoom(self, step, tab=None):
        """Zoom the page in or out by `step`, or back to 100% for 0. The
        site keeps it: its pages open at it (zoom.json)."""
        tab = tab or self.page_tab()
        v = tab and tab.view
        if not v:
            return
        z = 1.0 if step == 0 else storage.ZoomStore.clamp(v.get_zoom_level() + step)
        v.set_zoom_level(z)
        self.profile.zoom.set(host_of(v.get_uri() or tab.url), z)
        self.toast(f"{int(round(z * 100))}%")

    def print_page(self, tab=None):
        """The page's print dialog (WebKit's, over this window)."""
        tab = tab or self.page_tab()
        if tab is None or tab.view is None:
            return
        WebKit.PrintOperation.new(tab.view).run_dialog(self)

    def save_page(self, tab=None):
        """The page as one file that opens again in Seek, without its SVG pictures: WebKit takes those for frames."""
        tab = tab or self.page_tab()
        if tab is None or tab.view is None:
            return
        view = tab.view
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", tab.title or "").strip(" .")[:80] or "page"

        def saved(v, result):
            try:
                self.toast("The page is saved" if v.save_to_file_finish(result) else "The page couldn't be saved")
            except GLib.Error as e:
                self.toast(f"The page couldn't be saved: {e.message}")

        def chosen(dialog, result):
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                return  # put away
            view.save_to_file(file, WebKit.SaveMode.MHTML, None, saved)

        Gtk.FileDialog(title="Save page", initial_name=f"{name}.mhtml").save(self, None, chosen)
