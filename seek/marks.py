"""Bookmarks in the window: the card that keeps a page, a folder opened as a
group, every tab kept in one, and the bar above the page (off until it is
asked for)."""

import time
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk, Pango  # noqa: E402

from . import address, plate  # noqa: E402
from .bookmarks import is_folder  # noqa: E402
from .menu import Menu  # noqa: E402
from .web import bare, pin_letter  # noqa: E402

WEB = ("http://", "https://", "file://")
NAME_MOST = 22  # letters of a name on the bar
LIST_H = 420    # a folder's list, before it scrolls
GAP = 2


def editor(window, node, done, start=()):
    """The name, address and folder of a bookmark or a folder. Nothing is
    changed until Save, which looks the node up again: a sync may have put
    another in its place."""
    marks = window.profile.bookmarks
    box = plate.vbox("plate-edit", 8)
    title = Gtk.Entry(text=node["title"], placeholder_text="Name", width_chars=34)
    box.append(title)
    url = None
    if not is_folder(node):
        url = Gtk.Entry(text=node["url"], placeholder_text="Address")
        box.append(url)
    places = [(None, "Not in a folder")] + [
        (f["id"], " › ".join((*path, f["title"]))) for f, path in marks.folders() if f["id"] != node["id"]]
    now = marks.parent(node)
    now = now and now["id"]
    where = Gtk.DropDown.new_from_strings([t for _f, t in places] + ["New Folder…"])
    where.set_selected(next(i for i, (f, _t) in enumerate(places) if f == now))
    box.append(where)
    new = Gtk.Entry(placeholder_text="The new folder's name", visible=False)
    where.connect("notify::selected", lambda w, _p: (
        new.set_visible(w.get_selected() == len(places)), new.get_visible() and new.grab_focus()))
    box.append(new)

    def save(*_):
        to = None
        if url is not None:
            to = address.parse(url.get_text())
            if to is None or not to.startswith(WEB):
                url.add_css_class("error")
                return
        mine = marks.by_id(node["id"])
        done()
        if mine is None:
            return
        at = where.get_selected()
        into = marks.add_folder(new.get_text().strip() or "New Folder") if at == len(places) else marks.by_id(places[at][0])
        if (into and into["id"]) != now and not marks.move(mine, into):
            window.toast("A folder can't go inside itself")
        if url is not None:
            marks.last = into and into["id"]
        marks.rename(mine, title.get_text().strip(), to)

    for e in (title, url, new):
        if e is not None:
            e.connect("activate", save)
    foot = Gtk.Box(spacing=8)
    for w in start:
        foot.append(w)
    foot.append(Gtk.Box(hexpand=True))
    foot.append(plate.pill("Save", save, main=True))
    box.append(foot)
    box.parts = (title, url, where, new)
    box.save = save
    return box


def _popover(window, tab):
    """An empty card hanging from where `tab` is."""
    pop = Gtk.Popover(has_arrow=False)
    bar = window.bar.site if window.bar.get_mapped() and window.bar.site.get_visible() else None
    parent, rect, side, _anchor = window.site_card.place(tab, bar)
    pop.set_parent(parent)
    pop.set_pointing_to(rect)
    pop.set_position(side)
    pop.connect("closed", lambda p: _soon(p.unparent))
    return pop


def _soon(fn):
    from gi.repository import GLib
    GLib.idle_add(lambda: (fn(), False)[1])


def let_go(window, node):
    """Delete it, and offer it back."""
    marks = window.profile.bookmarks
    undo = marks.remove(marks.by_id(node["id"]) or node)
    window.toast("Folder removed" if is_folder(node) else "Bookmark removed", ("Undo", undo))


def save_card(window, tab):
    """Keep the page, at once, and show the card that says where. Again on a
    page that is kept: its card."""
    plate.load_css()
    marks = window.profile.bookmarks
    node, fresh = marks.find(tab.url), False
    if node is None:
        node, fresh = marks.add(tab.title or bare(tab.url), tab.url, marks.by_id(marks.last)), True
    if not window.get_mapped():
        return None
    pop = _popover(window, tab)

    def remove():
        pop.popdown()
        let_go(window, node)

    box = editor(window, node, pop.popdown, [plate.pill("Remove", remove)])
    box.prepend(plate.label("Bookmarked" if fresh else "In your bookmarks", "plate-title"))
    page = plate.vbox("plate")
    page.append(box)
    pop.set_child(page)
    pop.card = box
    pop.popup()
    box.parts[0].grab_focus()
    return pop


