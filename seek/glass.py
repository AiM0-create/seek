"""The frosted look, for those who want it: the frame round the page is glass,
with the desktop's wallpaper soft behind it.

GTK can't blur what is behind a window, and GNOME won't, so the wallpaper is
blurred once, small, and drawn enlarged under a tint. It costs a few KB and
nothing while somebody browses. Loaded only while the look is on."""

import base64
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

from . import storage  # noqa: E402

FILE = storage.CACHE / "glass.json"  # the last one made: there from the first frame
SCHEMA = "org.gnome.desktop.background"
WIDE = 72         # the small picture's; its height follows
BLUR = 3          # the reach of one pass over it, in its own pixels
PASSES = 3
RICH = 0.9        # how much of the wallpaper's colour stays, once its brightness is evened out
STRONGEST = 0.9   # how much of the tint the strongest glass takes away


def blurred(data, w, h, reach=BLUR, passes=PASSES):
    """RGB bytes, softened: a box blur each way, a few times over."""
    px = list(data)
    for _ in range(passes):
        for lines, length, step, along in ((h, w, w * 3, 3), (w, h, 3, w * 3)):
            out = px[:]
            for line in range(lines):
                for c in range(3):
                    at = line * step + c
                    row = [px[at + i * along] for i in range(length)]
                    row = [row[0]] * reach + row + [row[-1]] * (reach + 1)
                    total = sum(row[:2 * reach + 1])
                    for i in range(length):
                        out[at + i * along] = total // (2 * reach + 1)
                        total += row[i + 2 * reach + 1] - row[i]
            px = out
    return px


def calmed(px, dark):
    """Richer in colour, as light through glass is, and kept away from the
    ink's own brightness, so words on it can be read on any wallpaper."""
    low, high, least, most = (10, 76, 0, 80) if dark else (178, 250, 140, 255)
    out = bytearray()
    for i in range(0, len(px), 3):
        r, g, b = px[i:i + 3]
        light = 0.299 * r + 0.587 * g + 0.114 * b
        base = low + (high - low) * light / 255
        out += bytes(max(least, min(most, int(base + (v - light) * RICH))) for v in (r, g, b))
    return bytes(out)


def _png(data, w, h):
    pix = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, False, 8, w, h, w * 3)
    return base64.b64encode(pix.save_to_bufferv("png", [], [])[1]).decode()


def picture(path, dark):
    """The wallpaper at `path` as a small soft PNG, in base64. Without one that
    can be read (none, or a slide show): plain light from a corner."""
    try:
        pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, WIDE, WIDE, True)
        w, h, n, stride, raw = pix.get_width(), pix.get_height(), pix.get_n_channels(), pix.get_rowstride(), pix.get_pixels()
        data = [raw[y * stride + x * n + c] for y in range(h) for x in range(w) for c in range(3)]
    except (GLib.Error, TypeError):
        w, h = WIDE, WIDE * 5 // 8
        data = [int(a + (b - a) * (x / w + y / h) / 2) for y in range(h) for x in range(w)
                for a, b in ((92, 226), (132, 168), (214, 190))]
    return _png(calmed(blurred(data, w, h), dark), w, h)


