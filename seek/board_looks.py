"""How boards look: columns of cards, pictures that know their shape before
they are read, and a board's folder. The folder is after 21st.dev's 3D Folder
Card, the cards after its Masonry Grid and Masonry Lightbox, in Seek's colours."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, GLib, GObject, Graphene, Gsk, Gtk  # noqa: E402

from . import motion  # noqa: E402

COLUMN = 236   # the least a column is wide
GAP = 16


class Masonry(Gtk.Widget):
    """Children in columns of one width, each under the shortest so far."""

    __gtype_name__ = "SeekMasonry"
    frees_its_own = True  # scalebin.cut()

    def __init__(self):
        super().__init__(hexpand=True, valign=Gtk.Align.START)
        self.connect("destroy", Masonry.clear)

    def clear(self):
        while (c := self.get_first_child()) is not None:
            c.unparent()

    def add(self, child):
        child.set_parent(self)

    def children(self):
        c = self.get_first_child()
        while c is not None:
            yield c
            c = c.get_next_sibling()

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def _places(self, width):
        """[(child, x, y, w, h)] and the height of it all."""
        n = max(1, (width + GAP) // (COLUMN + GAP))
        w = (width - GAP * (n - 1)) // n
        ends, out = [0] * n, []
        for c in self.children():
            i = ends.index(min(ends))
            h = c.measure(Gtk.Orientation.VERTICAL, w)[1]
            out.append((c, i * (w + GAP), ends[i], w, h))
            ends[i] += h + GAP
        return out, max(0, max(ends) - GAP)

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return COLUMN, COLUMN * 4 + GAP * 3, -1, -1
        h = self._places(for_size if for_size > 0 else COLUMN)[1]
        return h, h, -1, -1

    def do_size_allocate(self, width, _height, _baseline):
        for c, x, y, w, h in self._places(width)[0]:
            r = Gdk.Rectangle()
            r.x, r.y, r.width, r.height = x, y, w, h
            c.size_allocate(r, -1)


class Shape(Gtk.Widget):
    """A picture's room, as tall as its shape asks before the picture is read."""

    __gtype_name__ = "SeekShape"
    frees_its_own = True  # scalebin.cut()

    def __init__(self, path, shape, wide=0):
        super().__init__(overflow=Gtk.Overflow.HIDDEN)
        self.path, self.shape, self.wide = path, shape, wide  # wide: always that wide
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        self.picture.set_parent(self)
        self.add_css_class("board-picture")
        self.connect("destroy", lambda w: w.picture.unparent())

    def show(self, on):
        if on == (self.picture.get_paintable() is not None) or self.path is None:
            return
        try:
            self.picture.set_paintable(Gdk.Texture.new_from_filename(str(self.path)) if on else None)
        except GLib.Error:
            self.path = None

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.CONSTANT_SIZE if self.wide else Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if self.wide:
            return self.wide, self.wide, -1, -1
        n = 0 if orientation == Gtk.Orientation.HORIZONTAL or for_size < 0 else round(for_size * self.shape)
        return n, n, -1, -1

    def do_size_allocate(self, width, height, _baseline):
        r = Gdk.Rectangle()
        r.width, r.height = width, height
        self.picture.size_allocate(r, -1)


class Folder(Gtk.Widget):
    """Up to three pictures in a folder. They look out of it, and fan out
    above it as `open` goes from 0 to 1."""

    __gtype_name__ = "SeekFolder"
    frees_its_own = True  # scalebin.cut()

    WIDE, TALL = 78, 104        # a picture
    BODY, FRONT = 148, 80       # the folder
    HEIGHT = 196
    ROUND, SOFT = 11, 7         # the front's corners (plate.css), and how soft what is behind its glass

    open = GObject.Property(type=float, default=0.0)

    def __init__(self, shapes, glass=lambda: False):
        super().__init__()
        self.glass = glass  # whether the front is frosted glass (glass.py), asked as it's drawn
        self.back, self.front = Gtk.Box(), Gtk.Box()
        self.tab = Gtk.Box()
        for w, css in ((self.back, "folder-back"), (self.tab, "folder-back"), (self.front, "folder-front")):
            w.add_css_class(css)
        self.shapes = shapes
        # The first is in the middle, in front of the other two.
        for w in (self.tab, self.back, *shapes[1:], *shapes[:1], self.front):
            w.set_parent(self)
        for s in shapes:
            s.add_css_class("folder-picture")
        self.connect("notify::open", lambda *_: self.queue_allocate())
        self.connect("destroy", Folder._release)

    @staticmethod
    def _release(widget):
        while (c := widget.get_first_child()) is not None:
            c.unparent()

    def fan(self, on):
        motion.animate(self, motion.prop(self, "open"), 1.0 if on else 0.0, "glide")

    def do_measure(self, orientation, _for_size):
        n = 220 if orientation == Gtk.Orientation.HORIZONTAL else self.HEIGHT
        return n, n, -1, -1

    def do_snapshot(self, snapshot):
        behind = (self.tab, self.back, *self.shapes[1:], *self.shapes[:1])
        for w in behind:
            self.snapshot_child(w, snapshot)
        if self.glass():
            _ok, at = self.front.compute_bounds(self)
            pane = Gsk.RoundedRect()
            pane.init_from_rect(at, self.ROUND)
            snapshot.push_rounded_clip(pane)
            snapshot.push_blur(self.SOFT)
            for w in behind:
                self.snapshot_child(w, snapshot)
            snapshot.pop()
            snapshot.pop()
        self.snapshot_child(self.front, snapshot)

    def do_size_allocate(self, width, height, _baseline):
        mid, foot, t = width / 2, height - 14, self.open
        rise = 8 if self.glass() else 32  # behind glass they stay in it, to be seen through it

        def put(w, wide, tall, x, y, turn=0.0):
            """Its middle at x, y."""
            at = Gsk.Transform.new().translate(Graphene.Point().init(x, y))
            if turn:
                at = at.rotate(turn)
            w.allocate(wide, tall, -1, at.translate(Graphene.Point().init(-wide / 2, -tall / 2)))

        back = self.FRONT + 6
        put(self.tab, 56, 30, mid - self.BODY / 2 + 28, foot - back + 7)
        put(self.back, self.BODY, back, mid, foot - back / 2)
        for i, s in enumerate(self.shapes):
            side = (0, -1, 1)[i]
            put(s, self.WIDE, self.TALL, mid + side * (30 + 28 * t), foot - self.TALL / 2 - 26 - rise * t + abs(side) * 8, side * (5 + 7 * t))
        put(self.front, self.BODY, self.FRONT - round(10 * max(0.0, t)), mid, foot - (self.FRONT - round(10 * max(0.0, t))) / 2)


def thumb(name, ask=None, path=None):
    """A small square for a list: a picture, else the first letter of `name`,
    which ask(got) may put an icon in the place of."""
    if path is not None:
        s = Shape(path, 1.0, 32)
        s.set_halign(Gtk.Align.CENTER)
        s.set_valign(Gtk.Align.CENTER)
        s.add_css_class("board-thumb")
        s.show(True)
        return s
    box = Gtk.CenterBox(width_request=32, height_request=32, valign=Gtk.Align.CENTER)
    box.add_css_class("board-thumb")
    box.set_center_widget(Gtk.Label(label=(name.strip()[:1] or "·").upper()))
    if ask is not None:
        ask(lambda texture: box.set_center_widget(Gtk.Image(paintable=texture, pixel_size=18)))
    return box
