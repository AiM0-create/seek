"""The parts Seek's own pages are built from, with Search's measurements
(plate.css has the rest): cards of lines, pills, a stepper, a search field."""

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from .scalebin import cut  # noqa: E402

FIND_MS = 120  # after typing stops
_css = None


def load_css():
    """The pages' style sheet, read when the first of them opens."""
    global _css
    if _css is None:
        _css = Gtk.CssProvider()
        _css.load_from_path(str(Path(__file__).with_name("plate.css")))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), _css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def label(text, css, wrap=False, **props):
    w = Gtk.Label(label=text, xalign=0, **props)
    w.add_css_class(css)
    if wrap:
        w.set_wrap(True)
        w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    else:
        w.set_ellipsize(Pango.EllipsizeMode.END)
    return w


def vbox(css=None, spacing=0):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    if css:
        box.add_css_class(css)
    return box


def pill(text, fn, main=False):
    b = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
    b.add_css_class("plate-pill")
    if main:
        b.add_css_class("main")
    b.connect("clicked", lambda _b: fn())
    return b


def door(icon, tip, fn):
    b = Gtk.Button.new_from_icon_name(icon)
    b.set_valign(Gtk.Align.CENTER)
    b.set_tooltip_text(tip)
    b.add_css_class("plate-door")
    b.connect("clicked", lambda _b: fn())
    return b


def switch(on, fn):
    s = Gtk.Switch(active=on, valign=Gtk.Align.CENTER)
    s.connect("notify::active", lambda sw, _p: fn(sw.get_active()))
    return s


def segmented(options, chosen, fn):
    """options: [(value, label)]."""
    g = Adw.ToggleGroup(valign=Gtk.Align.CENTER, homogeneous=True)
    for value, text in options:
        g.add(Adw.Toggle(name=str(value), label=text))
    g.set_active_name(str(chosen))
    by_name = {str(v): v for v, _t in options}
    g.connect("notify::active-name", lambda w, _p: fn(by_name[w.get_active_name()]))
    return g


def dropdown(options, chosen, fn):
    d = Gtk.DropDown.new_from_strings([t for _v, t in options])
    d.set_valign(Gtk.Align.CENTER)
    values = [v for v, _t in options]
    if chosen in values:
        d.set_selected(values.index(chosen))
    d.connect("notify::selected", lambda w, _p: fn(values[w.get_selected()]))
    return d


def steps(values, chosen, default, text, fn):
    """− value +, through `values`; a click on the value goes back to `default`."""
    box = Gtk.Box(valign=Gtk.Align.CENTER)
    box.add_css_class("plate-steps")
    at = [min(range(len(values)), key=lambda i: abs(values[i] - chosen))]
    now = chosen

    def show(value):
        middle.set_label(text(value))
        less.set_sensitive(at[0] > 0)
        more.set_sensitive(at[0] < len(values) - 1)

    def go(i):
        at[0] = i
        show(values[i])
        fn(values[i])

    less, middle, more = Gtk.Button(label="−"), Gtk.Button(), Gtk.Button(label="+")
    less.set_tooltip_text("Less")
    more.set_tooltip_text("More")
    middle.set_tooltip_text(f"Back to {text(default)}")
    middle.add_css_class("value")
    less.connect("clicked", lambda _b: go(at[0] - 1))
    more.connect("clicked", lambda _b: go(at[0] + 1))
    middle.connect("clicked", lambda _b: go(values.index(default)))
    for b in (less, middle, more):
        box.append(b)
    show(now)
    return box


def line(title, detail="", end=(), start=None):
    """A row of a card: a title, a quieter line under it, what goes at its end."""
    row = Gtk.Box(spacing=12)
    row.add_css_class("plate-line")
    if start is not None:
        row.append(start)
    words = vbox(spacing=1)
    words.set_hexpand(True)
    words.set_valign(Gtk.Align.CENTER)
    row.title = label(title, "plate-title")
    row.detail = label(detail, "plate-detail", wrap=True, lines=3)
    row.detail.set_ellipsize(Pango.EllipsizeMode.END)
    row.detail.set_visible(bool(detail))
    words.append(row.title)
    words.append(row.detail)
    row.append(words)
    for w in end:
        row.append(w)
    return row


def hunt(hint, fn):
    """A search field; fn(text) once typing has stopped."""
    e = Gtk.SearchEntry(placeholder_text=hint, search_delay=FIND_MS)
    e.add_css_class("plate-hunt")
    e.connect("search-changed", lambda w: fn(w.get_text().strip()))
    e.connect("stop-search", lambda w: w.set_text(""))
    return e


def ask(window, title, text, action, fn):
    """Before something that can't be undone."""
    d = Adw.AlertDialog.new(title, text)
    d.add_response("cancel", "Cancel")
    d.add_response("go", action)
    d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)
    d.set_default_response("cancel")
    d.set_close_response("cancel")

    def answered(dialog, res):
        try:
            if dialog.choose_finish(res) == "go":
                fn()
        except GLib.Error:
            pass

    d.choose(window, None, answered)


class Page(Gtk.Box):
    """One of Seek's own pages, in a tab: a title, and a centred column."""

    title = ""

    def __init__(self, tab):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        load_css()
        self.add_css_class("plate")
        self.tab = tab
        self.find = None  # the field Ctrl+F goes to

    @property
    def window(self):
        return self.tab.window

    @property
    def app(self):
        return self.tab.window.app

    def column(self, child, width=640):
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, vexpand=True)
        scroller.set_child(Adw.Clamp(maximum_size=width, tightening_threshold=width, child=child))
        return scroller

    def focus_find(self):
        if self.find is not None:
            self.find.grab_focus()
            self.find.select_region(0, -1)

    def gone(self):
        """The tab closed or went elsewhere."""
        cut(self)
