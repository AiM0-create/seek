"""Seek's own pages, at seek:// addresses: history and downloads here, the
others in files of their own. Widgets in a tab, with no web view behind them. No website can open one."""

import os
import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import downloads as D  # noqa: E402
from . import plate  # noqa: E402
from .history import day_name  # noqa: E402
from .web import bare, pin_letter  # noqa: E402

SCHEME = "seek://"
NAMES = {
    "settings": ("Settings", "preferences-system-symbolic"),
    "history": ("History", "document-open-recent-symbolic"),
    "downloads": ("Downloads", "folder-download-symbolic"),
    "bookmarks": ("Bookmarks", "user-bookmarks-symbolic"),
    "passwords": ("Passwords", "dialog-password-symbolic"),
    "spaces": ("Spaces", "view-grid-symbolic"),
    "import": ("Bring Things Over", "document-send-symbolic"),
    "closed": ("Closed Tabs", "user-trash-symbolic"),
    "welcome": ("Welcome", "starred-symbolic"),
}
AT_ONCE = 150  # history rows, before "Show more"


def kind_of(url):
    """settings, history, downloads and so on; "" for a seek:// address that is none
    of them; None for any other address."""
    if not (url or "").lower().startswith(SCHEME):
        return None
    name = url[len(SCHEME):].strip("/").split("/", 1)[0].split("?", 1)[0].lower()
    return name if name in NAMES else ""


def title_of(url):
    kind = kind_of(url)
    return NAMES[kind][0] if kind else "Nothing here"


def icon_of(url):
    kind = kind_of(url)
    return NAMES[kind][1] if kind else None


def make(tab):
    kind = kind_of(tab.url)
    if kind == "settings":
        from .settings_page import SettingsPage
        return SettingsPage(tab)
    if kind == "bookmarks":
        from .bookmarks_page import BookmarksPage
        return BookmarksPage(tab)
    if kind == "passwords":
        from .passwords_page import PasswordsPage
        return PasswordsPage(tab)
    if kind == "spaces":
        from .spaces_page import SpacesPage
        return SpacesPage(tab)
    if kind == "import":
        from .import_page import ImportPage
        return ImportPage(tab)
    if kind == "welcome":
        from .welcome import WelcomePage
        return WelcomePage(tab)
    return {"history": HistoryPage, "downloads": DownloadsPage, "closed": ClosedPage}.get(kind, NothingPage)(tab)


class NothingPage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        names = ", ".join(SCHEME + n for n in NAMES if n != "welcome")
        self.append(plate.label(f"Seek has no page here. It has {names}.", "plate-nothing", halign=Gtk.Align.CENTER))


class Listed(plate.Page):
    """A heading with something at its end, a search field, and groups."""

    def __init__(self, tab, title, hint, *ends):
        super().__init__(tab)
        self.body = plate.vbox("plate-column", 18)
        head = Gtk.Box(spacing=8)
        head.append(plate.label(title, "plate-heading", hexpand=True))
        for e in ends:
            head.append(e)
        self.body.append(head)
        self.find = plate.hunt(hint, lambda _t: self.fill())
        self.body.append(self.find)
        self.groups = plate.vbox(spacing=18)
        self.body.append(self.groups)
        self.scroller = self.column(self.body)
        self.append(self.scroller)
        self.connect("map", lambda *_: self.fill())

    def empty(self):
        while (child := self.groups.get_first_child()) is not None:
            self.groups.remove(child)

    def group(self, name, *ends):
        box = plate.vbox(spacing=6)
        head = Gtk.Box()
        head.append(plate.label(name, "plate-group", hexpand=True))
        for e in ends:
            head.append(e)
        card = plate.vbox("plate-card")
        card.set_overflow(Gtk.Overflow.HIDDEN)
        box.append(head)
        box.append(card)
        self.groups.append(box)
        return card

    def nothing(self, text):
        self.groups.append(plate.label(text, "plate-nothing", halign=Gtk.Align.CENTER))


