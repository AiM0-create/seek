"""What a board's folder wears: a colour and a pattern, chosen for each."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk  # noqa: E402

from . import plate  # noqa: E402

# White words are easy to read on every one. "": Seek's own grey, light or dark with the theme.
COLOURS = {"": "Grey", "blue": "Blue", "indigo": "Indigo", "purple": "Purple", "pink": "Pink", "red": "Red",
           "orange": "Orange", "green": "Green", "teal": "Teal"}
_RGB = {"blue": "#2b63c6", "indigo": "#5450c4", "purple": "#8344b8", "pink": "#b52d77", "red": "#b93838",
        "orange": "#a8500f", "green": "#2a7547", "teal": "#0f6c70"}
PATTERNS = {"": "Plain", "dots": "Dots", "stripes": "Stripes", "grid": "Grid", "waves": "Waves"}


def checked(raw):
    """A stored skin, without trusting it: (colour, pattern)."""
    c, p = raw if isinstance(raw, (list, tuple)) and len(raw) == 2 else ("", "")
    return (c if isinstance(c, str) and c in COLOURS else "", p if isinstance(p, str) and p in PATTERNS else "")


def rgba(colour):
    """None for the grey one, which plate.css has."""
    if colour not in _RGB:
        return None
    c = Gdk.RGBA()
    c.parse(_RGB[colour])
    return c


def darker(c, by=0.72):
    return Gdk.RGBA(c.red * by, c.green * by, c.blue * by, 1)


def pattern(snapshot, kind, x, y, w, h, ink, step=16):
    """`kind` over a rectangle; the caller clips it to a shape."""
    if not kind:
        return
    b = Gsk.PathBuilder.new()
    if kind == "dots":
        for row in range(int(h // step) + 2):
            for i in range(int(w // step) + 2):
                b.add_circle(Graphene.Point().init(x + i * step + (row % 2) * step / 2, y + row * step), step * 0.13)
        snapshot.append_fill(b.to_path(), Gsk.FillRule.WINDING, ink)
        return
    if kind == "stripes":
        for i in range(int((w + h) // step) + 1):
            b.move_to(x + i * step, y)
            b.line_to(x + i * step - h, y + h)
    elif kind == "grid":
        for i in range(int(w // step) + 1):
            b.move_to(x + (i + 0.5) * step, y)
            b.line_to(x + (i + 0.5) * step, y + h)
        for i in range(int(h // step) + 1):
            b.move_to(x, y + (i + 0.5) * step)
            b.line_to(x + w, y + (i + 0.5) * step)
    elif kind == "waves":
        for row in range(int(h // step) + 2):
            at = y + row * step
            b.move_to(x, at)
            for i in range(int(w // step) + 1):
                b.rel_quad_to(step / 2, step * 0.55 * (1 if i % 2 else -1), step, 0)
    snapshot.append_stroke(b.to_path(), Gsk.Stroke.new(step * (0.3 if kind == "stripes" else 0.08)), ink)


class Swatch(Gtk.Widget):
    """A round sample of a colour and a pattern."""

    __gtype_name__ = "SeekSwatch"
    SIZE = 26

    def __init__(self, colour, kind):
        super().__init__()
        self.colour, self.kind = colour, kind
        self.add_css_class("folder-front")

    def do_measure(self, _orientation, _for_size):
        return self.SIZE, self.SIZE, -1, -1

    def do_snapshot(self, snapshot):
        n, ground = self.SIZE, rgba(self.colour)
        grey = ground is None
        round_ = Gsk.RoundedRect()
        round_.init_from_rect(Graphene.Rect().init(0, 0, n, n), n / 2)
        snapshot.push_rounded_clip(round_)
        snapshot.append_color(ground or self.get_color(), Graphene.Rect().init(0, 0, n, n))
        light = grey and self.get_color().red > 0.5
        pattern(snapshot, self.kind, 0, 0, n, n, Gdk.RGBA(0, 0, 0, 0.3) if light else Gdk.RGBA(1, 1, 1, 0.45), 8)
        snapshot.pop()
        edge = Gdk.RGBA(0, 0, 0, 0.25) if light else Gdk.RGBA(1, 1, 1, 0.25)
        snapshot.append_border(round_, [1] * 4, [edge] * 4)


def picker(now, chosen):
    """Colours over patterns; chosen((colour, pattern)) at each press."""
    have = list(checked(now))
    box = plate.vbox("skin-picker", 10)

    def row(title, names, i):
        box.append(plate.label(title, "plate-group"))
        line, first = Gtk.Box(spacing=4), None
        for key, name in names.items():
            b = Gtk.ToggleButton(active=have[i] == key, tooltip_text=name)
            b.add_css_class("skin-swatch")
            b.update_property([Gtk.AccessibleProperty.LABEL], [name])
            b.set_child(Swatch(key, "") if i == 0 else Swatch(have[0], key))
            b.set_group(first)
            first = first or b

            def pressed(b, key=key):
                if b.get_active() and have[i] != key:
                    have[i] = key
                    if i == 0:  # the patterns are shown on it
                        for s in samples:
                            s.colour = key
                            s.queue_draw()
                    chosen(tuple(have))

            b.connect("toggled", pressed)
            line.append(b)
            if i:
                samples.append(b.get_child())
        box.append(line)

    samples = []
    row("Colour", COLOURS, 0)
    row("Pattern", PATTERNS, 1)
    return box
