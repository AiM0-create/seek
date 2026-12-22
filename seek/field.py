"""The field: one place to type an address, a search, or an open tab's name.

Nothing typed here goes anywhere until Return: completions come only from
your own history and open tabs."""

import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango  # noqa: E402

from . import motion  # noqa: E402
from .pages import kind_of  # noqa: E402
from .scalebin import ScaleBin  # noqa: E402
from .web import address_for, bare, host_of  # noqa: E402

WIDTH = 560

_ICONS = {
    "tab": "view-paged-symbolic",
    "search": "system-search-symbolic",
    "go": "go-next-symbolic",
    "history": "document-open-recent-symbolic",
}


class Field(Gtk.Box):
    # The settle spring overshoots 1.0, which opacity refuses: fade clamps.
    @GObject.Property(type=float, default=1.0)
    def fade(self):
        return self._fade

    @fade.setter
    def fade(self, value):
        self._fade = value
        self.set_opacity(max(0.0, min(1.0, value)))

    @property
    def window(self):
        return self._window()

    def __init__(self, window):
        # Field is the overlay child: placed 48 from the top, centred, and
        # faded in. Inside it a ScaleBin scales the visible box.
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._fade = 1.0
        self._window = weakref.ref(window)  # the window owns this widget: a strong ref is a cycle through C
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.START)
        self.set_margin_top(48)
        self.set_size_request(WIDTH, -1)
        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._box.add_css_class("field")
        self._bin = ScaleBin(self._box)
        super().append(self._bin)
        self.mode = "go"  # go: this tab; new: a new tab; tabs: open tabs only
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Search or enter address")
        self.entry.add_css_class("field-entry")
        self.entry.connect("changed", self._on_changed)
        self.entry.connect("activate", lambda *_: self._activate(self.list.get_selected_row()))
        keys = Gtk.EventControllerKey()
        # Before the text inside the entry sees Up/Down/Escape.
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.entry.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", self._on_focus_out)
        self.entry.add_controller(focus)
        self._box.append(self.entry)
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self.list.add_css_class("field-list")
        self.list.connect("row-activated", lambda _l, row: self._activate(row))
        self._box.append(self.list)
        self._completing = False
        self._last_typed = ""
        self.set_visible(False)

    def open(self, mode="go"):
        self.mode = mode
        tab = self.window.active
        text = tab.url if mode == "go" and tab and tab.url else ""
        self.entry.set_placeholder_text("Find an open tab" if mode == "tabs" else "Search or enter address")
        self._completing = True
        self.entry.set_text(text)
        self._completing = False
        self._last_typed = ""
        if not self.get_visible():
            self._enter()
        self.entry.grab_focus()
        self.entry.select_region(0, -1)
        self._fill(text if mode == "tabs" else "")

    def _enter(self):
        # Fade and scale in; a re-open while shown never comes through here.
        if motion.reduced():
            self.fade = 1.0
            self._bin.set_property("scale", 1.0)
            self.set_visible(True)
            return
        self.fade = 0.0
        self._bin.set_property("scale", 0.96)
        self.set_visible(True)
        motion.animate(self, motion.prop(self, "fade"), 1.0, "settle", start=0.0)
        motion.animate(self._bin, motion.prop(self._bin, "scale"), 1.0, "settle", start=0.96)

    def close(self):
        if not self.get_visible():
            return
        motion.cancel(self, "fade")
        motion.cancel(self._bin, "scale")
        self.set_visible(False)
        peek = self.window.peek_panel
        tab = peek.tab if peek.is_open() else self.window.active
        if tab and tab.view:
            tab.view.grab_focus()

    def _has_focus(self):
        focus = self.window.get_focus()
        return focus is not None and (focus is self or focus.is_ancestor(self))

    def _on_focus_out(self, *_):
        # Clicking elsewhere in the window puts it away; switching to another
        # app and back leaves it where it was.
        def check():
            if self.window.is_active() and not self._has_focus():
                self.close()
            return False

        GLib.timeout_add(120, check)

    def _rows(self):
        rows, i = [], 0
        while (row := self.list.get_row_at_index(i)) is not None:
            rows.append(row)
            i += 1
        return rows

    def _on_key(self, _ctrl, keyval, _code, state):
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            rows = self._rows()
            if not rows:
                return True
            cur = self.list.get_selected_row()
            i = rows.index(cur) if cur in rows else -1
            i = (i + (1 if keyval == Gdk.KEY_Down else -1)) % len(rows)
            self.list.select_row(rows[i])
            return True
        if keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Delete):
            self._last_typed = ""  # deleting: don't complete back what was just removed
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.ALT_MASK:
            row = self.list.get_selected_row()
            if row and row.target:
                self.mode = "new"
                self._activate(row)
            return True
        return False

    def _on_changed(self, entry):
        if self._completing:
            return
        text = entry.get_text()
        growing = len(text) > len(self._last_typed) and text.startswith(self._last_typed)
        self._last_typed = text
        self._fill(text, complete=growing)

    def _row(self, kind, title, subtitle, target):
        row = Gtk.ListBoxRow()
        row.kind, row.target = kind, target
        box = Gtk.Box(spacing=10)
        box.add_css_class("field-row")
        box.append(Gtk.Image.new_from_icon_name(_ICONS[kind]))
        t = Gtk.Label(label=title, xalign=0, hexpand=True)
        t.set_ellipsize(Pango.EllipsizeMode.END)
        box.append(t)
        if subtitle:
            s = Gtk.Label(label=subtitle, xalign=1)
            s.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            s.set_max_width_chars(36)
            s.add_css_class("dim")
            box.append(s)
        row.set_child(box)
        return row

    def _fill(self, text, complete=False):
        self.list.remove_all()
        rows = []
        q = text.strip().lower()
        settings = self.window.app.settings
        # Open tabs, in every window.
        for w in self.window.app.windows:
            for tab in w.tabs:
                if tab is self.window.active and self.mode != "tabs":
                    continue
                hay = (tab.title + " " + tab.url).lower()
                if (not q and self.mode == "tabs") or (q and all(word in hay for word in q.split())):
                    rows.append(("tab", tab.display_title, "Switch to tab", tab))
        if self.mode == "tabs":
            rows = rows[:12]
        else:
            rows = rows[:3]
            if q:
                url, is_search = address_for(text, settings)
                hist = self.window.app.history.search(text)
                # Finish the address from history, as you type it.
                if complete and hist and not is_search and " " not in text:
                    first = bare(hist[0][0])
                    if first.lower().startswith(q) and len(first) > len(q):
                        cut = first.split("/", 1)[0] if "/" not in q else first
                        if len(cut) > len(q):
                            self._completing = True
                            self.entry.set_text(text + cut[len(text):])
                            self.entry.select_region(len(text), -1)
                            self._completing = False
                            url, is_search = address_for(cut, settings)
                top = []
                if is_search:
                    engine = settings["search_engine"]
                    engine = host_of(engine) if "://" in engine else {"duckduckgo": "DuckDuckGo"}.get(engine, engine.title())
                    top.append(("search", f"Search for “{text.strip()}”", engine, url))
                else:
                    top.append(("go", bare(url), "", url))
                seen = {url}
                for u, t in hist:
                    if u not in seen:
                        rows.append(("history", t or bare(u), bare(u), u))
                        seen.add(u)
                if not is_search:
                    rows.append(("search", f"Search for “{text.strip()}”", "", settings.search_url(text.strip())))
                rows = top + rows
        for kind, title, sub, target in rows[:10]:
            self.list.append(self._row(kind, title, sub, target))
        first = self.list.get_row_at_index(0)
        if first:
            self.list.select_row(first)
        self.list.set_visible(bool(rows))

    def _activate(self, row):
        text = self.entry.get_text().strip()
        w = self.window
        if row is None:
            if not text:
                return self.close()
            url, _ = address_for(text, w.app.settings)
            kind, target = "go", url
        else:
            kind, target = row.kind, row.target
        if w.peek_panel.is_open():
            w.peek_panel.close(animate=False)  # going somewhere from the field: the Peek goes
        self.close()
        if kind == "tab":
            target.window.present()
            target.window.select(target)
            return
        if kind_of(target) is not None:
            w.open_page(target)
            return
        if self.mode == "new" or w.active is None or (w.active.pinned and host_of(target) != host_of(w.active.home or "")):
            w.open_tab(target, select=True)
        else:
            tab = w.active
            tab.load(target)
            w.select(tab)
        if not w.profile.private and kind == "go":
            w.app.history.visit(target, "", typed=True)
