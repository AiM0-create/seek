"""Seek made easier to see and to follow: colours moved apart for those who
don't tell some of them from others, larger letters, lines under links,
stronger greys, less motion. All off at first."""
import weakref

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Graphene, Gtk, WebKit  # noqa: E402

KEYS = ("colour_help", "smallest_text", "underline_links", "strong_contrast", "less_motion")

# What each kind of eye sees of red, green and blue (Machado, Oliveira and
# Fernandes, 2009), and where what it misses is shown instead.
_SEEN = {
    "red": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "green": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "blue": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}
_MOVED = {
    "red": ((0, 0, 0), (0.7, 1, 0), (0.7, 0, 1)),
    "green": ((0, 0, 0), (0.7, 1, 0), (0.7, 0, 1)),
    "blue": ((1, 0, 0.7), (0, 1, 0.7), (0, 0, 0)),
}
_GREY = ((0.2126, 0.7152, 0.0722),) * 3

STRONG = """
@define-color ink rgb(0, 0, 0);
@define-color muted rgb(75, 75, 75);
@define-color faint rgb(165, 165, 165);
@define-color asleep rgb(75, 75, 75);
@define-color hairline rgb(150, 150, 150);
@define-color ink_dark rgb(255, 255, 255);
@define-color muted_dark rgb(205, 205, 205);
@define-color faint_dark rgb(95, 95, 95);
@define-color asleep_dark rgb(205, 205, 205);
@define-color hairline_dark rgb(120, 120, 120);
"""


def times(a, b):
    return tuple(tuple(sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3)) for r in range(3))


def matrix(kind):
    """The 3 × 3 a colour goes through, or None. Greys stay as they are."""
    if kind == "grey":
        return _GREY
    if kind not in _SEEN:
        return None
    one = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    missed = tuple(tuple(one[r][c] - _SEEN[kind][r][c] for c in range(3)) for r in range(3))
    moved = times(_MOVED[kind], missed)
    return tuple(tuple(one[r][c] + moved[r][c] for c in range(3)) for r in range(3))


class Lens(Gtk.Overlay):
    """What a window shows, its colours moved apart when asked: Seek's own
    and the pages' alike."""

    __gtype_name__ = "SeekLens"
    _all = weakref.WeakSet()
    _through = None

    def __init__(self):
        super().__init__()
        Lens._all.add(self)

    def do_snapshot(self, snapshot):
        if Lens._through is None:
            Gtk.Overlay.do_snapshot(self, snapshot)
            return
        snapshot.push_color_matrix(Lens._through, Graphene.Vec4().init(0, 0, 0, 0))
        Gtk.Overlay.do_snapshot(self, snapshot)
        snapshot.pop()

    @classmethod
    def use(cls, kind):
        m = matrix(kind)
        # Graphene's matrices are written the other way round: columns first.
        cls._through = m and Graphene.Matrix().init_from_float(
            [m[c][r] if r < 3 and c < 3 else float(r == c) for r in range(4) for c in range(4)])
        for lens in cls._all:
            lens.queue_draw()


def underline():
    return WebKit.UserStyleSheet.new("a[href] { text-decoration-line: underline !important; }",
                                     WebKit.UserContentInjectedFrames.ALL_FRAMES, WebKit.UserStyleLevel.USER, None, None)


_strong = None


def apply(app, key=None):
    """Put `key`'s setting to work (None: all of them, as Seek starts)."""
    global _strong
    s = app.settings
    if key in (None, "colour_help"):
        Lens.use(s["colour_help"])
    if key == "smallest_text" and app.has_web_settings:
        app.web_settings.set_minimum_font_size(s["smallest_text"])
    if key == "underline_links":
        app.content.apply_hidden(app.hidden)
    if key in (None, "strong_contrast"):
        display = Gdk.Display.get_default()
        if s["strong_contrast"] and _strong is None:
            _strong = Gtk.CssProvider()
            _strong.load_from_string(STRONG)
            Gtk.StyleContext.add_provider_for_display(display, _strong, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        elif not s["strong_contrast"] and _strong is not None:
            Gtk.StyleContext.remove_provider_for_display(display, _strong)
            _strong = None
    if key == "less_motion" or key is None and s["less_motion"]:
        gtk = Gtk.Settings.get_default()
        if s["less_motion"]:
            gtk.props.gtk_enable_animations = False
        else:
            gtk.reset_property("gtk-enable-animations")  # the desktop's own answer again