class HistoryPage(Listed):
    def __init__(self, tab):
        menu = Gtk.MenuButton(label="Clear…", valign=Gtk.Align.CENTER)
        menu.set_always_show_arrow(False)
        pop = Gtk.Popover()
        box = plate.vbox("menu-box", 2)
        for text, since in (("The last hour", lambda: time.time() - 3600), ("Today", _midnight), ("Everything…", None)):
            b = Gtk.Button()
            b.set_child(Gtk.Label(label=text, xalign=0))
            b.add_css_class("flat")
            b.add_css_class("menu-item")
            b.connect("clicked", lambda _b, s=since: (pop.popdown(), self.clear(s)))
            box.append(b)
        pop.set_child(box)
        menu.set_popover(pop)
        self.limit = AT_ONCE
        self._typed = ""
        super().__init__(tab, "History", "Search your history", menu)
        menu.get_first_child().add_css_class("plate-pill")

    def clear(self, since):
        def go():
            self.tab.profile.history.clear(since() if since else None)
            self.fill()

        if since is None:
            plate.ask(self.window, "Clear all history?", "Every page you've visited is forgotten, and the address "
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
        letter = Gtk.Label(label=pin_letter(url, title) or "·")
        letter.add_css_class("plate-letter")
        holder.append(letter)
        when = plate.label(time.strftime("%H:%M", time.localtime(last)), "plate-time")
        content = plate.line(title or bare(url), bare(url), (when,), holder)
        content.detail.set_wrap(False)
        content.detail.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        open_it = Gtk.Button(child=content, hexpand=True)
        open_it.add_css_class("plate-row")
        open_it.connect("clicked", lambda _b: self.window.open_tab(url, after=self.tab))
        aside = Gtk.GestureClick(button=2)
        aside.connect("released", lambda *_: self.window.open_tab(url, after=self.tab, select=False))
        open_it.add_controller(aside)
        row = Gtk.Box()
        row.url = url
        row.append(open_it)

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


def _midnight():
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


class ClosedPage(Listed):
    """The tabs that closed themselves (Settings, Tabs)."""

    def __init__(self, tab):
        super().__init__(tab, "Closed Tabs", "Search the tabs Seek closed", plate.pill("Clear…", self._clear))

    def _clear(self):
        plate.ask(self.window, "Forget these tabs?", "This can't be undone.", "Clear",
                  lambda: (self.app.archive.clear(), self.fill()))

    def fill(self):
        words = self.find.get_text().lower().split()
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
            content = plate.line(title or bare(url), bare(url), (
                plate.label(time.strftime("%H:%M", time.localtime(when)), "plate-time"),))
            content.detail.set_wrap(False)
            content.detail.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            b = Gtk.Button(child=content, hexpand=True, tooltip_text="Open it again")
            b.add_css_class("plate-row")
            b.connect("clicked", lambda _b, r=item: self._again(r))
            card.append(b)

    def _again(self, item):
        self.app.archive.remove(item)
        self.window.open_tab(item[0], after=self.tab)


class DownloadsPage(Listed):
    def __init__(self, tab):
        self.rows = []  # [(item, row, progress bar)]
        self._shown = None
        self._timer = None
        self.clear = plate.pill("Clear List", lambda: self.app.downloads.forget_all())
        folder = plate.pill("Open Folder", self._open_folder)
        super().__init__(tab, "Downloads", "Search your downloads", self.clear, folder)
        self.app.downloads.watchers.append(self.fill)
        self.connect("unmap", lambda *_: self._stop())

    def gone(self):
        self._stop()
        if self.fill in self.app.downloads.watchers:
            self.app.downloads.watchers.remove(self.fill)
        super().gone()

    def _stop(self):
        if self._timer is not None:
            GLib.source_remove(self._timer)
            self._timer = None

    def fill(self):
        if not self.get_mapped():
            return
        words = self.find.get_text().lower().split()
        items = [i for i in self.app.downloads.items if all(w in f"{i.name} {i.url}".lower() for w in words)]
        if self.tab.profile.private is False:
            items = [i for i in items if not i.private]
        shown = [(i, i.state) for i in items]
        if shown != self._shown:
            self._shown = shown
            self._build(items, bool(words))
        self._refresh()
        if self._timer is None and any(i.state == D.UNDERWAY for i in items):
            self._timer = GLib.timeout_add(500, self._tick)

    def _tick(self):
        self._refresh()
        if any(i.state == D.UNDERWAY for i, *_ in self.rows):
            return True
        self._timer = None
        return False

    def _refresh(self):
        for item, row, bar in self.rows:
            where = "" if item.state == D.UNDERWAY else f" · {bare(item.url).split('/', 1)[0]}"
            row.detail.set_label(item.status() + where)
            row.detail.set_visible(True)
            if bar is not None:
                if item.fraction is None:
                    bar.pulse()
                else:
                    bar.set_fraction(item.fraction)

    def _build(self, items, searching):
        self.empty()
        self.rows = []
        now = [i for i in items if i.state == D.UNDERWAY]
        before = [i for i in items if i.state != D.UNDERWAY]
        self.clear.set_sensitive(bool(before))
        if not items:
            self.nothing("Nothing matches" if searching else "Files you download are listed here")
        for name, some in (("Current downloads", now), ("Completed", before)):
            if some:
                card = self.group(name)
                for item in some:
                    card.append(self._row(item))

    def _row(self, item):
        d = self.app.downloads
        kind, _sure = Gio.content_type_guess(item.name, None)
        icon = Gtk.Image(gicon=Gio.content_type_get_icon(kind), pixel_size=28)
        there = item.state == D.DONE and os.path.exists(item.path)
        if item.state == D.UNDERWAY:
            ends = (plate.pill("Stop", lambda: d.stop(item)),)
        elif there:
            ends = (plate.pill("Open", lambda: self._launch(item, False)),
                    plate.door("folder-symbolic", "Show in its folder", lambda: self._launch(item, True)))
        else:
            ends = (plate.pill("Download Again" if item.state == D.DONE else "Retry", lambda: d.retry(item)),)
        if item.state != D.UNDERWAY:
            ends += (plate.door("window-close-symbolic", "Remove from this list", lambda: d.forget(item)),)
        row = plate.line(item.name, item.status(), ends, icon)
        bar = None
        if item.state == D.UNDERWAY:
            bar = Gtk.ProgressBar(margin_top=5)
            row.title.get_parent().append(bar)
        elif there:
            drag = Gtk.DragSource(actions=Gdk.DragAction.COPY)
            files = Gdk.FileList.new_from_list([Gio.File.new_for_path(item.path)])
            value = GObject.Value(Gdk.FileList, files)
            drag.set_content(Gdk.ContentProvider.new_for_value(value))
            row.add_controller(drag)
        self.rows.append((item, row, bar))
        return row

    def _launch(self, item, folder):
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(item.path))
        window = self.window

        def done(l, res):
            try:
                (l.open_containing_folder_finish if folder else l.launch_finish)(res)
            except GLib.Error:
                window.toast("Couldn't open the folder" if folder else f"No app opens {item.name}")

        (launcher.open_containing_folder if folder else launcher.launch)(window, None, done)

    def _open_folder(self):
        folder = self.app.downloads.folder()
        Gtk.FileLauncher.new(Gio.File.new_for_path(str(folder))).launch(self.window, None, None)
