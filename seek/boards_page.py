"""seek://boards: every board, and seek://boards/ID: one of them, its links,
videos, pictures and notes in columns. Only the pictures in sight are in memory."""

import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Graphene, Gtk, Pango  # noqa: E402

from . import address, grab, plate, skins  # noqa: E402
from .boards import WEB, kind_of  # noqa: E402
from .board_looks import Folder, Masonry, Shape, thumb  # noqa: E402
from .menu import Menu  # noqa: E402
from .timer import Timer  # noqa: E402
from .web import bare  # noqa: E402

LOOK_MS = 40   # after scrolling, before the pictures that came in sight are read
TALL = 2.2     # a taller picture is cut
DAY = "%-d %B %Y"
FILE_MOST = 30 << 20


def editor(page, item, done):
    """The title and note of an item. Enter in a title keeps it."""
    boards = page.boards
    box = plate.vbox("plate-edit", 8)
    title = None
    if item["kind"] != "note":
        title = Gtk.Entry(text=item["title"], placeholder_text="Title", width_chars=30)
        box.append(title)
    note = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
    note.get_buffer().set_text(item["note"])
    field = Gtk.ScrolledWindow(child=note, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                               min_content_height=90, max_content_height=320, width_request=300)
    field.add_css_class("board-note-edit")
    box.append(field)

    def save(*_):
        now = boards.find(item["id"])[1]
        text = note.get_buffer().props.text.strip()
        done()
        if now is not None:
            boards.edit(now, note=text, **({"title": title.get_text().strip()} if title else {}))

    if title:
        title.connect("activate", save)
    foot = plate.pill("Save", save, main=True)
    foot.set_halign(Gtk.Align.END)
    box.append(foot)
    box.title, box.note, box.save = title, note, save
    return box


