"""The field: one place to type an address, a search, or an open tab's name.

Nothing typed here goes anywhere until Return: completions come only from
your own history and open tabs."""

import time
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import address  # noqa: E402
from .pages import kind_of  # noqa: E402
from .scalebin import ScaleBin  # noqa: E402
from .web import address_for, bare, host_of, pin_letter  # noqa: E402

WIDTH = 560
INSET = 7  # from the box's edge to its text field, when it lies over the bar

_ICONS = {
    "tab": "view-paged-symbolic",
    "search": "system-search-symbolic",
    "go": "go-next-symbolic",
    "history": "document-open-recent-symbolic",
    "bookmark": "user-bookmarks-symbolic",
    "command": "preferences-system-symbolic",
}
PLACES = 5         # bookmarks and history rows, at most
COMMANDS = 4       # rows of Seek's own, at the end
SWITCHER = 6       # tabs listed by Ctrl+K before anything is typed


class Field(Gtk.Box):
    @property
    def window(self):
        return self._window()

    def __init__(self, window):
        # Field is the overlay child: placed 48 from the top, centred, and
        # faded in. Inside it a ScaleBin scales the visible box.
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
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
        line = Gtk.Box()
        self.chip = Gtk.Label(valign=Gtk.Align.CENTER, visible=False)
        self.chip.add_css_class("field-chip")
        self.hint = Gtk.Label(valign=Gtk.Align.CENTER, visible=False)
        self.hint.add_css_class("field-hint")
        self.entry.set_hexpand(True)
        for part in (self.chip, self.entry, self.hint):
            line.append(part)
        self._box.append(line)
        self.site = None  # searched instead of the web, while its chip is shown
        self.home = Gtk.Grid(column_homogeneous=True, column_spacing=8, row_spacing=8, visible=False)
        self.home.add_css_class("field-home")
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self.list.add_css_class("field-list")
        self.list.connect("row-activated", lambda _l, row: self._activate(row))
        self._box.append(self.list)
        self._box.append(self.home)
        self._erasing = False
        self._placed, self._following = None, 0
        self._completing = False
        self._last_typed = ""
        self.set_visible(False)

    def open(self, mode="go"):
        if mode == "tabs" and self.get_visible() and self.mode == "tabs":
            self._step(1)  # Ctrl+K again: the next one down
            return
        self.mode = mode
        tab = self.window.active
        text = tab.url if mode == "go" and tab and tab.url else ""
        self._set_site(None)
        self._completing = True
        self.entry.set_text(text)
        self._completing = False
        self._last_typed = ""
        self._place()
        self.follow()
        if not self.get_visible():
            self.set_visible(True)
            self._bin.come_in()
        self.entry.grab_focus()
        self.entry.select_region(0, -1)
        self._fill("")

    def follow(self):
        """Keep to the bar's address while the window settles: a new one has
        no size yet, and the bar's buttons come and go."""
        until = time.monotonic() + 1

        def frame(_w, _clock):
            spot = self._spot()
            if spot != self._placed:
                self._place()
            on = self.get_visible() and time.monotonic() < until
            if not on:
                self._following = 0
            return on

        if not self._following:
            self._following = self.add_tick_callback(frame)

    def _spot(self):
        on_nothing = self.mode == "new" and self.window.active is None  # no page behind it: no second box
        return self.window.bar.address_spot() if self.mode == "go" or on_nothing else None

    def _place(self):
        """In the middle, near the top; or over the bar's own address, when
        that is what is being edited."""
        spot = self._placed = self._spot()
        if spot is None:
            self.remove_css_class("in-bar")
            self.set_halign(Gtk.Align.CENTER)
            self.set_margin_start(0)
            self.set_margin_top(48)
            self.set_size_request(WIDTH, -1)
        else:
            x, y, width = spot
            self.add_css_class("in-bar")
            self.set_halign(Gtk.Align.START)
            self.set_margin_start(max(0, x - INSET))
            self.set_margin_top(max(0, y - INSET))
            self.set_size_request(width + 2 * INSET, -1)

    def _set_site(self, site):
        self.site = site
        self.chip.set_visible(site is not None)
        if site is not None:
            self.chip.set_label(site.name)
        self.entry.set_placeholder_text(
            f"Search {site.name}" if site else "Find an open tab" if self.mode == "tabs" else
            "Open beside this page" if self.mode == "beside" else "Search or enter address")

    def _typed(self):
        """What was typed, without the ending filled in after it."""
        text, chosen = self.entry.get_text(), self.entry.get_selection_bounds()
        return text[:chosen[0]] if chosen and chosen[1] == len(text) and chosen[0] else text

    def _offered_site(self):
        if self.mode == "tabs" or self.site is not None:
            return None
        return address.site_for(self._typed(), self.window.profile.history.visits)

    def close(self):
        if not self.get_visible():
            return
        self._bin.settle()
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
            if self.window is not None and self.window.is_active() and not self._has_focus():
                self.close()
            return False

        GLib.timeout_add(120, check)

    def _step(self, by):
        rows = self._rows()
        if rows:
            cur = self.list.get_selected_row()
            i = rows.index(cur) if cur in rows else -1
            self.list.select_row(rows[(i + by) % len(rows)])

    def _rows(self):
        rows, i = [], 0
        while (row := self.list.get_row_at_index(i)) is not None:
            rows.append(row)
            i += 1
        return rows

    def _on_key(self, _ctrl, keyval, _code, state):
        self._erasing = keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Delete)  # what was just removed isn't completed back
        if keyval == Gdk.KEY_Escape or keyval == Gdk.KEY_BackSpace and not self.entry.get_text():
            if self.site is not None:
                self._set_site(None)
                self._fill(self.entry.get_text())
                return True
            if keyval == Gdk.KEY_Escape:
                self.close()
            return keyval == Gdk.KEY_Escape
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            self._step(1 if keyval == Gdk.KEY_Down else -1)
            return True
        if keyval == Gdk.KEY_Tab and not state & Gdk.ModifierType.CONTROL_MASK:
            site = self._offered_site()
            if site is not None:
                self._set_site(site)
                self._completing = True
                self.entry.set_text("")
                self._completing = False
                self._last_typed = ""
                self._fill("")
            else:
                self._step(1)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & (
                Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.CONTROL_MASK):
            # Alt: in a new tab; Ctrl: in one behind this.
            row = self.list.get_selected_row()
            if row and row.target:
                self.mode = "new"
                self._activate(row, behind=bool(state & Gdk.ModifierType.CONTROL_MASK))
            return True
        return False

    def _on_changed(self, entry):
        if self._completing:
            return
        text = entry.get_text()
        growing = not self._erasing and len(text) > len(self._last_typed) and text.startswith(self._last_typed)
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

    def _tabs(self, words):
        """Open tabs, in every window, the last used first."""
        w = self.window
        found = [t for x in w.app.windows if x.profile.private == w.profile.private for t in x.all_tabs() if t is not w.active
                 and all(word in f"{t.title} {t.url}".lower() for word in words)]
        found.sort(key=lambda t: t.last_active, reverse=True)
        return [("tab", t.display_title, "Switch to tab", t) for t in found]

    def _commands(self, typed):
        """(the one named in full, those with a word starting so)."""
        from . import settings_index
        from .settings_page import SECTIONS
        w = self.window
        named = [
            ("Settings", lambda: w.open_page("settings")), ("History", lambda: w.open_page("history")),
            ("Downloads", lambda: w.open_page("downloads")), ("Bookmarks", lambda: w.open_page("bookmarks")),
            ("Passwords", lambda: w.open_page("passwords")),
            ("Spaces", lambda: w.open_page("spaces")), ("New Space", w.new_space),
            ("Bring Things Over", lambda: w.open_page("import")), ("New Window", lambda: w.app.new_window()),
            ("New Private Window", lambda: w.app.new_window(private=True)),
            ("Closed Tabs", lambda: w.open_page("closed")), ("Keyboard Shortcuts", w.show_shortcuts),
        ] + [(f"Settings › {name}", lambda i=i: w.open_page("settings").native.go(i))
             for i, (name, _icon, _groups) in enumerate(SECTIONS)] + [
            (f"Space › {s.name}", lambda s=s: w.go_space(s)) for s in w.app.spaces.list
            if w.space is not None and s.id != w.space]
        exact = [("command", n, "", fn) for n, fn in named if n.lower() == typed]
        near = [("command", n, "", fn) for n, fn in named if len(typed) > 1 and n.lower() != typed and all(
            any(part.startswith(word) for part in n.lower().split()) for word in typed.split())]
        rows = [r for _n, _i, groups in SECTIONS for _g, rows in groups for r in rows]
        near += [("command", f"Settings › {rows[i].title}", "", lambda t=rows[i].title: w.open_page("settings").native.find.set_text(t))
                 for i in settings_index.named([(r.title, r.name()) for r in rows], typed)]
        return exact, near[:COMMANDS]

    def _search_name(self):
        engine = self.window.app.settings["search_engine"]
        return host_of(engine) if "://" in engine else {"duckduckgo": "DuckDuckGo"}.get(engine, engine.title())

    def _fill(self, text, complete=False):
        self.list.remove_all()
        app = self.window.app
        typed = text.strip()
        q = typed.lower()
        if self.mode == "tabs":
            rows = self._tabs(q.split())[:12 if q else SWITCHER]
            if q:
                url, is_search = address_for(text, app.settings)
                rows.append(("search", f"Search for “{typed}”", self._search_name(), url) if is_search
                            else ("go", bare(url), "", url))
        elif self.site is not None:
            rows = [("search", f"Search {self.site.name} for “{typed}”", "", self.site.url(typed))] if q else []
            rows += [("history", words, self.site.name, self.site.url(words))
                     for words in self.window.profile.history.searches(self.site, typed, 3 if q else 5) if words != typed]
        elif q:
            rows = self._places(text, typed, q, complete)
        else:
            rows = []
        for kind, title, sub, target in rows:
            self.list.append(self._row(kind, title, sub, target))
        first = self.list.get_row_at_index(0)
        if first:
            self.list.select_row(first)
        self.list.set_visible(bool(rows))
        site = self._offered_site()
        self.hint.set_visible(site is not None)
        if site is not None:
            self.hint.set_label(f"Tab to search {site.name}")
        self._fill_home(self.mode in ("new", "beside") and not q and self.site is None)

    def _places(self, text, typed, q, complete):
        app = self.window.app
        url, is_search = address_for(text, app.settings)
        hist = self.window.profile.history.search(text)
        # Finish the address from history, as it is typed.
        if complete and hist and " " not in text and "://" not in text:
            whole = bare(hist[0][0]).rstrip("/")
            if whole.lower().startswith(q):
                cut = whole.split("/", 1)[0] if "/" not in q else whole
                found = hist[0][0] if cut == whole else address_for(cut, app.settings)[0]
                if len(cut) > len(q) and address.parse(cut):
                    self._completing = True
                    self.entry.insert_text(cut[len(text):], len(text))
                    self.entry.select_region(len(text), -1)
                    self._completing = False
                    url, is_search = found, False
                elif cut.lower() == q and not is_search:
                    url = found
        exact, commands = self._commands(q)
        if is_search:
            site = address.keyword(typed)
            top = [("search", f"Search {site[0].name} for “{site[1]}”" if site else f"Search for “{typed}”",
                    "" if site else self._search_name(), url)]
        else:
            top = [("go", bare(url), "", url)]
        places, seen = [], {bare(url).rstrip("/")}
        found = [("bookmark", u, t) for u, t in self.window.profile.bookmarks.search(text, 3)] + [("history", u, t) for u, t in hist]
        for kind, u, t in found:
            if bare(u).rstrip("/") not in seen and len(places) < PLACES:
                seen.add(bare(u).rstrip("/"))
                places.append((kind, t or bare(u), bare(u), u))
        rows = exact + top + self._tabs(q.split())[:3] + places
        if not is_search:
            rows.append(("search", f"Search for “{typed}”", "", app.settings.search_url(typed)))
        return rows + commands

    def _fill_home(self, on):
        """The bookmarks folder named Home, as tiles, under an empty field."""
        while (child := self.home.get_first_child()) is not None:
            self.home.remove(child)
        sites = self.window.profile.bookmarks.home() if on else []
        for i, n in enumerate(sites):
            box = Gtk.Box(spacing=8)
            letter = Gtk.Label(label=pin_letter(n["url"], n["title"]) or "·", valign=Gtk.Align.CENTER)
            letter.add_css_class("home-letter")
            box.append(letter)
            name = Gtk.Label(label=n["title"] or bare(n["url"]).split("/", 1)[0], xalign=0, hexpand=True)
            name.set_ellipsize(Pango.EllipsizeMode.END)
            box.append(name)
            b = Gtk.Button(child=box, tooltip_text=bare(n["url"]))
            b.add_css_class("home-tile")
            b.connect("clicked", lambda _b, u=n["url"]: self._go("history", u))
            self.home.attach(b, i % 4, i // 4, 1, 1)
        self.home.set_visible(bool(sites))

    def _activate(self, row, behind=False):
        text = self.entry.get_text().strip()
        w = self.window
        if row is None:
            if not text:
                return self.close()
            url, _ = address_for(text, w.app.settings)
            kind, target = "go", url
        else:
            kind, target = row.kind, row.target
        self._go(kind, target, behind)

    def _go(self, kind, target, behind=False):
        w = self.window
        beside = w.active if self.mode == "beside" else None
        if w.peek_panel.is_open():
            w.peek_panel.close(animate=False)  # going somewhere from the field: the Peek goes
        self.close()
        if kind == "tab":
            if beside is not None and w.join(beside, target):
                return
            target.window.present()
            target.window.show_tab(target)
            return
        if kind == "command":
            target()
            return
        if kind_of(target) is not None:
            w.open_page(target)
            return
        if beside is not None:
            w.open_beside(target, beside)
        elif self.mode == "new" or w.active is None or (w.active.pinned and host_of(target) != host_of(w.active.home or "")):
            w.open_tab(target, select=not behind)
        else:
            tab = w.active
            tab.load(target)
            w.select(tab)
        if not w.profile.private and kind == "go":
            w.profile.history.visit(target, "", typed=True)