def open_folder(window, f):
    """What a folder holds, as a group of tabs. The first one is opened, the
    others wait asleep until they are looked at."""
    items = [n for n in f["children"] if not is_folder(n)]
    if items:
        window.open_group(f["title"], [(n["url"], n["title"]) for n in items])
    else:
        window.toast("There are no bookmarks in that folder")


def save_tabs(window):
    """Every tab of the row, in a new folder. -> the dialog."""
    tabs = [t for t in window.tabs if t.url.startswith(WEB)]
    if not tabs:
        window.toast("There are no pages to bookmark")
        return None
    d = Adw.AlertDialog(heading="Bookmark All Tabs",
                        body=f"{len(tabs)} page{'' if len(tabs) == 1 else 's'}, in a new folder")
    name = Gtk.Entry(text=time.strftime("Tabs, %-d %B"), activates_default=True)
    d.set_extra_child(name)
    d.add_response("cancel", "Cancel")
    d.add_response("save", "Save")
    d.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
    d.set_default_response("save")
    d.set_close_response("cancel")

    def answered(_d, r):
        if r == "save":
            window.profile.bookmarks.add_folder(name.get_text().strip() or "Tabs", items=[
                (t.title or bare(t.url), t.url) for t in tabs])
            window.toast("Bookmarked")

    d.connect("response", answered)
    d.name = name
    d.present(window)
    name.grab_focus()
    return d


class _Line(Gtk.Widget):
    """The bar's buttons in a line: as many as fit, then a » with the rest."""

    __gtype_name__ = "SeekMarksLine"

    def __init__(self, more):
        super().__init__(hexpand=True)
        self.more = more
        more.set_parent(self)
        self.items = []
        self.fit = 0
        self.connect("destroy", _Line._release)

    @staticmethod
    def _release(widget):
        while (c := widget.get_first_child()) is not None:
            c.unparent()

    def fill(self, buttons):
        for b in self.items:
            b.unparent()
        self.items = buttons
        for b in buttons:
            b.insert_before(self, self.more)
        self.queue_resize()

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, orientation, _for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 0, 0, -1, -1
        tall = max([w.measure(orientation, -1)[1] for w in (*self.items, self.more)])
        return tall, tall, -1, -1

    def do_size_allocate(self, width, height, _baseline):
        H = Gtk.Orientation.HORIZONTAL
        wide = [b.measure(H, -1)[1] for b in self.items]
        end = self.more.measure(H, -1)[1]
        self.fit = len(wide)
        if sum(wide) + GAP * len(wide) > width:
            x = self.fit = 0
            while self.fit < len(wide) and x + wide[self.fit] + GAP + end <= width:
                x += wide[self.fit] + GAP
                self.fit += 1
        x = 0
        for i, b in enumerate(self.items):
            b.set_child_visible(i < self.fit)
            if i < self.fit:
                _put(b, x, wide[i], height)
                x += wide[i] + GAP
        self.more.set_child_visible(self.fit < len(wide))
        if self.fit < len(wide):
            _put(self.more, x, end, height)


def _put(widget, x, width, height):
    r = Gdk.Rectangle()
    r.x, r.y, r.width, r.height = x, 0, width, height
    widget.size_allocate(r, -1)


