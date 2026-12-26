"""The parts Seek's own pages are built from, with Search's measurements
(plate.css has the rest): cards of lines, pills, a stepper, a search field."""

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from .ask import ask  # noqa: E402
from .scalebin import cut  # noqa: E402
from .web import bare, pin_letter  # noqa: E402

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
    g = Adw.ToggleGroup(valign=Gtk.Align.CENTER, homogeneous=True, can_shrink=False)  # its words whole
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


def sure(window, title, text, action, fn):
    """Before something that can't be undone."""
    ask(window, title, text, "Cancel", action, lambda yes: yes and fn())


class Page(Gtk.Box):
    """One of Seek's own pages, in a tab: a title, and a centred column."""

    title = ""

    def __init__(self, tab):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        load_css()
        self.add_css_class("plate")
        self.tab, self.place = tab, tab.url
        self.scroller = None
        self.find = None  # the field Ctrl+F goes to
        self._watched = []
        mouse = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        mouse.connect("pressed", self._on_mouse)
        self.add_controller(mouse)

    def show_way(self):
        """The way back to Settings, at the top."""
        inside = Gtk.Box(spacing=5)
        inside.append(Gtk.Image.new_from_icon_name("go-previous-symbolic"))
        inside.append(Gtk.Label(label="Settings"))
        self.way = Gtk.Button(child=inside, halign=Gtk.Align.START, tooltip_text="Back to Settings")
        self.way.add_css_class("plate-way")
        # Once the press is over: the button goes with the page.
        self.way.connect("clicked", lambda _b: GLib.idle_add(lambda: self.tab.native is self and self.tab.visit("seek://settings") and False))
        self.prepend(self.way)

    def _on_mouse(self, gesture, *_):
        """A mouse's own Back and Forward."""
        go = {8: self.tab.back, 9: self.tab.forward}.get(gesture.get_current_button())
        if go is not None:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            GLib.idle_add(lambda: self.tab.native is self and go() and False)

    def depth(self):
        return self.scroller.get_vadjustment().get_value() if self.scroller is not None else 0

    def scroll_down(self, to):
        """Where it was scrolled to before, as soon as it is long enough again."""
        tries = [60]  # frames

        def tick(*_):
            tries[0] -= 1
            at = self.scroller.get_vadjustment()
            if at.get_upper() - at.get_page_size() >= to - 1:
                at.set_value(to)
                return False
            return tries[0] > 0

        if to and self.scroller is not None:
            self.add_tick_callback(tick)

    def spot(self):
        """The address that brings one back to where this page is now."""
        return self.place

    @property
    def window(self):
        return self.tab.window

    @property
    def app(self):
        return self.tab.window.app

    def column(self, child, width=640):
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, vexpand=True)
        scroller.set_child(Adw.Clamp(maximum_size=width, tightening_threshold=width, child=child))
        self.scroller = scroller
        return scroller

    def focus_find(self):
        if self.find is not None:
            self.find.grab_focus()
            self.find.select_region(0, -1)

    def watch(self, things):
        """Fill the page again whenever `things` change."""
        self._watched.append(things)
        things.watchers.append(self._changed)

    def _changed(self):
        if self.get_mapped():
            self.fill()

    def gone(self):
        """The tab closed or went elsewhere."""
        for things in self._watched:
            things.watchers.remove(self._changed)
        self._watched.clear()
        cut(self)


class Listed(Page):
    """A heading with something at its end, a search field, and groups."""

    def __init__(self, tab, title, hint, *ends):
        super().__init__(tab)
        self.body = vbox("plate-column", 18)
        head = Gtk.Box(spacing=8)
        head.append(label(title, "plate-heading", hexpand=True))
        for e in ends:
            head.append(e)
        self.body.append(head)
        self.find = hunt(hint, lambda _t: self.fill())
        self.body.append(self.find)
        self.groups = vbox(spacing=18)
        self.body.append(self.groups)
        self.scroller = self.column(self.body)
        self.append(self.scroller)
        self.connect("map", lambda *_: self.fill())

    def empty(self):
        while (child := self.groups.get_first_child()) is not None:
            self.groups.remove(child)

    def group(self, name, *ends):
        box = vbox(spacing=6)
        head = Gtk.Box()
        head.append(label(name, "plate-group", hexpand=True))
        for e in ends:
            head.append(e)
        card = vbox("plate-card")
        card.set_overflow(Gtk.Overflow.HIDDEN)
        box.append(head)
        box.append(card)
        self.groups.append(box)
        return card

    def nothing(self, text):
        self.groups.append(label(text, "plate-nothing", wrap=True, halign=Gtk.Align.CENTER, justify=Gtk.Justification.CENTER))

    def words(self):
        """What is looked for."""
        return self.find.get_text().lower().split()

    def refill(self, fill):
        """fill() from nothing, and back to where it was scrolled."""
        at = self.scroller.get_vadjustment().get_value()
        self.empty()
        fill()
        GLib.idle_add(lambda: self.scroller.get_vadjustment().set_value(at) and False)

    def link(self, url, title, end=(), start=None, fn=None, **props):
        """An address in a card: a click opens it (or does fn), a middle click behind this page."""
        content = line(title or bare(url), bare(url), end, start)
        content.detail.set_wrap(False)
        content.detail.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        b = Gtk.Button(child=content, hexpand=True, **props)
        b.add_css_class("plate-row")
        b.connect("clicked", lambda _b: fn() if fn else self.window.open_tab(url, after=self.tab))
        if fn is None:
            aside = Gtk.GestureClick(button=2)
            aside.connect("released", lambda *_: self.window.open_tab(url, after=self.tab, select=False))
            b.add_controller(aside)
        return b


def letter(url, title):
    w = Gtk.Label(label=pin_letter(url, title) or "·", valign=Gtk.Align.CENTER)
    w.add_css_class("plate-letter")
    return w


def came(new, had, what):
    """What an import says it brought."""
    return f"{new:,} new {what}{'' if new == 1 else 's'}" + (f", {had:,} already here" if had else "")