class BoardsPage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        self.boards = tab.window.app.boards
        self.open = tab.url.split("://", 1)[1].strip("/").partition("/")[2]  # the board's id, or ""
        self._look = Timer()
        self._shapes, self._shown = [], {}
        self.body = plate.vbox("plate-column", 18)
        self.head = Gtk.Box(spacing=8)
        self.body.append(self.head)
        self.grid = Masonry()
        self.none = plate.label("", "plate-nothing", halign=Gtk.Align.CENTER, wrap=True)
        if self.open:
            self._board_head()
        else:
            self.head.append(plate.label("Boards", "plate-heading", hexpand=True))
            self.head.append(plate.pill("New Board…", self.new, main=True))
        self.body.append(self.grid)
        self.body.append(self.none)
        self.scroller = self.column(self.body, 1240)
        self.append(self.scroller)
        self._heard = [self.scroller.get_vadjustment().connect(s, lambda *_: self.look()) for s in ("value-changed", "changed")]
        self.watch(self.boards)
        self.connect("map", lambda *_: self.fill())
        self.connect("unmap", lambda *_: self._hide())
        if self.open:
            keys = Gtk.EventControllerKey()
            keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            keys.connect("key-pressed", self._key)
            self.add_controller(keys)
            self._takes_drops()

    @property
    def board(self):
        return self.boards.get(self.open)

    def gone(self):
        self._look.stop()
        for h in self._heard:
            self.scroller.get_vadjustment().disconnect(h)
        self._shapes = []
        super().gone()

    def go(self, where=""):
        """To a board, or to all of them, in this tab."""
        tab = self.tab
        GLib.idle_add(lambda: (tab.native is self and tab.visit("seek://boards" + (f"/{where}" if where else "")), False)[1])

    # -- the pictures in sight ---------------------------------------------------------

    def look(self):
        if not self._look.running:
            self._look.start(LOOK_MS, self._see)

    def _see(self):
        if not self.get_mapped():
            return
        # From where the scroll is, not where it was last drawn: that can be a frame behind.
        tall, top = self.scroller.get_height(), self.scroller.get_vadjustment().get_value()
        for s in self._shapes:
            if not s.get_height():  # new, and not laid out yet: "changed" follows
                continue
            ok, r = s.compute_bounds(self.body)
            y = r.get_y() - top
            s.show(ok and y < tall * 1.5 and y + r.get_height() > -tall * 0.5)

    def _hide(self):
        for s in self._shapes:
            s.show(False)

    def _shape(self, item, shape=None):
        w, h = item["w"], item["h"]
        s = Shape(self.boards.small(item), shape or min(TALL, h / w if w and h else 0.75))
        s.picture.set_paintable(self._shown.get(s.path))
        self._shapes.append(s)
        return s

    # -- filling -------------------------------------------------------------------------

    def fill(self):
        # The pictures on screen go on in the new cards: read again, they'd blink.
        self._shown = {s.path: p for s in self._shapes if (p := s.picture.get_paintable()) is not None}
        self._shapes = []
        self.grid.clear()
        if not self.open:
            for b in self.boards.list:
                self.grid.add(self._tile(b))
            self.none.set_label("" if self.boards.list else "A board keeps links, videos, pictures and notes for a project. "
                                "Make one here, or choose Save to a Board in a page's ⋮ menu (Ctrl+Shift+S).")
        elif self.board is None:
            self.none.set_label("This board isn't here any more.")
        else:
            self.name.set_label(self.board["title"])
            words = self.find.get_text().lower().split()
            items = [i for i in self.board["items"]
                     if all(w in f"{i['title']} {i['url']} {i['note']}".lower() for w in words)]
            for i in items:
                self.grid.add(self._card(i))
            self.none.set_label("" if items else "Nothing matches" if words else
                                "Paste a link or write a note above, drop pictures here, or choose Save to a Board in a page's ⋮ menu (Ctrl+Shift+S).")
        self.none.set_visible(bool(self.none.get_label()))
        self._shown = {}
        self.look()

    def _tile(self, board):
        """A board among the others: a folder its pictures come up from."""
        shapes = [self._shape(i, Folder.TALL / Folder.WIDE) for i in board["items"] if i["pic"]][:2]
        n = len(board["items"])
        words = plate.vbox("folder-words", 1)
        words.append(plate.label(board["title"], "plate-title", ellipsize=Pango.EllipsizeMode.END))
        words.append(plate.label("Empty" if not n else f"{n} item{'' if n == 1 else 's'}", "plate-detail"))
        chosen = self.window.app.settings
        folder = Folder(shapes, words, board["skin"], lambda: chosen["glass_strength"] / 100 if chosen["glass"] else 0.0)
        box = plate.vbox("board-tile")
        box.append(folder)
        b = Gtk.Button(child=box, tooltip_text=board["title"] if len(board["title"]) > 24 else None)  # its name is on it
        b.add_css_class("board-button")
        b.connect("clicked", lambda _b: self.go(board["id"]))
        over = Gtk.EventControllerMotion()
        over.connect("enter", lambda *_: folder.fan(True))
        over.connect("leave", lambda *_: folder.fan(False))
        b.add_controller(over)
        self._pin_target(b, lambda moved: self.boards.move(moved, board))
        press = Gtk.GestureClick(button=3)
        press.connect("pressed", lambda g, _n, x, y: self._dress(board, g.get_widget(), x, y))
        b.add_controller(press)
        return b

    def _dress(self, board, by, x, y):
        """The folder's skin, chosen beside it. On the page, not the folder: that is made anew at each choice."""
        ok, at = by.compute_point(self, Graphene.Point().init(x, y))
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = int(at.x) if ok else 0, int(at.y) if ok else 0, 1, 1
        pop = Gtk.Popover(pointing_to=r, child=skins.picker(board["skin"], lambda skin: self.boards.dress(board, skin)))
        pop.set_parent(self)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def _face(self, item):
        """What a card shows, by what it is."""
        title = item["title"] or (bare(item["url"]).rstrip("/") if item["kind"] in ("link", "video") else "")
        site = bare(item["url"]).split("/")[0] if item["url"] else ""
        words = plate.vbox("board-words", 2)
        if title:
            t = plate.label(title, "plate-title", wrap=True, lines=3)
            t.set_ellipsize(Pango.EllipsizeMode.END)
            words.append(t)
        if site:
            words.append(plate.label(site, "plate-detail"))
        note = plate.label(item["note"], "board-note", wrap=True) if item["note"] else None
        if item["kind"] == "note":
            box = plate.vbox("board-paper", 10)
            box.append(note or plate.label("Empty note", "plate-detail"))
            if item["when"]:
                box.append(plate.label(time.strftime(DAY, time.localtime(item["when"])), "plate-detail"))
            return box
        if not item["pic"]:
            box = plate.vbox("board-paper", 8)
            row = Gtk.Box(spacing=11)
            row.append(thumb(title, self._icon(item["url"])))
            words.remove_css_class("board-words")
            words.set_valign(Gtk.Align.CENTER)
            words.set_hexpand(True)
            row.append(words)
            box.append(row)
            if note is not None:
                box.append(note)
            return box
        over = Gtk.Overlay(child=self._shape(item), overflow=Gtk.Overflow.HIDDEN)
        over.add_css_class("board-image")
        box = plate.vbox()
        box.append(over)
        if item["kind"] == "picture":
            if words.get_first_child() is not None:  # over the picture, while the pointer is
                words.add_css_class("board-caption")
                words.set_valign(Gtk.Align.END)
                over.add_overlay(words)
            words = None
        else:
            video = item["kind"] == "video"
            badge = Gtk.Image(icon_name="media-playback-start-symbolic" if video else "go-next-symbolic",
                              halign=Gtk.Align.CENTER if video else Gtk.Align.END, valign=Gtk.Align.CENTER if video else Gtk.Align.END)
            badge.add_css_class("board-play" if video else "board-arrow")
            over.add_overlay(badge)
            box.append(words)
        if note is not None:
            if words is None:
                note.add_css_class("board-words")
                box.append(note)
            else:
                words.append(note)
        return box

    def _icon(self, url):
        """For thumb(): the site's icon, once it is known."""
        return lambda got: self.window.favicon(self.tab.profile, url, got)

    def _card(self, item):
        """One thing on the board."""
        b = Gtk.Button(child=self._face(item))
        b.add_css_class("board-button")
        b.connect("clicked", lambda _b: self.use(item))
        aside = Gtk.GestureClick(button=2)
        aside.connect("released", lambda *_: item["url"] and self.window.open_tab(item["url"], after=self.tab, select=False))
        b.add_controller(aside)
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        src.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(f"pin:{item['id']}"))
        src.connect("drag-begin", lambda s, _d: s.set_icon(Gtk.WidgetPaintable.new(s.get_widget()), 20, 20))
        b.add_controller(src)
        self._pin_target(b, lambda moved: self.boards.move(moved, self.board, item))
        over = Gtk.Overlay(child=b)
        over.add_css_class("board-pin")
        over.item = item
        over.add_overlay(self._more(item, b))
        return over

    def _more(self, item, card):
        more = Gtk.MenuButton(icon_name="view-more-symbolic", halign=Gtk.Align.END, valign=Gtk.Align.START, tooltip_text="More")
        more.add_css_class("board-more")
        menu = Menu()
        more.set_popover(menu)

        def fill(_b):
            menu.empty()
            if item["url"]:
                menu.item("Open the Page", lambda: self.window.open_tab(item["url"], after=self.tab))
            if item["pic"] and item["kind"] == "picture":
                menu.item("Open the Picture", lambda: self.use(item))
            menu.item("Edit…", lambda: self.edit(item, card))
            others = [b for b in self.boards.list if b["id"] != self.open]
            if others:
                menu.line()
                for b in others[:12]:
                    menu.item(f"Move to {b['title']}", lambda b=b: self.boards.move(item, b))
            menu.line()
            menu.item("Remove", lambda: self.take_out(item))

        more.set_create_popup_func(fill)
        return more

    def _pin_target(self, widget, fn):
        """fn(the item let go on it)."""
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)

        def dropped(_t, value, _x, _y):
            item = self.boards.find(value[4:])[1] if value.startswith("pin:") else None
            if item is not None:
                GLib.idle_add(lambda: (fn(item), False)[1])  # once the drag is over: the cards are made anew
            return item is not None

        target.connect("drop", dropped)
        widget.add_controller(target)

    # -- what can be done -------------------------------------------------------------------

    def new(self):
        def named(name):
            self.go(self.boards.new(name)["id"])

        ask_name(self.window, "New Board", "", "Make", named)

    def use(self, item):
        w = self.window
        if item["kind"] == "note":
            self.edit(item, next((c for c in self.grid.children() if c.item is item), self.grid))
        elif item["kind"] == "video":
            w.peek(item["url"], self.tab)  # over the board, which stays where it was
        elif item["kind"] == "picture":
            w.open_tab(self.boards.whole(item).as_uri(), after=self.tab)
        else:
            w.open_tab(item["url"], after=self.tab)

    def edit(self, item, by):
        pop = Gtk.Popover()
        pop.set_parent(self)  # not the grid: that would lay it out as a card
        ok, r = by.compute_bounds(self)
        if ok:
            at = Gdk.Rectangle()
            at.x, at.y, at.width, at.height = int(r.get_x()), int(r.get_y()), int(r.get_width()), 40
            pop.set_pointing_to(at)
        pop.card = editor(self, item, pop.popdown)
        pop.set_child(pop.card)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.get_parent() is not None and p.unparent(), False)[1]))
        pop.popup()
        pop.card.note.grab_focus()
        return pop

    def take_out(self, item):
        if item["kind"] in ("note", "picture") or item["note"]:
            plate.sure(self.window, "Remove it from the board?", "It is kept nowhere else. This can't be undone.",
                       "Remove", lambda: self.boards.take_out(item))
        else:
            self.boards.take_out(item)

    def _rename(self):
        ask_name(self.window, "Rename Board", self.board["title"], "Rename", lambda name: self.boards.rename(self.board, name))

    def _delete(self):
        board, n = self.board, len(self.board["items"])

        def delete():
            self.go()
            self.boards.remove(board)

        if n:
            plate.sure(self.window, f"Delete “{board['title']}”?", f"The {n} item{'' if n == 1 else 's'} on it go too, with their "
                       "pictures. This can't be undone.", "Delete", delete)
        else:
            delete()

    # -- putting things on it -------------------------------------------------------------------

    def _board_head(self):
        self.head.append(plate.door("go-previous-symbolic", "All boards", self.go))
        self.name = plate.label("", "plate-heading", hexpand=True)
        self.head.append(self.name)
        self.skin = plate.door("applications-graphics-symbolic", "Folder's colour and pattern",
                               lambda: self.board and self._dress(self.board, self.skin, self.skin.get_width() / 2, self.skin.get_height()))
        self.head.append(self.skin)
        self.head.append(plate.door("document-edit-symbolic", "Rename", lambda: self.board and self._rename()))
        self.head.append(plate.door("user-trash-symbolic", "Delete this board", lambda: self.board and self._delete()))
        if self.board is not None:
            self.tab.title = self.board["title"]
        row = Gtk.Box(spacing=8)
        self.entry = Gtk.Entry(placeholder_text="Paste a link, or write a note", hexpand=True)
        self.entry.connect("activate", lambda e: self.put(e.get_text()) and e.set_text(""))
        row.append(self.entry)
        row.append(plate.pill("Add a Picture…", self._choose))
        self.find = plate.hunt("Find on this board", lambda _t: self.fill())
        row.append(self.find)
        self.body.append(row)

    def put(self, text):
        """A link where `text` is an address, a note where it isn't."""
        text = text.strip()
        if not text or self.board is None:
            return False
        url = address.parse(text)
        if url is not None and "://" not in url:
            url = "https://" + url
        if url is not None and url.startswith(WEB):
            n = len(self.board["items"])
            item = self.boards.add(self.board, kind_of(url), url)
            if len(self.board["items"]) == n:
                self.window.toast("It's on this board already")
            else:
                grab.fetch(self.boards, item)
        else:
            self.boards.add(self.board, "note", note=text)
        return True

    def put_picture(self, data, title=""):
        board = self.board

        def kept(pic, size):
            if pic and self.boards.get(board["id"]) is not None:
                self.boards.add(board, "picture", title=title, pic=pic, size=size)
            elif not pic and self.tab is not None:
                self.window.toast("Seek can't read that picture")

        grab.keep(self.boards.folder, data, kept)

    def put_file(self, file):
        """One dropped or chosen: a picture of yours, or something from a page."""
        uri = file.get_uri() or ""
        if uri.startswith(WEB):
            self.put(uri)
            return

        def read(f, res):
            try:
                self.put_picture(f.load_contents_finish(res)[1])
            except GLib.Error:
                self.window.toast("Seek can't read that file")

        try:
            info = file.query_info("standard::size,standard::content-type", Gio.FileQueryInfoFlags.NONE, None)
            ok = info.get_size() <= FILE_MOST and (info.get_content_type() or "").startswith("image/")
        except GLib.Error:
            ok = False
        if ok:
            file.load_contents_async(None, read)
        else:
            self.window.toast("Only pictures up to 30 MB can go on a board")

    def _choose(self):
        def chosen(d, res):
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:
                return
            for i in range(files.get_n_items()):
                self.put_file(files.get_item(i))

        pictures = Gtk.FileFilter(name="Pictures")
        pictures.add_mime_type("image/*")
        Gtk.FileDialog(title="Add pictures", default_filter=pictures).open_multiple(self.window, None, chosen)

    def _put_texture(self, texture):
        self.put_picture(texture.save_to_png_bytes().get_data())

    def _key(self, _c, keyval, _code, state):
        """Ctrl+V: a picture anywhere on the page, words where no field takes them."""
        if Gdk.keyval_to_lower(keyval) != Gdk.KEY_v or not state & Gdk.ModifierType.CONTROL_MASK or state & Gdk.ModifierType.SHIFT_MASK:
            return False
        board = self.get_clipboard()
        has = board.get_formats()
        if has.contain_gtype(Gdk.Texture) and not has.contain_gtype(GObject.TYPE_STRING):
            def got(b, res):
                try:
                    self._put_texture(b.read_texture_finish(res))
                except GLib.Error:
                    self.window.toast("Seek can't read that picture")

            board.read_texture_async(None, got)
            return True
        if isinstance(self.window.get_focus(), Gtk.Editable):
            return False

        def words(b, res):
            try:
                self.put(b.read_text_finish(res) or "")
            except GLib.Error:
                pass

        board.read_text_async(None, words)
        return True

    def _takes_drops(self):
        """Pictures and links from other apps, or from a page beside this one."""
        target = Gtk.DropTarget.new(GObject.TYPE_NONE, Gdk.DragAction.COPY)
        target.set_gtypes([Gdk.FileList, Gdk.Texture, GObject.TYPE_STRING])

        def dropped(_t, value, _x, _y):
            if self.board is None:
                return False
            if isinstance(value, Gdk.FileList):
                for f in value.get_files():
                    self.put_file(f)
            elif isinstance(value, Gdk.Texture):
                self._put_texture(value)
            elif isinstance(value, str) and not value.startswith("pin:"):
                return self.put(value)
            else:
                return False
            return True

        target.connect("drop", dropped)
        self.scroller.add_controller(target)


def ask_name(window, title, text, action, fn):
    """A name in a dialog; fn(name) if it is kept."""
    from gi.repository import Adw
    d = Adw.AlertDialog(heading=title)
    d.name = Gtk.Entry(text=text, placeholder_text="Name", activates_default=True)
    d.set_extra_child(d.name)
    d.add_response("cancel", "Cancel")
    d.add_response("ok", action)
    d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
    d.set_default_response("ok")
    d.set_close_response("cancel")
    d.connect("response", lambda _d, r: r == "ok" and d.name.get_text().strip() and fn(d.name.get_text()))
    d.present(window)
    d.name.grab_focus()
    return d