class MarksBar(Gtk.Box):
    """The bookmarks at the top level, above the page."""

    def __init__(self, window):
        super().__init__()
        self.add_css_class("marks-bar")
        self._window = weakref.ref(window)
        self._marks = None
        self.more = self._menu(Gtk.Image.new_from_icon_name("pan-end-symbolic"), lambda: self._marks.tree[self.line.fit:])
        self.more.set_tooltip_text("More bookmarks")
        self.line = _Line(self.more)
        self.append(self.line)

    def follow(self, marks):
        """Show these bookmarks, and each change of them; None: let go."""
        if marks is self._marks:
            return
        if self._marks is not None and self._changed in self._marks.watchers:
            self._marks.watchers.remove(self._changed)
        self._marks = marks
        if marks is not None:
            marks.watchers.append(self._changed)
            self._changed()
        else:
            self.line.fill([])

    def _changed(self):
        self.line.fill([self._button(n) for n in self._marks.tree] or [
            Gtk.Label(label="Ctrl+Shift+D keeps the page you're on here", css_classes=["marks-hint"])])

    def _button(self, n):
        face = Gtk.Box(spacing=6)
        icon = Gtk.Box(valign=Gtk.Align.CENTER)
        face.append(icon)
        name = Gtk.Label(label=n["title"] or bare(n.get("url", "")), max_width_chars=NAME_MOST)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        face.append(name)
        if is_folder(n):
            icon.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=14))
            b = self._menu(face, lambda: n["children"], n)
        else:
            self._icon(icon, n)
            b = Gtk.Button(child=face, tooltip_text=bare(n["url"]))
            b.connect("clicked", lambda _b: self._window().open_here(n["url"]))
            self._aside(b, n["url"])
        right = Gtk.GestureClick(button=3)
        right.connect("pressed", lambda g, _n, _x, _y: self._right(g.get_widget(), n))
        b.add_controller(right)
        b.node = n
        return b

    def _aside(self, widget, url, then=None):
        """A middle click opens it behind this page."""
        aside = Gtk.GestureClick(button=2)
        aside.connect("released", lambda *_: (
            self._window().open_tab(url, after=self._window().active, select=False), then and then()))
        widget.add_controller(aside)

    def _icon(self, holder, n):
        letter = Gtk.Label(label=pin_letter(n["url"], n["title"]) or "·")
        letter.add_css_class("letter")
        letter.set_size_request(16, 16)
        holder.append(letter)

        def got(texture):
            if holder.get_first_child() is letter:
                holder.remove(letter)
                holder.append(Gtk.Image(paintable=texture, pixel_size=16))

        window = self._window()
        window.favicon(window.profile, n["url"], got)

    def _menu(self, face, nodes, whole=None):
        """A button with a list of `nodes()`, made as it opens."""
        b = Gtk.MenuButton(child=face)
        pop = Gtk.Popover(has_arrow=False)
        b.set_popover(pop)
        b.set_create_popup_func(lambda _b: self._fill(pop, nodes(), whole))
        return b

    def _fill(self, pop, nodes, whole):
        box = plate.vbox("menu-box", 1)

        def add(n, deep):
            row = Gtk.Box(spacing=8, margin_start=16 * deep)
            icon = Gtk.Box(valign=Gtk.Align.CENTER)
            row.append(icon)
            title = Gtk.Label(label=n["title"] or bare(n.get("url", "")), xalign=0, max_width_chars=44)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            row.append(title)
            if is_folder(n):
                icon.append(Gtk.Image(icon_name="folder-symbolic", pixel_size=14))
                row.add_css_class("marks-folder")
                box.append(row)
                for x in n["children"]:
                    add(x, deep + 1)
                return
            self._icon(icon, n)
            b = Gtk.Button(child=row)
            b.add_css_class("flat")
            b.add_css_class("menu-item")
            b.connect("clicked", lambda _b: (pop.popdown(), self._window().open_here(n["url"])))
            self._aside(b, n["url"], pop.popdown)
            box.append(b)

        for n in nodes:
            add(n, 0)
        if whole is not None:
            if nodes:
                box.append(Gtk.Separator())
            b = Gtk.Button(child=Gtk.Label(label="Open All in a Group", xalign=0), sensitive=any(not is_folder(n) for n in nodes))
            b.add_css_class("flat")
            b.add_css_class("menu-item")
            b.connect("clicked", lambda _b: (pop.popdown(), open_folder(self._window(), whole)))
            box.append(b)
        scroll = Gtk.ScrolledWindow(propagate_natural_height=True, propagate_natural_width=True, max_content_height=LIST_H)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(box)
        pop.set_child(scroll)

    def _right(self, button, n):
        window = self._window()
        menu = Menu()
        if is_folder(n):
            menu.item("Open All in a Group", lambda: open_folder(window, n))
        else:
            menu.item("Open in New Tab", lambda: window.open_tab(n["url"], after=window.active))
        menu.item("Edit…", lambda: self._edit(n))
        if not is_folder(n) or not n["children"]:
            menu.item("Delete", lambda: let_go(window, n))
        menu.line()
        menu.item("All Bookmarks", lambda: window.open_page("bookmarks"), "Ctrl+Shift+O")
        menu.item("Hide This Bar", lambda: window.app.set_marks_bar(False), "Ctrl+Shift+B")
        menu.set_parent(self)
        ok, b = button.compute_bounds(self)
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = (int(b.get_x()), 0, int(b.get_width()), self.get_height()) if ok else (0, 0, 1, 1)
        menu.set_pointing_to(r)
        menu.connect("closed", lambda p: _soon(p.unparent))
        menu.popup()
        return menu

    def _edit(self, n):
        plate.load_css()
        pop = Gtk.Popover(has_arrow=False)
        pop.set_parent(self)
        page = plate.vbox("plate")
        page.append(editor(self._window(), n, pop.popdown))
        pop.set_child(page)
        pop.connect("closed", lambda p: _soon(p.unparent))
        pop.popup()
