"""How boards look: columns of cards, pictures that know their shape before
they are read, and a board's folder. The folder is after 21st.dev's
Glassmorphism Folder Cards, the cards after its Masonry Grid and Masonry Lightbox, in Seek's colours."""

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


def _outline(x, y, w, h, step, r, left):
    """A folder's side: its tab on the left or the right, `step` high."""
    b = Gsk.PathBuilder.new()

    def at(px, py):
        return (x + (px if left else w - px), y + py)

    def corner(px, py, qx, qy):
        b.conic_to(*at(px, py), *at(qx, qy), 0.7071)

    a, z = w * 0.36, w * 0.48  # where the tab starts down, and is down
    b.move_to(*at(0, r))
    corner(0, 0, r, 0)
    b.line_to(*at(a, 0))
    b.cubic_to(*at((a + z) / 2, 0), *at((a + z) / 2, step), *at(z, step))
    b.line_to(*at(w - r, step))
    corner(w, step, w, step + r)
    b.line_to(*at(w, h - r))
    corner(w, h, w - r, h)
    b.line_to(*at(r, h))
    corner(0, h, 0, h - r)
    b.close()
    return b.to_path()


def _faded(colour, alpha):
    c = colour.copy()
    c.alpha *= alpha
    return c


class Folder(Gtk.Widget):
    """A board's folder, its name on the front. The first picture lines it;
    two more are inside and come up a little as `open` goes from 0 to 1.
    With Glass on, what is inside shows softly through the front."""

    __gtype_name__ = "SeekFolder"
    frees_its_own = True  # scalebin.cut()

    BODY, HEIGHT = 216, 172     # the folder
    FRONT, STEP, ROUND = 126, 21, 16
    WIDE, TALL = 112, 84        # a picture inside
    SOFT = 14                   # how soft it is behind the glass
    ROOM = 16                   # round it, for the shadow and the turned pictures

    open = GObject.Property(type=float, default=0.0)

    def __init__(self, shapes, words, glass=lambda: 0.0):
        """glass() is how strong the glass is, 0 to 1, asked as it's drawn."""
        super().__init__()
        self.glass, self.words = glass, words
        self.lining, self.inside = (shapes[0] if shapes else None), shapes[1:3]
        self.back, self.front = Gtk.Box(), Gtk.Box()  # never drawn: they carry the colours (plate.css)
        self.back.add_css_class("folder-back")
        self.front.add_css_class("folder-front")
        for s in self.inside:
            s.add_css_class("folder-picture")
        for w in (self.back, self.front, *shapes[:3], words):
            w.set_parent(self)
        self.connect("notify::open", lambda *_: self.queue_allocate())
        self.connect("destroy", Folder._release)

    @staticmethod
    def _release(widget):
        while (c := widget.get_first_child()) is not None:
            c.unparent()

    def fan(self, on):
        motion.animate(self, motion.prop(self, "open"), 1.0 if on else 0.0, "glide")

    def do_measure(self, orientation, _for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 0, self.BODY, -1, -1
        return self.HEIGHT + 2 * self.ROOM, self.HEIGHT + 2 * self.ROOM, -1, -1

    def _box(self):
        """Where the folder is: x, y, and how wide."""
        wide = min(self.BODY, self.get_width())
        return (self.get_width() - wide) / 2, self.ROOM, wide

    def do_size_allocate(self, _width, _height, _baseline):
        x, y, wide = self._box()
        point = Graphene.Point().init
        for w in (self.back, self.front):
            w.measure(Gtk.Orientation.HORIZONTAL, -1)
            w.allocate(0, 0, -1, None)
        if self.lining is not None:
            self.lining.allocate(round(wide), self.HEIGHT, -1, Gsk.Transform.new().translate(point(x, y)))
        top = y + self.HEIGHT - self.FRONT + self.STEP
        for i, s in enumerate(self.inside):
            side = -1 if i else 1
            at = Gsk.Transform.new().translate(point(x + wide / 2 + side * wide * 0.17, top + self.TALL / 2 + 6 - (30 + 6 * i) * self.open))
            s.allocate(self.WIDE, self.TALL, -1, at.rotate(side * (2 + 3 * self.open)).translate(point(-self.WIDE / 2, -self.TALL / 2)))
        tall = self.words.measure(Gtk.Orientation.VERTICAL, round(wide) - 28)[1]
        self.words.allocate(round(wide) - 28, tall, -1, Gsk.Transform.new().translate(point(x + 14, y + self.HEIGHT - 11 - tall)))

    def _contents(self, snapshot):
        for s in reversed(self.inside):
            self.snapshot_child(s, snapshot)

    def do_snapshot(self, snapshot):
        x, y, wide = self._box()
        rect, point, rule = Graphene.Rect().init, Graphene.Point().init, Gsk.FillRule.WINDING
        glass, ground, behind = self.glass(), self.front.get_color(), self.back.get_color()
        all_of_it = rect(x, y, wide, self.HEIGHT)
        top = y + self.HEIGHT - self.FRONT

        body = Gsk.RoundedRect()
        body.init_from_rect(rect(x, y + self.STEP, wide, self.HEIGHT - self.STEP), self.ROUND)
        shade = Gdk.RGBA(0, 0, 0, 0.16)
        snapshot.append_outset_shadow(body, shade, 0, 5, -3, 13)

        snapshot.push_fill(_outline(x, y, wide, self.HEIGHT, self.STEP + 1, self.ROUND, False), rule)
        snapshot.append_color(behind, all_of_it)
        if self.lining is not None:
            self.snapshot_child(self.lining, snapshot)
        snapshot.pop()
        self._contents(snapshot)

        front = _outline(x, top, wide, self.FRONT, self.STEP, self.ROUND, True)
        snapshot.push_fill(front, rule)
        if glass:
            # Drawn a little larger under the blur, so its edge isn't the picture's.
            snapshot.append_color(_faded(ground, 1), all_of_it)
            snapshot.push_blur(self.SOFT)
            snapshot.save()
            snapshot.translate(point(x + wide / 2, y + self.HEIGHT / 2))
            snapshot.scale(1.35, 1.35)
            snapshot.translate(point(-x - wide / 2, -y - self.HEIGHT / 2))
            snapshot.append_color(behind, all_of_it)
            if self.lining is not None:
                self.snapshot_child(self.lining, snapshot)
            snapshot.restore()
            self._contents(snapshot)
            snapshot.pop()
        stops = []
        for offset, tint in ((0, 0.6 - 0.55 * glass), (0.42, 0.86 - 0.3 * glass), (0.7, 0.95 - 0.12 * glass), (1, 0.97 - 0.1 * glass)):
            stop = Gsk.ColorStop()
            stop.offset, stop.color = offset, _faded(ground, tint if glass else 1)
            stops.append(stop)
        snapshot.append_linear_gradient(rect(x, top, wide, self.FRONT), point(x, top), point(x, top + self.FRONT), stops)
        snapshot.pop()
        edge = Gdk.RGBA(1, 1, 1, 0.8 if ground.red > 0.5 else 0.2)
        snapshot.append_stroke(front, Gsk.Stroke.new(1), edge)
        self.snapshot_child(self.words, snapshot)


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
