"""seek://bookmarks: every folder and what is in it, found by a word, and
changed in place."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk, Pango  # noqa: E402

from . import address, plate  # noqa: E402
from .bookmarks import HOME, from_html, is_folder  # noqa: E402
from .pages import Listed  # noqa: E402
from .web import bare, pin_letter  # noqa: E402

FILE_MOST = 64 << 20
LISTED = 500  # rows at once; the search finds the rest


class BookmarksPage(Listed):
    def __init__(self, tab):
        ends = (plate.pill("New Folder", self._new_folder), plate.pill("Import…", lambda: choose_file(self)),
                plate.pill("Export…", self._export))
        super().__init__(tab, "Bookmarks", "Search your bookmarks", *ends)
        self.app.bookmarks.watchers.append(self._changed)

    def gone(self):
        if self._changed in self.app.bookmarks.watchers:
            self.app.bookmarks.watchers.remove(self._changed)
        super().gone()

    def _changed(self):
        if self.get_mapped():
            self.fill()

    def fill(self):
        at = self.scroller.get_vadjustment().get_value()
        marks = self.app.bookmarks
        words = self.find.get_text().lower().split()
        self.empty()
        left = LISTED
        groups = [(None, (), marks.tree)] + [(f, path, f["children"]) for f, path in marks.folders()]
        any_shown = False
        for f, path, nodes in groups:
            items = [n for n in nodes if not is_folder(n) and all(w in f"{n['title']} {n['url']}".lower() for w in words)]
            if not items and (words or f is None):
                continue
            any_shown = True
            ends = () if f is None else (
                self._edit(f), plate.door("user-trash-symbolic", "Delete this folder", lambda f=f: self._delete_folder(f)))
            card = self.group(" › ".join((*path, f["title"])) if f else "Not in a folder", *ends)
            for n in items[:left]:
                card.append(self._row(n))
            left -= len(items[:left])
            if not items:
                card.append(plate.line("Empty", "Fills the grid under a new tab's field" if f["title"] == HOME else ""))
            if left <= 0:
                self.groups.append(plate.label("Search to find the rest", "plate-nothing", halign=Gtk.Align.CENTER))
                break
        if not any_shown:
            self.nothing("Nothing matches" if words else
                         "Ctrl+Shift+D keeps the page you're on here. A folder named Home fills the new tab's grid.")
        GLib.idle_add(lambda: self.scroller.get_vadjustment().set_value(at) and False)

    def _row(self, n):
        letter = Gtk.Label(label=pin_letter(n["url"], n["title"]) or "·", valign=Gtk.Align.CENTER)
        letter.add_css_class("plate-letter")
        content = plate.line(n["title"] or bare(n["url"]), bare(n["url"]), (), letter)
        content.detail.set_wrap(False)
        content.detail.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        open_it = Gtk.Button(child=content, hexpand=True)
        open_it.add_css_class("plate-row")
        open_it.connect("clicked", lambda _b: self.window.open_tab(n["url"], after=self.tab))
        aside = Gtk.GestureClick(button=2)
        aside.connect("released", lambda *_: self.window.open_tab(n["url"], after=self.tab, select=False))
        open_it.add_controller(aside)
        row = Gtk.Box()
        row.node = n
        row.append(open_it)
        row.append(self._edit(n))
        x = plate.door("window-close-symbolic", "Delete", lambda: self.app.bookmarks.remove(n))
        x.set_margin_end(8)
        row.append(x)
        return row

    # -- changing ------------------------------------------------------------------

    def _edit(self, node):
        b = Gtk.MenuButton(icon_name="document-edit-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Edit")
        b.get_first_child().add_css_class("plate-door")
        pop = Gtk.Popover()
        b.set_popover(pop)
        b.set_create_popup_func(lambda _b: self._fill_edit(pop, node))
        return b

    def _fill_edit(self, pop, node):
        marks = self.app.bookmarks
        box = plate.vbox("plate-edit", 8)
        title = Gtk.Entry(text=node["title"], placeholder_text="Name", width_chars=34)
        box.append(title)
        url = None
        if not is_folder(node):
            url = Gtk.Entry(text=node["url"], placeholder_text="Address")
            box.append(url)
        places = [(None, "Not in a folder")] + [
            (f, " › ".join((*path, f["title"]))) for f, path in marks.folders() if f is not node]
        now = next((f for f, _p in marks.folders() if any(n is node for n in f["children"])), None)
        where = Gtk.DropDown.new_from_strings([t for _f, t in places])
        where.set_selected(next(i for i, (f, _t) in enumerate(places) if f is now))
        box.append(where)

        def save(*_):
            new = None
            if url is not None:
                new = address.parse(url.get_text())
                if new is None or not new.startswith(("http://", "https://", "file://")):
                    url.add_css_class("error")
                    return
            pop.popdown()
            into = places[where.get_selected()][0]
            if into is not now and not marks.move(node, into):
                self.window.toast("A folder can't go inside itself")
            marks.rename(node, title.get_text().strip(), new)

        for e in (title, url):
            if e is not None:
                e.connect("activate", save)
        done = plate.pill("Save", save, main=True)
        done.set_halign(Gtk.Align.END)
        box.append(done)
        pop.set_child(box)

    def _new_folder(self):
        names = {n["title"] for n in self.app.bookmarks.tree if is_folder(n)}
        name = HOME if HOME not in names else "New Folder"
        self.app.bookmarks.add_folder(name)

    def _delete_folder(self, f):
        n = sum(1 for x, *_ in self.app.bookmarks.walk(f["children"]) if not is_folder(x))
        if not n:
            self.app.bookmarks.remove(f)
            return
        plate.ask(self.window, f"Delete “{f['title']}”?", f"The {n} bookmark{'s' if n > 1 else ''} in it go too. "
                  "This can't be undone.", "Delete", lambda: self.app.bookmarks.remove(f))

    def _export(self):
        text = self.app.bookmarks.to_html()

        def chosen(d, res):
            try:
                file = d.save_finish(res)
            except GLib.Error:
                return
            try:
                file.replace_contents(text.encode(), None, False, Gio.FileCreateFlags.REPLACE_DESTINATION, None)
                self.window.toast(f"Saved {file.get_basename()}")
            except GLib.Error as e:
                self.window.toast(f"Couldn't save it: {e.message}")

        Gtk.FileDialog(title="Export bookmarks", initial_name="bookmarks.html").save(self.window, None, chosen)


def bring_html(app, text):
    """-> (new, already here)."""
    return app.bookmarks.merge(from_html(text), "file")


def choose_file(page, done=None):
    """Bookmarks from an HTML file, as every browser exports them."""
    window, app = page.window, page.app

    def chosen(d, res):
        try:
            file = d.open_finish(res)
            size = file.query_info("standard::size", Gio.FileQueryInfoFlags.NONE, None).get_size()
            if size > FILE_MOST:
                window.toast("That file is too big to be bookmarks")
                return
            _ok, data, _tag = file.load_contents(None)
        except GLib.Error:
            return
        new, had = bring_html(app, bytes(data).decode("utf-8", "replace"))
        said = result(new, had, "bookmark")
        window.toast(said if new or had else "There are no bookmarks in that file")
        if done:
            done(said)

    Gtk.FileDialog(title="Bookmarks file (HTML)").open(window, None, chosen)


def result(new, had, what):
    return f"{new:,} new {what}{'' if new == 1 else 's'}" + (f", {had:,} already here" if had else "")
