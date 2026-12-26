"""seek://bookmarks: every folder and what is in it, found by a word, and
changed in place."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from . import marks as cards, plate  # noqa: E402
from .bookmarks import HOME, from_html, is_folder  # noqa: E402

FILE_MOST = 64 << 20
LISTED = 500  # rows at once; the search finds the rest


class BookmarksPage(plate.Listed):
    def __init__(self, tab):
        ends = (plate.pill("New Folder", self._new_folder), plate.pill("Import…", lambda: choose_file(self)),
                plate.pill("Export…", self._export))
        self.marks = tab.profile.bookmarks
        super().__init__(tab, "Bookmarks", "Search your bookmarks", *ends)
        self.watch(self.marks)

    def fill(self):
        self.refill(self._list)

    def _list(self):
        marks, words = self.marks, self.words()
        left = LISTED
        groups = [(None, (), marks.tree)] + [(f, path, f["children"]) for f, path in marks.folders()]
        any_shown = False
        for f, path, nodes in groups:
            items = [n for n in nodes if not is_folder(n) and all(w in f"{n['title']} {n['url']}".lower() for w in words)]
            if not items and (words or f is None):
                continue
            any_shown = True
            ends = () if f is None else (
                plate.door("tab-new-symbolic", "Open them all in a group", lambda f=f: cards.open_folder(self.window, f)),
                self._edit(f), plate.door("user-trash-symbolic", "Delete this folder", lambda f=f: self._delete_folder(f)))
            card = self.group(" › ".join((*path, f["title"])) if f else "Not in a folder", *ends)
            self._drop(card.get_prev_sibling(), lambda n, _low, f=f: self.marks.move(n, f and self.marks.by_id(f["id"])))
            for n in items[:left]:
                card.append(self._row(n))
            left -= len(items[:left])
            if not items:
                empty = plate.line("Empty", "Fills the grid under a new tab's field" if f["title"] == HOME else "")
                self._drop(empty, lambda n, _low, f=f: self.marks.move(n, self.marks.by_id(f["id"])))
                card.append(empty)
            if left <= 0:
                self.groups.append(plate.label("Search to find the rest", "plate-nothing", halign=Gtk.Align.CENTER))
                break
        if not any_shown:
            self.nothing("Nothing matches" if words else
                         "Bookmark This Page, in a page's ⋮ menu (Ctrl+Shift+D), keeps it here. A folder named Home fills the new tab's grid.")

    def _row(self, n):
        row = Gtk.Box()
        row.node = n
        link = self.link(n["url"], n["title"], start=plate.letter(n["url"], n["title"]))
        self._drag(link, n)
        self._drop(row, lambda moved, low: self._beside(moved, n, low))
        row.append(link)
        row.append(self._edit(n))
        x = plate.door("window-close-symbolic", "Delete", lambda: cards.let_go(self.window, n))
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
        pop.set_child(cards.editor(self.window, node, pop.popdown))

    # A bookmark is dragged by its row: onto another, to go in front of it or
    # after it; onto a folder's name, to go in it.

    def _drag(self, widget, n):
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)  # before the button takes the press for its own
        src.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(f"mark:{n['id']}"))
        src.connect("drag-begin", lambda s, _d: s.set_icon(Gtk.WidgetPaintable.new(s.get_widget()), 20, 20))
        widget.add_controller(src)

    def _drop(self, widget, fn):
        """fn(the bookmark let go on it, whether on its lower half)"""
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)

        def dropped(t, value, _x, y):
            n = self.marks.by_id(value[5:]) if value.startswith("mark:") else None
            if n is None:
                return False
            low = y > t.get_widget().get_height() / 2
            GLib.idle_add(lambda: (fn(n, low), False)[1])  # once the drag is over: the rows are made anew
            return True

        target.connect("drop", dropped)
        widget.add_controller(target)

    def _beside(self, n, onto, after):
        into = self.marks.parent(onto)
        there = into["children"] if into is not None else self.marks.tree
        i = next((i for i, x in enumerate(there) if x["id"] == onto["id"]), len(there)) + after
        before = there[i] if i < len(there) else None
        if before is not n:
            self.marks.move(n, into, before)

    def _new_folder(self):
        names = {n["title"] for n in self.marks.tree if is_folder(n)}
        name = HOME if HOME not in names else "New Folder"
        self.marks.add_folder(name)

    def _delete_folder(self, f):
        n = sum(1 for x, *_ in self.marks.walk(f["children"]) if not is_folder(x))
        if not n:
            cards.let_go(self.window, f)
            return
        plate.sure(self.window, f"Delete “{f['title']}”?", f"The {n} bookmark{'s' if n > 1 else ''} in it go too. "
                  "This can't be undone.", "Delete", lambda: self.marks.remove(f))

    def _export(self):
        text = self.marks.to_html()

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


def bring_html(marks, text):
    """-> (new, already here)."""
    return marks.merge(from_html(text), "file")


def choose_file(page, done=None):
    """Bookmarks from an HTML file, as every browser exports them."""
    window = page.window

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
        new, had = bring_html(page.tab.profile.bookmarks, bytes(data).decode("utf-8", "replace"))
        said = plate.came(new, had, "bookmark")
        window.toast(said if new or had else "There are no bookmarks in that file")
        if done:
            done(said)

    Gtk.FileDialog(title="Bookmarks file (HTML)").open(window, None, chosen)
