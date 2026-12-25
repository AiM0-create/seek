"""seek://history, and seek://closed: the pages you visited, and the tabs that
closed themselves."""

import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import plate  # noqa: E402
from .history import day_name  # noqa: E402
from .menu import Menu  # noqa: E402

AT_ONCE = 150  # rows, before "Show more"


class HistoryPage(plate.Listed):
    def __init__(self, tab):
        clear = Menu()
        for text, since in (("The last hour", lambda: time.time() - 3600), ("Today", _midnight), ("Everything…", None)):
            clear.item(text, lambda s=since: self.clear(s))
        menu = Gtk.MenuButton(label="Clear…", valign=Gtk.Align.CENTER, always_show_arrow=False, popover=clear)
        self.limit = AT_ONCE
        self._typed = ""
        super().__init__(tab, "History", "Search your history", menu)
        menu.get_first_child().add_css_class("plate-pill")

    def clear(self, since):
        def go():
            self.tab.profile.history.clear(since() if since else None)
            self.fill()

        if since is None:
            plate.sure(self.window, "Clear all history?", "Every page you've visited is forgotten, and the address "
                      "field stops suggesting them. This can't be undone.", "Clear", go)
        else:
            go()

    def fill(self):
        text = self.find.get_text().strip()
        if text != self._typed:
            self._typed, self.limit = text, AT_ONCE
        entries = self.tab.profile.history.entries(text, self.limit + 1)
        self.empty()
        if not entries:
            self.nothing("Nothing matches" if text else "Pages you visit are listed here")
            return
        icons = self._icons()
        day, card, urls = None, None, None
        for url, title, last in entries[:self.limit]:
            name = day_name(last)
            if name != day:
                day, urls = name, []
                forget = plate.door("user-trash-symbolic", f"Forget these pages ({name})",
                                    lambda u=urls: self.forget(u))
                card = self.group(name, forget)
            urls.append(url)
            card.append(self._row(url, title, last, urls, icons))
        if len(entries) > self.limit:
            more = plate.pill("Show more", self._more)
            more.set_halign(Gtk.Align.CENTER)
            self.groups.append(more)

    def _more(self):
        self.limit += AT_ONCE * 2
        self.fill()

    def forget(self, urls):
        self.tab.profile.history.delete(list(urls))
        self.fill()

    def _icons(self):
        """The site icons kept on this computer. Nothing is fetched."""
        try:
            return self.tab.profile.session.get_website_data_manager().get_favicon_database()
        except (AttributeError, GLib.Error):
            return None

    def _row(self, url, title, last, urls, icons):
        holder = Gtk.Box(valign=Gtk.Align.CENTER)
        letter = plate.letter(url, title)
        holder.append(letter)
        row = Gtk.Box()
        row.url = url
        row.append(self.link(url, title, (_clock(last),), holder))

        def remove():
            self.tab.profile.history.delete([url])
            urls.remove(url)
            if urls:
                row.get_parent().remove(row)
            else:
                self.fill()

        x = plate.door("window-close-symbolic", "Forget this page", remove)
        x.set_margin_end(8)
        row.append(x)
        if icons is not None and url.startswith("http"):
            def got(db, res):
                try:
                    texture = db.get_favicon_finish(res)
                except GLib.Error:
                    return
                if texture is not None and letter.get_parent() is holder:
                    holder.remove(letter)
                    holder.append(Gtk.Image(paintable=texture, pixel_size=18))

            icons.get_favicon(url, None, got)
        return row


def _clock(when):
    return plate.label(time.strftime("%H:%M", time.localtime(when)), "plate-time")


def _midnight():
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


class ClosedPage(plate.Listed):
    """The tabs that closed themselves (Settings, Tabs)."""

    def __init__(self, tab):
        super().__init__(tab, "Closed Tabs", "Search the tabs Seek closed", plate.pill("Clear…", self._clear))

    def _clear(self):
        plate.sure(self.window, "Forget these tabs?", "This can't be undone.", "Clear",
                  lambda: (self.app.archive.clear(), self.fill()))

    def fill(self):
        words = self.words()
        self.empty()
        found = [r for r in self.app.archive.items if all(w in f"{r[1]} {r[0]}".lower() for w in words)]
        if not found:
            self.nothing("Nothing matches" if words else
                         "Tabs that close themselves are kept here for 30 days. Settings, Tabs, says when they do.")
        day = card = None
        for item in found:
            url, title, when = item
            if day_name(when) != day:
                day = day_name(when)
                card = self.group(day)
            card.append(self.link(url, title, (_clock(when),), fn=lambda r=item: self._again(r), tooltip_text="Open it again"))

    def _again(self, item):
        self.app.archive.remove(item)
        self.window.open_tab(item[0], after=self.tab)
