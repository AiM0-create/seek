"""Ctrl+F: a word looked for in the page in front, the Peek's while one is open."""

import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gdk, Gtk, WebKit  # noqa: E402

MOST = 1000  # matches counted

# WebKit marks every match yellow and the one you are at in the palest grey.
HERE = """(() => { const s = window.__seekHere = window.__seekHere || new CSSStyleSheet();
s.replaceSync('::selection{background:#ff9632 !important;color:#000 !important}');
document.adoptedStyleSheets = [...document.adoptedStyleSheets.filter((x) => x !== s), s]; })()"""
GONE = "if (window.__seekHere) document.adoptedStyleSheets = document.adoptedStyleSheets.filter((x) => x !== window.__seekHere)"


class FindBar(Gtk.Box):
    def __init__(self, window):
        super().__init__(spacing=4, halign=Gtk.Align.END, valign=Gtk.Align.START, margin_top=10, margin_end=12, visible=False)
        self._window = weakref.ref(window)
        self.add_css_class("find-bar")
        self.entry = Gtk.SearchEntry()
        self.entry.set_size_request(220, -1)
        self.entry.connect("search-changed", lambda e: self.find(e.get_text()))
        self.entry.connect("activate", lambda *_: self.step(1))
        self.entry.connect("next-match", lambda *_: self.step(1))
        self.entry.connect("previous-match", lambda *_: self.step(-1))
        self.entry.connect("stop-search", lambda *_: self.close())
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.entry.add_controller(keys)
        self.count = Gtk.Label()
        self.count.add_css_class("dim")
        self.append(self.entry)
        self.append(self.count)
        for icon, fn in (("go-up-symbolic", lambda: self.step(-1)), ("go-down-symbolic", lambda: self.step(1)),
                         ("window-close-symbolic", self.close)):
            b = Gtk.Button.new_from_icon_name(icon)
            b.add_css_class("flat")
            b.connect("clicked", lambda _b, fn=fn: fn())
            self.append(b)

    def _view(self):
        tab = self._window().page_tab()
        return tab.view if tab is not None else None

    def _mark(self, script):
        tab = self._window().page_tab()
        if tab is not None:
            tab.run(script)

    def open(self):
        self.set_visible(True)
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def close(self):
        if not self.get_visible():
            return
        self.set_visible(False)
        v = self._view()
        if v is not None:
            v.get_find_controller().search_finish()
            self._mark(GONE)
            v.grab_focus()

    def again(self):
        """Another page is in front: the same word there."""
        if self.get_visible():
            self.find(self.entry.get_text())

    def find(self, text):
        v = self._view()
        if v is None:
            return
        fc = v.get_find_controller()
        if not text:
            fc.search_finish()
            self._mark(GONE)
            self.count.set_label("")
            return
        how = WebKit.FindOptions.CASE_INSENSITIVE | WebKit.FindOptions.WRAP_AROUND
        fc.count_matches(text, how, MOST)
        fc.search(text, how, MOST)
        self._mark(HERE)

    def step(self, by):
        v = self._view()
        if v is not None:
            fc = v.get_find_controller()
            (fc.search_next if by > 0 else fc.search_previous)()

    def counted(self, n):
        self.count.set_label("No matches" if not n else f"{n} match{'es' if n != 1 else ''}")

    def _on_key(self, _ctrl, keyval, _code, state):
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.SHIFT_MASK:
            self.step(-1)
            return True
        return False