def sheet(light, dark, strength):
    """The style, for 10 to 100 % of strength."""
    s = max(10, min(100, strength)) / 100
    tint, panel = 1 - STRONGEST * s, 1 - STRONGEST * s * 0.4
    css = []
    for mode, image, frame, ground, ink, edge, share in (
            ("", light, "@frame", "@ground", "@ink", "rgba(255, 255, 255, 0.75)", 0.07),
            (".dark", dark, "@frame_dark", "@ground_dark", "@ink_dark", "rgba(255, 255, 255, 0.13)", 0.11)):
        def under(colour, alpha, image=image):
            c = f"alpha({colour}, {alpha:.3f})"
            return (f"background-color: {colour}; background-image: linear-gradient({c}, {c}), url('data:image/png;base64,{image}'); "
                    "background-size: 100% 100%, cover; background-position: center; background-repeat: no-repeat;")

        win = f"window.seek-window{mode}"
        for n in range(6):  # a space's colour stays in it
            wash, colour = (f".wash-{n}", f"mix({frame}, @colour_{n}, {share * 2})") if n else ("", frame)
            css.append(f"{win}{wash}, {win}{wash}.background, {win}{wash} .column.over, {win}{wash} .column.lifted {{ {under(colour, tint)} }}")
            css.append(f"{win}{wash} .column:not(.over):not(.lifted) {{ background: none; }}")
        soft = {k: f"alpha({ink}, {v})" for k, v in (("title", 0.86), ("muted", 0.72), ("faint", 0.55), ("on", 0.11), ("hover", 0.06))}
        c = f"{win} .column"
        css += [
            f"{win} .card:not(.bare) {{ border-color: alpha({ink}, 0.10); box-shadow: 0 0 0 1px {edge}, 0 6px 22px rgba(0, 0, 0, 0.14); }}",
            f"{c} .highlight, {c} button.pin.active, {c} .spaces button.current {{ background: {soft['on']}; box-shadow: inset 0 1px {edge}; }}",
            f"{c} button.pin, {c} .tab-row .letter {{ background: {soft['hover']}; }}",
            f"{c} .tab-row:not(.selected):hover, {c} button.pin:hover, {c} button.fold:hover, {c} .column-foot button:hover, "
            f"{c} .spaces button:hover, {c} button.tab-close:hover {{ background: {soft['hover']}; }}",
            f"{c} .tab-row .title {{ color: {soft['title']}; }}",
            f"{c} .column-foot button, {c} .column-foot .host, {c} button.fold, {c} button.pin "
            f"{{ color: {soft['muted']}; }}",
            f"{c} .tab-row.new-tab, {c} .tab-row.new-tab label {{ color: {soft['faint']}; }}",
            f"{win} .field, {win} popover.site-card > contents, {win} .find-bar {{ {under(ground, panel)} border-color: {edge}; }}",
        ]
    return "\n".join(css)


def _draw_folders(widget):
    """Boards' folders draw their own glass (board_looks.py): anew, now."""
    if widget.__gtype__.name == "SeekFolder":
        widget.queue_draw()
        return
    child = widget.get_first_child()
    while child is not None:
        _draw_folders(child)
        child = child.get_next_sibling()


class Glass:
    """Follows the settings and the wallpaper."""

    def __init__(self, settings):
        self.settings = settings
        self._css = None        # on the display while the look is on
        self._images = None     # (light, dark)
        self._made = ""         # what they were made from
        self._turn = 0
        source = Gio.SettingsSchemaSource.get_default()
        self._desk = Gio.Settings.new(SCHEMA) if source is not None and source.lookup(SCHEMA, True) else None
        if self._desk is not None:
            self._desk.connect("changed", lambda _s, key: key.startswith("picture-uri") and self.show())
        settings.watchers.append(lambda key: key in ("glass", "glass_strength") and self.show())
        Adw.StyleManager.get_default().connect("notify::high-contrast", lambda *_: self.show())
        self.show()

    def _paths(self):
        if self._desk is None:
            return None, None
        light, dark = (self._desk.get_string(k) if k in self._desk.list_keys() else "" for k in ("picture-uri", "picture-uri-dark"))
        return tuple(Gio.File.new_for_uri(u).get_path() if u else None for u in (light, dark or light))

    def show(self):
        if not self.settings["glass"] or Adw.StyleManager.get_default().get_high_contrast():
            self._put(None)
            return
        paths = self._paths()
        made = repr(paths)
        if self._images is None:
            kept = storage.read_json(FILE, {})
            if isinstance(kept, dict) and all(isinstance(kept.get(k), str) for k in ("of", "light", "dark")):
                self._images, self._made = (kept["light"], kept["dark"]), kept["of"]
        if self._images is not None:
            self._put(sheet(*self._images, self.settings["glass_strength"]))
        if self._images is None or self._made != made:
            self._turn += 1
            turn = self._turn
            threading.Thread(target=lambda: GLib.idle_add(self._came, turn, made, picture(paths[0], False), picture(paths[1], True)),
                             name="seek-glass", daemon=True).start()

    def _came(self, turn, made, light, dark):
        if turn == self._turn:
            self._images, self._made = (light, dark), made
            storage.write_json(FILE, {"of": made, "light": light, "dark": dark})
            if self.settings["glass"]:
                self.show()
        return False

    def _put(self, css):
        display = Gdk.Display.get_default()
        if self._css is not None:
            Gtk.StyleContext.remove_provider_for_display(display, self._css)
            self._css = None
        if css is not None:
            self._css = Gtk.CssProvider()
            self._css.load_from_string(css)
            Gtk.StyleContext.add_provider_for_display(display, self._css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        for w in Gtk.Window.get_toplevels():
            _draw_folders(w)
