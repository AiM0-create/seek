"""A browser window: the tab column, and the page on a rounded card.

No title bar. The window's own buttons sit in the column's top corner; the
column folds away (Ctrl+S) and slides back out over the page from the edge.
"""

import time
from contextlib import contextmanager

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
from gi.repository import Adw, Gdk, GLib, GObject, Gtk, Pango, WebKit  # noqa: E402

from . import covers, groups, keys, motion, pages, pictures, shortcuts, storage  # noqa: E402
from .spaces import COLOURS  # noqa: E402
from .signin import SignIn  # noqa: E402
from .dusk import site as dusk_site  # noqa: E402
from .bar import AddressBar  # noqa: E402
from .column import Column  # noqa: E402
from .field import Field  # noqa: E402
from .findbar import FindBar  # noqa: E402
from .menu import Menu  # noqa: E402
from .peek import Peek  # noqa: E402
from .preview import Preview  # noqa: E402
from .scalebin import cut  # noqa: E402
from .split import Pair  # noqa: E402
from .switcher import Switcher  # noqa: E402
from .tab import Tab  # noqa: E402
from .timer import Timer  # noqa: E402
from .address import clean  # noqa: E402
from .names import address as shown_address  # noqa: E402
from .web import HERE, bare, base_domain, host_of  # noqa: E402

GAP = 8           # around the card
HOT_EDGE = 4      # the strip that brings a folded column out
GRACE_MS = 300    # before a folded column goes back, once the pointer has left
TOAST_MS = 2600
PICTURE_MS = 1000  # after the last change of tab: a picture taken during a glide drops a frame
LINK_MS = 120     # a link's address goes this long after the pointer has left it
DROP_EDGE = 120   # a tab dropped this close to the page's side opens beside it


def unplug(window):
    """Cut every signal handler and controller inside a closed window.

    Handlers on a child (a key controller, a button's lambda) hold the window
    through C, where the garbage collector cannot see: window -> child ->
    handler -> window. The window would never be freed. Once it is closed
    nothing needs them."""
    window.column.menu_button.set_create_popup_func(None)  # a callback kept in C
    todo = [window.get_child()]
    card, window._site_card = window._site_card, None
    if card is not None:
        if card.get_parent() is not None:
            card.unparent()
        todo.append(card)  # its rows' handlers close over it
    for c in list(window.observe_controllers()):  # the window's own: keys
        GObject.signal_handlers_destroy(c)
        window.remove_controller(c)
    for widget in todo:
        cut(widget)
    # A widget held by its parent has a Python wrapper that is never collected
    # (a root while C holds it), and the column's wrapper holds the tabs, which
    # hold the window: take the column out and let the tree go, so the
    # wrappers become garbage together with the window.
    col = window.column
    parent = col.get_parent()
    if parent is window.root:
        window.root.remove_overlay(col)
    elif parent is window.box:
        window.box.remove(col)
    window.set_content(None)


class BrowserWindow(Adw.ApplicationWindow):
    little = False  # little.py's: one link from another app

    def __init__(self, app, profile, space=None):
        super().__init__(application=app)
        self.app = app
        self.profile = profile
        self.space = space  # the one on screen (spaces.py); None in a private or little window
        self.parked = {}  # the other spaces' rows, by id: (tabs, which was in front)
        self.tabs = []
        self.active = None
        self.closing = False  # set once close-request is under way
        self.closed = []  # (record, index, space, group) for Ctrl+Shift+T
        self.folded = False
        self.column_shown = False  # a folded column, slid out over the page
        self._grace, self._picture_timer, self._toast_timer, self._link_timer = self._timers = [Timer() for _ in range(4)]
        self._fold_before_page_fullscreen = None
        self._site_card = None  # built the first time it's opened
        self.marks_bar = None  # as is this
        self.aside = None  # the panel for questions (aside.py), once it was opened
        self._mark_card = None  # while it's up
        self.set_default_size(1280, 820)
        self.set_title("Seek")
        self.add_css_class("seek-window")
        if profile.private:
            self.add_css_class("private")
        self._build()
        style = Adw.StyleManager.get_default()
        self._dark_handler = style.connect("notify::dark", lambda *_: self._follow_dark())
        self._follow_dark()
        if space is not None:
            app.spaces.watchers.append(self._spaces_changed)
            self._spaces_changed()
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        keys.connect("key-released", self._on_key_released)
        self.add_controller(keys)
        # A press anywhere but on the site card puts the card away. Only
        # watched: the press goes on to whatever it was for.
        press = Gtk.GestureClick(button=0)
        press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        press.connect("pressed", self._on_window_press)
        self.add_controller(press)
        self.connect("notify::is-active", lambda *_: self.is_active() or self._left())
        self.connect("close-request", self._on_close_request)

    # -- building --------------------------------------------------------------

    def _build(self):
        # root: an overlay over everything, where a folded column slides out.
        self.root = Gtk.Overlay()
        self.box = Gtk.Box()
        self.root.set_child(self.box)
        self.root.connect("get-child-position", self._column_position)

        self._build_column()
        self._build_card()
        self._build_drops()
        self.preview = Preview(self)
        self.root.add_overlay(self.preview)
        self.switcher = Switcher(self)
        self.root.add_overlay(self.switcher)
        self.signin = SignIn(self)

        self.set_content(self.root)
        self._place_column()
        self.show_bar(self.app.settings["address_bar"])
        self.show_marks(self.app.settings["bookmarks_bar"])

        # The hot edge and the grace for a folded column.
        edge = Gtk.EventControllerMotion()
        edge.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        edge.connect("motion", self._on_root_motion)
        edge.connect("leave", lambda *_: self._start_grace())
        self.root.add_controller(edge)
        self._edge = edge
        over = Gtk.EventControllerMotion()
        over.connect("enter", lambda *_: self._grace.stop())
        over.connect("leave", lambda *_: self._start_grace())
        self.column.add_controller(over)
        self._over_column = over

    def _build_column(self):
        self.column = Column(self.app.settings)
        heard = self.column.connect
        heard("notify::offset", lambda *_: self.folded and self.root.queue_allocate())
        heard("tab-activated", lambda _c, t: self.show_tab(t))
        heard("tab-closed", lambda _c, t: self.close_tab(t))
        heard("tab-moved", lambda _c, t, i, g: self._move_tab(t, i, g))
        heard("tab-to-group", lambda _c, t, g: self.put_in(t, g))
        heard("group-moved", lambda _c, g, t: self.move_group(g, t))
        heard("group-action", lambda _c, g, a: self._group_action(g, a))
        heard("fold", lambda _c: self.fold(not self.folded))
        heard("space", lambda _c, s: self.go_space(s))
        heard("space-step", lambda _c, step: self.step_space(step))
        heard("space-menu", lambda _c, s, b: self._space_menu(s, b))
        heard("space-new", lambda _c: self.new_space())
        heard("tab-to-space", lambda _c, t, s: self.move_to_space(t, s))
        heard("new-tab", lambda _c: self.field.open("new"))
        heard("tab-out", lambda _c, t: self.tear_off(t))
        heard("pin-hover", lambda _c, t: self.preview.over(t))
        heard("play-pause", lambda _c, t: self.play_pause(t))
        heard("tab-action", lambda _c, t, a: self._tab_action(t, a))
        heard("tab-card", lambda _c, t: self.open_site_card(t, self.column.anchor_for(t)))
        self.column.site_button.connect(
            "clicked", lambda b: self.open_site_card(self.active, b))
        self.main_pop = Menu()
        self.column.menu_button.set_popover(self.main_pop)
        self.column.menu_button.set_create_popup_func(lambda _b: self._fill_main_menu())

    def _build_card(self):
        """The page, and what floats over it."""
        self.card = Gtk.Overlay()
        self.card.add_css_class("card")
        self.card.set_overflow(Gtk.Overflow.HIDDEN)
        self.card.set_hexpand(True)
        self.card.set_vexpand(True)
        self._set_card_gap(GAP)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.empty = Gtk.Label(label="Ctrl+T to open a page")
        self.empty.add_css_class("placeholder")
        self.stack.add_named(self.empty, "empty")
        self.stack.set_vexpand(True)
        # Over a tab that is waking: its page as it was (covers.py).
        self.cover = covers.Cover()
        pages_ = Gtk.Overlay(child=self.stack, hexpand=True)
        pages_.add_overlay(self.cover)
        self.bar = AddressBar(self)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(self.bar)
        self.beside = Gtk.Box()  # the page, and the panel for questions
        self.beside.append(pages_)
        page.append(self.beside)
        self.card.set_child(page)

        self.progress = Gtk.ProgressBar()
        self.progress.add_css_class("loading-line")
        self.progress.set_valign(Gtk.Align.START)
        self.progress.set_can_target(False)
        self.progress.set_visible(False)
        self.card.add_overlay(self.progress)

        # A Peek covers the page; what Seek itself shows (the hovered link,
        # a toast, the find bar, the field) stacks above it.
        self.peek_panel = Peek(self)
        self.card.add_overlay(self.peek_panel)

        self.link_label = Gtk.Label()
        self.link_label.add_css_class("status-line")
        self.link_label.set_halign(Gtk.Align.START)
        self.link_label.set_valign(Gtk.Align.END)
        self.link_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.link_label.set_max_width_chars(90)
        self.link_label.set_can_target(False)
        self.link_label.set_visible(False)
        self.card.add_overlay(self.link_label)
        pointer = Gtk.EventControllerMotion()
        pointer.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        pointer.connect("motion", self._mind_the_link)
        self.card.add_controller(pointer)

        self.toast_label = Gtk.Label()
        self.toast_label.add_css_class("toast")
        self.toast_label.set_halign(Gtk.Align.CENTER)
        self.toast_label.set_valign(Gtk.Align.END)
        self.toast_label.set_margin_bottom(28)
        self.toast_label.set_can_target(False)
        self.toast_label.set_visible(False)
        self.card.add_overlay(self.toast_label)

        self.find_bar = FindBar(self)
        self.card.add_overlay(self.find_bar)

        self.field = Field(self)
        self.card.add_overlay(self.field)

    def _build_drops(self):
        """Where a tab dragged out of the column can go."""
        self.drop_hint = Gtk.Box(visible=False, can_target=False)
        self.drop_hint.add_css_class("drop-hint")
        self.card.add_overlay(self.drop_hint)
        drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        drop.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)  # before the page takes it for its own
        drop.connect("accept", lambda *_: self.column.dragging is not None)
        drop.connect("motion", self._on_card_drag)
        drop.connect("leave", lambda _t: self.drop_hint.set_visible(False))
        drop.connect("drop", self._on_card_drop)
        self.card.add_controller(drop)
        # Anywhere else in the window a dragged tab stays where it was.
        stay = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        stay.connect("accept", lambda *_: self.column.dragging is not None)
        stay.connect("drop", lambda *_: True)
        self.root.add_controller(stay)

    def show_bar(self, on):
        """The row above the page, or not (Settings, Appearance). With the
        tabs at the bottom it is there for the window's own buttons."""
        self.bar.set_visible(bool(on) or self.column.side == "bottom")
        self.bar.show(self.active)

    def _set_card_gap(self, gap):
        for side in ("top", "bottom", "start", "end"):
            getattr(self.card, f"set_margin_{side}")(gap)

    def _follow_dark(self):
        dark = Adw.StyleManager.get_default().get_dark()
        (self.add_css_class if dark else self.remove_css_class)("dark")

    # -- the column: its side, and folding -------------------------------------

    def _place_column(self):
        """Put the column in the box, on its side of the card."""
        col = self.column
        self.box.set_orientation(Gtk.Orientation.VERTICAL if col.across else Gtk.Orientation.HORIZONTAL)
        col.remove_css_class("over")
        if col.get_parent() is None:
            self.box.append(col)
        if self.card.get_parent() is None:
            self.box.append(self.card)
        self.box.reorder_child_after(col, None if col.side in ("left", "top") else self.card)
        if col.side == "bottom":
            self.bar.take_controls(col.controls, col.controls_end)

    def set_column_side(self, side):
        self.column.set_side(side)
        self.column.show_folded(self.folded)
        if self.column.side == "bottom":
            self.bar.take_controls(self.column.controls, self.column.controls_end)
        if not self.card.has_css_class("bare"):
            self.show_bar(self.app.settings["address_bar"])
        if self.folded:
            self.root.queue_allocate()
        else:
            self._place_column()

    def _column_position(self, root, child, rect):
        """Where a folded column sits: its offset past the window's edge."""
        if child is not self.column:
            return False
        col = self.column
        extent, off = col.extent, int(round(col.props.offset))
        far = col.side in ("right", "bottom")
        rect.x = rect.y = 0
        rect.width, rect.height = root.get_width(), root.get_height()
        if col.across:
            rect.y = rect.height - extent - off if far else off
            rect.height = extent
        else:
            rect.x = rect.width - extent - off if far else off
            rect.width = extent
        return True

    def fold(self, folded):
        """Folded, the card takes the whole window; the column waits off the
        edge and slides out over the page when the pointer pushes there."""
        folded = bool(folded)
        if folded == self.folded:
            return
        self.folded = folded
        col = self.column
        col.show_folded(folded)
        self._grace.stop()
        motion.cancel(col, "offset")
        self.column_shown = False
        if folded:
            self.box.remove(col)
            col.add_css_class("over")
            col.props.offset = -col.extent
            self.root.add_overlay(col)
            self._set_card_gap(GAP)
        else:
            self.root.remove_overlay(col)
            col.props.offset = 0
            self._place_column()
        self.app.save_soon()

    def _slide(self, out):
        self.column_shown = out
        to = 0 if out else -self.column.extent
        anim = motion.animate(self.column, motion.prop(self.column, "offset"), to, "out" if out else "in")
        if isinstance(anim, Adw.SpringAnimation):
            anim.set_clamp(True)  # past the edge would only open a gap there

    def _on_root_motion(self, ctrl, x, y):
        if not self.folded or not self._own_event(ctrl):
            return
        # How far the pointer is from the edge the column is at.
        side = self.column.side
        far = {"left": x, "right": self.root.get_width() - x, "top": y, "bottom": self.root.get_height() - y}[side]
        if not self.column_shown:
            if self.is_fullscreen():
                return
            if far <= HOT_EDGE:
                self._grace.stop()
                self._slide(True)
            return
        if far < self.column.extent:
            self._grace.stop()
        else:
            self._start_grace()

    def _start_grace(self):
        if self.folded and self.column_shown and not self._grace.running:
            self._grace.start(GRACE_MS, self._grace_over)

    def _grace_over(self):
        if not self.folded or not self.column_shown:
            return
        if self.site_card_open() or self.column.menu_button.get_active():
            self._start_grace()  # a menu is open
        else:
            self._slide(False)

    # -- tabs ------------------------------------------------------------------------

    def refresh_rows(self, animate=False):
        self.tabs = groups.arranged(groups.together(self.tabs))
        self.column.set_tabs(self.tabs, self.active, animate=animate)
        self.app.save_soon()

    def update_row(self, tab):
        if tab not in self.tabs:
            if self.space_of(tab) is not None:
                self._show_players()  # playing in another space
            return  # a peek's tab is not in the column
        self.column.update(tab)
        self._show_players()

    def _move_tab(self, tab, index, group=None):
        """`index`: its place among the others. The two of a split go together.
        `group`: the one it is in from now on; into a folder, it's pinned."""
        folder = group is not None and group.pinned
        if tab not in self.tabs or (tab.pinned and not folder):
            return
        if folder and not tab.pinned:
            self.separate(tab, refresh=False)
            tab.pinned, tab.home = True, tab.url
        for t in tab.both:
            t.group = group
        self.tabs = groups.put(self.tabs, tab, index)
        self.refresh_rows(animate=True)

    def _tab_action(self, tab, action):
        if action == "pin":
            self.toggle_pin(tab)
        elif action == "group-new":
            self.new_group(tab)
        elif action == "group-out":
            self.take_from_group(tab)
        elif action.startswith("group:"):
            group = next((g for g in groups.of(self.tabs) if g.id == action[6:]), None)
            if group is not None:
                self.put_in(tab, group)
        elif action.startswith("space:"):
            space = self.app.spaces.get(action[6:])
            if space is not None:
                self.move_to_space(tab, space)
        elif action == "duplicate":
            self.open_tab(tab.url, after=tab, select=False)
        elif action == "mute":
            if tab.view:
                tab.view.set_is_muted(not tab.view.get_is_muted())
        elif action == "sleep":
            if not self.on_screen(tab):
                tab.sleep()
        elif action == "beside":
            self.join(self.active, tab)
        elif action == "separate":
            self.separate(tab)
        elif action == "window":
            self.tear_off(tab)
        elif action == "close-below":
            self.close_below(tab)
        elif action == "close":
            self.close_tab(tab, really=True)
        elif action == "site-info":
            if tab is not self.active:
                self.select(tab)
            self.open_site_card(tab, self.column.anchor_for(tab))

    def _insert_tab(self, tab, after, pinned=False, select=False):
        pins = groups.pins(self.tabs)
        if pinned:
            idx = pins
        elif after is not None and after in self.tabs:
            idx = self.tabs.index(after) + 1
            # Links opened from one tab line up after it, in the order opened.
            while idx < len(self.tabs) and getattr(self.tabs[idx], "opener", None) is after:
                idx += 1
            tab.opener = after
            if not after.pinned:
                tab.group = after.group
            idx = max(idx, pins)
        else:
            idx = len(self.tabs)
        self.tabs.insert(idx, tab)
        self.stack.add_named(tab.page, str(id(tab)))
        if select:
            self._leave(self.active)
            self.active = tab  # so the rows place the highlight on it at once

    def adopt_tab(self, tab, after=None):
        """Take a tab that already has its page (a kept peek, a tab from
        another window) into the column."""
        away = self.space_of(after) if after is not None else None
        if away is None and self.space is not None and tab.profile is not self.profile:
            # A page can't change its sign-ins: to a space that has the same.
            self.go_space(self.app.spaces.using(tab.profile.key)[0])
        tab.move_to(self)
        if away is not None:
            self._insert_away(tab, after)
            return tab
        self._insert_tab(tab, after, select=True)
        self.refresh_rows(animate=self.get_mapped())
        self.select(tab, column=False)
        return tab

    def open_tab(self, url, after=None, select=True, pinned=False, title="", state=None, home=None, lazy=False,
                 refresh=True, left=None):
        """A new tab. refresh=False leaves the column as it is, for a caller
        adding many tabs (a restored session) that refreshes it once after."""
        tab = Tab(self, url=url or "", title=title, pinned=pinned, state=state, home=home)
        if after is not None and self.space_of(after) is not None:
            tab.profile = after.profile
            self._insert_away(tab, after)
            if url:
                self.app.shield.when_ready(lambda: tab.alive and tab.view is None and tab.load(url))
            return tab
        if left:
            tab.last_active = tab.left = left
        self._insert_tab(tab, after, pinned, select)
        if refresh:
            self.refresh_rows(animate=self.get_mapped())
        if lazy:
            # After the window is shown: asking starts the network session.
            GLib.idle_add(self._favicon_for_sleeping, tab)
        elif url:
            # Not for a tab closed while the rules were loading.
            self.app.shield.when_ready(lambda: tab.alive and tab.view is None and tab.load(url))
        if select:
            self.select(tab, column=False)
        return tab

    def open_page(self, page):
        """One of Seek's own pages ("history", or its address): the tab that
        has it, or a new one. One of each in a window."""
        url = page if page.startswith(pages.SCHEME) else pages.SCHEME + page
        kind = pages.kind_of(url)
        for t in self.tabs:
            if kind and pages.kind_of(t.url) == kind:
                self.select(t)
                return t
        return self.open_tab(url)

    def open_here(self, url):
        """In the tab in front; in a new one from a pin, or with none."""
        tab = self.active
        if tab is None or tab.pinned:
            return self.open_tab(url, after=tab)
        tab.load(url)
        self.select(tab)
        return tab

    def open_group(self, name, sites):
        """[(url, title)] as a new group: the first in front, the others
        asleep until they are looked at."""
        group = groups.Group(name[:groups.MOST] or "Group", self._free_colour())
        tabs = [self.open_tab(url, select=False, title=title, lazy=i > 0, refresh=False) for i, (url, title) in enumerate(sites)]
        for t in tabs:
            t.group = group
        self.refresh_rows(animate=self.get_mapped())
        self.select(tabs[0])
        return group

    def favicon(self, profile, url, got):
        """got(texture) if the site's icon is known."""
        if profile.private or not url.startswith(("http://", "https://")):
            return
        try:
            db = profile.session.get_website_data_manager().get_favicon_database()
        except (AttributeError, GLib.Error):
            return
        if db is None:
            return

        def found(db, res):
            try:
                texture = db.get_favicon_finish(res)
            except GLib.Error:
                return
            if texture is not None:
                got(texture)

        db.get_favicon(url, None, found)

    def _favicon_for_sleeping(self, tab):
        def got(texture):
            if tab.favicon is None:
                tab.favicon = texture
                self.update_row(tab)

        if tab in self.tabs:
            self.favicon(tab.profile, tab.url, got)

    def select(self, tab, column=True):
        if self.closing or tab not in self.tabs:
            return
        prev = self.active
        self.active = tab
        tab.last_active = time.time()
        if prev is not None and prev is not tab:
            self._leave(prev)
            self.update_row(prev)
        self.preview.hide()
        if tab.asleep and tab is not self.cover.of:
            self.cover.lay(tab)
        elif tab is not self.cover.of:
            self.cover.lift()
        for t in tab.both:
            t.ahead = 0.0
            self.app.load_queue.shown(id(t))
            if t.asleep and (t.state or t.url):
                self.app.shield.when_ready(lambda t=t: t.alive and t.wake())
        self._unhush(tab)
        if tab.pair is not None:
            tab.pair.queue_allocate()
            self.stack.set_visible_child(tab.pair)
        else:
            self.stack.set_visible_child(tab.page)
        if column:
            self.column.select(tab)
        self.update_row(tab)
        self.tab_changed(tab)
        self.update_progress(tab)
        self.find_bar.again()
        if tab.view and not self.field.get_visible():
            tab.view.grab_focus()
        self.app.save_soon()

    def close_tab(self, tab, really=False, remember=True):
        if self.closing:
            return  # the window is going: its tabs are let go, not closed one by one
        if tab is self.peek_panel.tab:
            self.peek_panel.close()  # a page in the peek closed itself
            return
        if tab not in self.tabs:
            self._close_away(tab)
            return
        if tab.floating:
            # Its video goes back into the tab first, without bringing the
            # tab to the front: the tab is going (or a pin is put down).
            self.app.unfloat(bring_back=False)
        if tab.pinned and not really:
            # A pin isn't closed by Ctrl+W: it's put down, and goes home next time.
            if tab.view:
                tab._drop_view(tab.view)
            tab.release()
            if tab.home and tab.home != tab.url:
                tab.title = ""  # that was another page's
            tab.url, tab.state = tab.home or tab.url, None
            tab.picture = None
            self.update_row(tab)
            others = [t for t in self.tabs if not t.pinned]
            if others and tab is self.active:
                self.select(others[0])
            return
        if remember:
            self.closed.append((tab.session_record(), self.tabs.index(tab), self.space, tab.group))
            self.closed = self.closed[-30:]
        self._remove(tab, close=True)

    def take_out(self, tab):
        """Give a tab up, with its page as it is, for another window to adopt."""
        if tab.floating:
            self.app.unfloat(bring_back=False)
        tab.close_dialogs()
        self._remove(tab, close=False)
        tab.group = None  # its group stays here

    def _remove(self, tab, close):
        partner = tab.pair.other(tab) if tab.pair is not None else None
        self.separate(tab, refresh=False)
        covers.forget(tab)
        if tab is self.cover.of:
            self.cover.lift()
        i = self.tabs.index(tab)
        self.tabs.remove(tab)
        for t in self.tabs:
            if getattr(t, "opener", None) is tab:
                t.opener = None
        if close:
            tab.release()  # its place in the load queue
            tab.let_go()
        self.stack.remove(tab.page)
        if tab is self.active:
            self.active = None
            opener = getattr(tab, "opener", None)
            nxt = partner if partner is not None else opener if opener in self.tabs else (self.tabs[min(i, len(self.tabs) - 1)] if self.tabs else None)
            self.active = nxt
            self.refresh_rows(animate=True)
            if nxt:
                self.select(nxt, column=False)
            else:
                self._show_nothing()
                self._emptied()
            return
        self.refresh_rows(animate=True)

    def _show_nothing(self):
        self.stack.set_visible_child(self.empty)
        self.tab_changed(None)
        self.update_progress(None)

    def _emptied(self):
        self.field.open("new")

    def tear_off(self, tab):
        """The tab in a new window, its page as it is."""
        if tab not in self.tabs or len(self.tabs) < 2 or tab.pinned:
            return
        new = self.app.empty_window(self.profile.private, self.space)
        new.set_default_size(self.get_width(), self.get_height())
        self.take_out(tab)
        new.adopt_tab(tab)
        new.present()

    def _leave(self, tab):
        """The tab goes out of sight: from now on it's idle. It's pictured
        once no other has been chosen for a moment; the Ctrl+Tab cards ask
        for the pictures this skips."""
        if tab is None:
            return
        tab.last_active = tab.left = time.time()

        def picture():
            if tab in self.tabs and tab.alive and not self.on_screen(tab):
                pictures.take(tab, lambda: pictures.forget(self.tabs))

        self._picture_timer.start(PICTURE_MS, picture)

    def _left(self):
        """The window isn't the one in use any more."""
        self.close_site_card()
        self.signin.close()
        self.switcher.stop()
        self.preview.hide()

    # -- spaces -------------------------------------------------------------------------

    def all_tabs(self):
        """Every tab of the window, its other spaces' too."""
        return [*self.tabs, *(t for row in self.parked.values() for t in row[0])]

    def space_of(self, tab):
        """The id of the space `tab` is parked in; None for one on screen."""
        return next((id for id, row in self.parked.items() if tab in row[0]), None)

    def row_of(self, space):
        return self.tabs if space.id == self.space else self.parked.get(space.id, ([], None))[0]

    def _swap(self, space):
        """Another space's row and sign-ins in place of these, with nothing drawn."""
        self.parked[self.space] = (self.tabs, self.active)
        self.tabs, self.active = self.parked.pop(space.id, ([], None))
        self.space, self.profile = space.id, self.app.profile_named(space.profile)

    @contextmanager
    def in_space(self, space):
        """For filling a row that stays out of sight."""
        back = self.app.spaces.get(self.space)
        self._swap(space)
        try:
            yield
        finally:
            self._swap(back)

    def go_space(self, space, side=None):
        """Show a space. Its tabs are as they were left: awake, playing.
        `side`: where its row comes in from, 1 the right."""
        if space is None or self.closing or self.space in (None, space.id):
            return
        order = [s.id for s in self.app.spaces.list]
        if side is None:
            side = 1 if order.index(space.id) > order.index(self.space) else -1
        self.peek_panel.close(animate=False)
        self.field.close()
        self._left()
        self.find_bar.close()
        self._leave(self.active)
        self._swap(space)
        self._spaces_changed()
        self.refresh_rows()
        self.column.slide_in(side)
        for t in self.tabs:
            if t.asleep and t.favicon is None:
                GLib.idle_add(self._favicon_for_sleeping, t)
        if self.active is not None:
            self.select(self.active)
        else:
            self.cover.lift()
            self._show_nothing()
            self.field.open("new")
        self._show_players()

    def step_space(self, step):
        """The next space, or the one before; False past the ends."""
        spaces = self.app.spaces.list
        i = next((n for n, s in enumerate(spaces) if s.id == self.space), None)
        if i is None or not 0 <= i + step < len(spaces):
            return False
        self.go_space(spaces[i + step], step)
        return True

    def show_tab(self, tab):
        """The tab in front, in whichever space it is."""
        away = self.space_of(tab)
        if away is not None:
            tabs, _active = self.parked[away]
            self.parked[away] = (tabs, tab)
            self.go_space(self.app.spaces.get(away))
        else:
            self.select(tab)

    def new_space(self):
        from .spaces_page import edit
        edit(self)

    def _space_menu(self, space, button):
        from . import spaces_page
        pop = Menu()
        pop.item("Edit…", lambda: spaces_page.edit(self, space))
        if self.app.spaces.several:
            pop.item("Delete…", lambda: spaces_page.delete(self, space))
        pop.item("All Spaces", lambda: self.open_page("spaces"))
        pop.set_parent(button)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def _spaces_changed(self):
        """The buttons at the column's foot, and the colour of the chrome."""
        spaces = self.app.spaces
        self.column.set_spaces(spaces.list if spaces.several else [], self.space)
        if self.marks_bar is not None and self.marks_bar.get_visible():
            self.marks_bar.follow(self.profile.bookmarks)
        here = spaces.get(self.space)
        for i in range(1, len(COLOURS)):
            (self.add_css_class if here is not None and here.colour == i else self.remove_css_class)(f"wash-{i}")

    def move_to_space(self, tab, space):
        """A tab, with its page where the sign-ins are the same; else its
        address is opened there anew."""
        if tab not in self.tabs or space.id == self.space:
            return
        same = tab.profile is self.app.profile_named(space.profile)
        self.separate(tab, refresh=False)
        if same:
            pinned = tab.pinned
            self.take_out(tab)
        else:
            record = tab.session_record()
            pinned = tab.pinned
            self._remove(tab, close=True)
        with self.in_space(space):
            if same:
                self._insert_tab(tab, None, pinned)
            else:
                tab = self.open_tab(record["url"], select=False, pinned=pinned, title=record["title"], home=record["home"],
                                    lazy=True, refresh=False)
            if self.active is None:
                self.active = tab
        self.app.save_soon()
        self.toast(f"Moved to {space.name}")

    def _insert_away(self, tab, after):
        """A tab opened by one in another space stays there, out of sight."""
        away = self.app.spaces.get(self.space_of(after))
        with self.in_space(away):
            self._insert_tab(tab, after)
        self.app.save_soon()

    def _close_away(self, tab):
        """A page in another space closed itself."""
        away = self.space_of(tab)
        if away is None:
            return
        if tab.floating:
            self.app.unfloat(bring_back=False)
        self.separate(tab, refresh=False)
        covers.forget(tab)
        tabs, active = self.parked[away]
        i = tabs.index(tab)
        tabs.remove(tab)
        if active is tab:
            active = tabs[min(i, len(tabs) - 1)] if tabs else None
        self.parked[away] = (tabs, active)
        tab.release()
        tab.let_go()
        self.stack.remove(tab.page)
        self.app.save_soon()

    def drop_space(self, space):
        """The space is being deleted: its tabs close."""
        if self.space is None:
            return
        if self.space == space.id:
            if not self.step_space(-1):
                self.step_space(1)
        for t in list(self.row_of(space)):
            self._close_away(t)
        self.parked.pop(space.id, None)
        self.closed = [c for c in self.closed if c[2] != space.id]

    # -- groups and folders --------------------------------------------------------------

    def new_group(self, tab=None):
        """Ask for a name, then put the tab in a group (a pin: in a folder)."""
        tab = tab or self.active
        if tab not in self.tabs:
            return None
        from .group_edit import edit
        pinned = tab.pinned
        colour = self._free_colour()

        def done(name, colour):
            if tab in self.tabs and tab.pinned == pinned:
                self.put_in(tab, groups.Group(name, colour, pinned))

        return edit(self, "Folder" if pinned else "Group", None, done, colour)

    def _free_colour(self):
        used = [g.colour for g in groups.of(self.tabs)]
        return min(range(1, len(COLOURS)), key=used.count)

    @staticmethod
    def _site(tab):
        host = host_of(tab.url) if tab.url.startswith(("http://", "https://")) else ""
        return base_domain(host)[:groups.MOST] if host else None

    def group_by_site(self):
        """The loose tabs of each site with two or more, in a group of its own."""
        found = groups.by_site(self.tabs, self._site)
        for name, group, tabs in found:
            group = group or groups.Group(name, self._free_colour())
            for t in tabs:
                for x in t.both:  # the two of a split stay together
                    x.group = group
        if found:
            self.refresh_rows(animate=True)
            n = sum(len(tabs) for *_, tabs in found)
            self.toast(f"{n} tab{'' if n == 1 else 's'} in {len(found)} group{'' if len(found) == 1 else 's'}")
        else:
            self.toast("No two loose tabs are on the same site")

    def ungroup_all(self):
        for t in self.tabs:
            if not t.pinned:
                t.group = None
        self.refresh_rows(animate=True)

    def open_from(self, url, tab, select=False):
        """A link of `tab`'s page in a new tab, in a group with it if that is wanted."""
        if self.app.settings["group_links"] and tab in self.tabs and not tab.pinned and tab.group is None:
            name = self._site(tab)
            if name:
                group = groups.Group(name, self._free_colour())
                for t in tab.both:
                    t.group = group
        return self.open_tab(url, after=tab, select=select)

    def put_in(self, tab, group):
        """The tab goes last in the group."""
        if tab not in self.tabs or tab.group is group:
            return
        rest = [t for t in self.tabs if t is not tab]
        last = next((i for i in range(len(rest) - 1, -1, -1) if rest[i].group is group), None)
        if last is None:  # a new group: where the tab is
            self._move_tab(tab, self.tabs.index(tab), group)
        else:
            self._move_tab(tab, last + 1, group)

    def take_from_group(self, tab):
        """Out of its group, to just after it."""
        if tab in self.tabs and tab.group is not None:
            self.tabs = groups.put_out(self.tabs, tab)
            self.refresh_rows(animate=True)

    def move_group(self, group, before):
        """The whole group, to where the tab `before` is, or its group; None: last."""
        if before is not None and (before.group is group or before.pinned != group.pinned):
            return
        if group not in groups.of(self.tabs) or (before is None and group.pinned):
            return
        self.tabs = groups.moved(self.tabs, group, before)
        self.refresh_rows(animate=True)

    def _group_action(self, group, action):
        members = [t for t in self.tabs if t.group is group]
        if not members:
            return
        if action == "fold":
            group.collapsed = not group.collapsed
            self.refresh_rows(animate=True)
        elif action == "edit":
            from .group_edit import edit

            def done(name, colour):
                group.name, group.colour = name, colour
                self.refresh_rows()

            edit(self, group.word, group, done)
        elif action == "ungroup":
            for t in members:
                t.group = None
            self.refresh_rows(animate=True)
        elif action == "close":
            if self.active in members:
                # Go elsewhere first, or each one closed would wake the next.
                i = self.tabs.index(members[-1]) + 1
                other = next((t for t in [*self.tabs[i:], *reversed(self.tabs[:i])] if t.group is not group), None)
                if other is not None:
                    self.select(other)
            for t in sorted(members, key=lambda t: t is self.active):
                self.close_tab(t, really=True)

    # -- side by side ------------------------------------------------------------------

    def on_screen(self, tab):
        return self.active is not None and tab in self.active.both

    def join(self, first, second, ratio=0.5, select=True):
        """Show two tabs side by side. False if they can't be."""
        if first is second or any(t not in self.tabs for t in (first, second)):
            return False
        if first.pinned or second.pinned:
            self.toast("A pinned tab can't be shown beside another")
            return False
        for t in (first, second):
            self.separate(t, refresh=False)
        for t in (first, second):
            self.stack.remove(t.page)
        first.pair = second.pair = pair = Pair(self, (first, second), ratio)
        self.stack.add_named(pair, f"pair-{id(pair)}")
        # Lined up after the tab in front, whichever of them that is.
        lead = second if second is self.active else first
        other = pair.other(lead)
        other.group = lead.group
        self.tabs.remove(other)
        self.tabs.insert(self.tabs.index(lead) + 1, other)
        if select:
            self.refresh_rows(animate=self.get_mapped())
            self.select(lead if lead is self.active else second)
        return True

    def separate(self, tab, refresh=True):
        """Take a split apart: two tabs again."""
        pair = tab.pair
        if pair is None:
            return
        pair.take_apart()
        for t in pair.tabs:
            t.pair = None
            self.stack.add_named(t.page, str(id(t)))
        if self.active in pair.tabs:
            self.stack.set_visible_child(self.active.page)
        self.stack.remove(pair)
        if refresh:
            self.refresh_rows(animate=True)
            self.update_row(pair.other(tab))

    def open_beside(self, url, tab):
        """A new tab beside `tab`, or just a new one where it can't be."""
        if tab not in self.tabs or tab.pinned:
            return self.open_tab(url, after=tab)
        new = self.open_tab(url, after=tab, select=False)
        self.join(tab, new)
        self.select(new)
        return new

    def _drop_side(self, x):
        """Which side of the page a tab dropped at x would open on, or None."""
        tab, width = self.column.dragging, self.card.get_width()
        a = self.active
        if tab is None or a is None or tab is a or tab.pinned or a.pinned or tab not in self.tabs or a.pair is not None:
            return None
        band = min(DROP_EDGE, width * 0.4)
        return "left" if x < band else "right" if x > width - band else None

    def _on_card_drag(self, _target, x, _y):
        side = self._drop_side(x)
        self.drop_hint.set_visible(side is not None)
        if side is not None:
            self.drop_hint.set_halign(Gtk.Align.START if side == "left" else Gtk.Align.END)
            self.drop_hint.set_size_request(self.card.get_width() // 2, -1)
            self.card.queue_allocate()
        return Gdk.DragAction.MOVE

    def _on_card_drop(self, _target, _value, x, _y):
        side, tab = self._drop_side(x), self.column.dragging
        self.drop_hint.set_visible(False)
        if side is not None:
            self.join(*((tab, self.active) if side == "left" else (self.active, tab)))
        return True

    # -- what plays out of sight ---------------------------------------------------------

    def _show_players(self):
        playing = []
        for t in self.all_tabs():
            sound = t.view is not None and t.view.is_playing_audio()
            if not sound and not t.halted:
                t.sounding = 0.0
            elif not t.sounding:
                t.sounding = time.time()
            if t.sounding and not self.on_screen(t):
                playing.append(t)
        playing.sort(key=lambda t: t.sounding, reverse=True)
        self.column.set_players(playing)

    def play_pause(self, tab):
        if tab.view is None:
            return
        if tab.halted:
            if not tab.hushed:
                tab.run("__seek.play()")
            self._unhush(tab)
        else:
            tab.halted = True

            def paused(val):
                # Nothing to pause that can be reached (a player in a frame): quiet, then.
                if tab.halted and tab.view is not None and (val is None or not val.to_double()):
                    tab.hushed = True
                    tab.view.set_is_muted(True)

            tab.run("__seek.pause()", paused)
        self._show_players()

    def _unhush(self, tab):
        if tab.hushed and tab.view is not None:
            tab.view.set_is_muted(False)
        tab.halted = tab.hushed = False

    def close_below(self, tab):
        if tab not in self.tabs:
            return
        i = self.tabs.index(tab)
        for t in list(self.tabs[i + 1:]):
            if not t.pinned:
                self.close_tab(t)

    def reopen_closed(self):
        if not self.closed:
            return
        rec, i, space, group = self.closed.pop()
        if space != self.space:
            self.go_space(self.app.spaces.get(space))  # with the sign-ins it had
        tab = self.open_tab(rec["url"], select=False, title=rec["title"], state=rec["state"], lazy=True)
        self.tabs = groups.put(self.tabs, tab, i)
        if group is not None and not group.pinned:
            tab.group = group  # back again with its first tab, if it had gone
        self._leave(self.active)
        self.active = tab
        self.refresh_rows(animate=True)
        self.select(tab, column=False)

    def toggle_pin(self, tab):
        self.separate(tab, refresh=False)
        tab.pinned = not tab.pinned
        tab.group = None
        tab.home = tab.url if tab.pinned else None
        self.tabs.remove(tab)
        self.tabs.insert(groups.pins(self.tabs), tab)
        self.refresh_rows(animate=True)
        self.toast("Pinned" if tab.pinned else "Unpinned")

    def move_active(self, step):
        t = self.active
        if not t or t.pinned:
            return
        order = groups.stepped(self.tabs, t, step)
        if order is not None:
            self.tabs = order
            self.refresh_rows(animate=True)

    def cycle(self, step):
        if not self.tabs:
            return
        i = self.tabs.index(self.active) if self.active in self.tabs else 0
        self.select(self.tabs[(i + step) % len(self.tabs)])

    def tab_changed(self, tab):
        if tab is not None and tab not in self.tabs:
            if tab is self.peek_panel.tab:
                self.peek_panel.update()
            elif self.space_of(tab) is not None:
                self.app.save_soon()
            return
        if tab is not None:
            self.update_row(tab)
        if tab is not self.active:
            return
        self.bar.show(tab)
        if tab is None:
            self.set_title("Seek")
            self.column.set_site("", False)
            return
        self.set_title(tab.title or bare(tab.url) or "New Tab")
        self.column.set_site(tab.url, tab.safe or tab.url.startswith("file://"))
        self.app.save_soon()

    def update_progress(self, tab):
        if tab is not None and tab not in self.tabs:
            return
        if tab is not self.active:
            return
        self.bar.show(tab)
        if tab is not None and tab.loading and tab.progress < 1.0:
            self.progress.set_fraction(max(0.08, tab.progress))
            self.progress.set_visible(True)
        else:
            self.progress.set_visible(False)

    def show_link(self, uri):
        self._link_timer.stop()
        if uri and self.app.settings["status_line"]:
            self.link_label.set_label(bare(shown_address(uri[:400])))
            self.link_label.set_visible(True)
        elif self.link_label.get_visible():
            self._link_timer.start(LINK_MS, self._hide_link)

    def _hide_link(self):
        self.link_label.set_visible(False)
        self.link_label.set_halign(Gtk.Align.START)

    def _mind_the_link(self, _ctrl, x, y):
        """The link's address steps aside when the pointer comes to it."""
        label = self.link_label
        if not label.get_visible() or label.get_halign() != Gtk.Align.START:
            return
        ok, b = label.compute_bounds(self.card)
        if ok and x < b.get_x() + b.get_width() + 24 and y > b.get_y() - 24:
            label.set_halign(Gtk.Align.END)
            self.card.queue_allocate()  # which places it; the label alone wouldn't move

    def page_came(self, tab, after=0):
        """The tab's page has something to show, or never will."""
        covers.forget(tab)
        if tab is self.cover.of:
            self.cover.lift(after)

    def toast(self, text):
        self.toast_label.set_label(text)
        self.toast_label.set_visible(True)
        self._toast_timer.start(TOAST_MS, self.toast_label.set_visible, False)

    def peek(self, uri, from_tab):
        self.peek_panel.open(uri, from_tab)

    def page_tab(self):
        """The tab the page shortcuts act on: the Peek's while one is open."""
        return self.peek_panel.tab if self.peek_panel.is_open() else self.active

    def open_find(self):
        tab = self.page_tab()
        if tab is not None and tab.native is not None:
            tab.native.focus_find()
        else:
            self.find_bar.open()

    def set_blocking(self, host, on):
        self.app.shield.set_allowed(host, not on)
        for t in list(self.app.tabs_on(host)):  # a copy: nothing may shift under the loop
            t.rebuild_view()
        self.tab_changed(self.active)
        self.toast(f"Blocking {'on' if on else 'off'} for {host}")

    def toggle_dusk(self, tab=None):
        """Darken the site this tab is on, or leave it as it was made."""
        tab = tab or self.page_tab()
        dusk = self.app.dusk
        host = tab and tab.view is not None and dusk_site(tab.url)
        if not host:
            return
        if not dusk.active:
            self.toast("Pages are darkened while Seek is dark" if self.app.settings["darken_pages"]
                       else "Dark pages are off: Settings, Appearance")
            return
        on = not tab.darkened
        dusk.choose(tab, on)
        self.toast(f"{host} is darkened" if on else f"{host} is left as it was made")

    def _fill_main_menu(self):
        menu = self.main_pop
        menu.empty()
        menu.item("New Window", lambda: self.app.new_window(), "Ctrl+N")
        menu.item("New Private Window", lambda: self.app.new_window(private=True), "Ctrl+Shift+N")
        if self.space is not None:
            menu.item("New Space…", self.new_space)
        menu.item("Collapse Tabs" if not self.folded else "Show Tabs", lambda: self.fold(not self.folded), "Ctrl+S")
        menu.item("Group Tabs by Site", self.group_by_site, "Ctrl+Alt+S")
        if any(not g.pinned for g in groups.of(self.tabs)):
            menu.item("Ungroup All Tabs", self.ungroup_all)
        menu.line()
        menu.item("History", lambda: self.open_page("history"), "Ctrl+H")
        menu.item("Downloads", lambda: self.open_page("downloads"), "Ctrl+J")
        menu.item("Bookmarks", lambda: self.open_page("bookmarks"), "Ctrl+Shift+O")
        menu.item("Boards", lambda: self.open_page("boards"), "Ctrl+Shift+E")
        menu.item("Passwords", lambda: self.open_page("passwords"))
        menu.item("Bookmark This Page", self.bookmark, "Ctrl+Shift+D")
        menu.item("Bookmark All Tabs…", self.bookmark_all)
        menu.item("Save to a Board…", self.save_to_board, "Ctrl+Shift+S")
        menu.item("Ask About This Page", self.show_aside, "Ctrl+Shift+A")
        menu.item("Settings", lambda: self.open_page("settings"), "Ctrl+,")
        menu.line()
        menu.item("Keyboard Shortcuts", self.show_shortcuts, "Ctrl+?")
        menu.item("Quit", self.app.quit_all, "Ctrl+Q")

    def show_shortcuts(self):
        return shortcuts.show(self)

    # -- page actions ---------------------------------------------------------------

    def toggle_reader(self, tab=None):
        tab = tab or self.page_tab()
        if not tab or not tab.view:
            return
        if tab.reading:
            tab.reading = False
            tab.view.reload()
            return

        def done(val):
            if val is not None and val.to_boolean():
                tab.reading = True
                self.app.dusk.let_go(tab)  # the reader has a dark look of its own
            else:
                self.toast("Couldn't find an article on this page")

        tab.run((HERE / "reader.js").read_text(), done)

    def start_hiding(self, tab=None):
        tab = tab or self.page_tab()
        if tab and tab.view:
            self.app.picking = tab
            tab.run("__seek.picker()")
            tab.view.grab_focus()

    def bookmark(self, tab=None):
        """Keep the page in the bookmarks, and show its card (marks.py)."""
        tab = tab or self.page_tab()
        if tab is None or not tab.url.startswith(("http://", "https://", "file://")):
            return
        from .marks import save_card
        self.close_site_card()
        if self._mark_card is not None:
            self._mark_card.popdown()  # the keys again: the card goes
            return None
        self._mark_card = card = save_card(self, tab)
        if card is not None:
            card.connect("closed", lambda _p: setattr(self, "_mark_card", None))
        return card

    def save_to_board(self, tab=None, picture="", link=""):
        """The page, or a picture or link of it, on a board (pin.py)."""
        tab = tab or self.page_tab()
        if tab is None:
            return None
        from .pin import save_card
        self.close_site_card()
        return save_card(self, tab, picture, link)

    def bookmark_all(self):
        from .marks import save_tabs
        return save_tabs(self)

    def show_marks(self, on):
        """The bookmarks bar above the page, made the first time it's on."""
        if on and self.marks_bar is None:
            from .marks import MarksBar
            self.marks_bar = MarksBar(self)
            self.bar.get_parent().insert_child_after(self.marks_bar, self.bar)
        if self.marks_bar is not None:
            self.marks_bar.set_visible(bool(on))
            self.marks_bar.follow(self.profile.bookmarks if on else None)

    def show_aside(self, on=None):
        """The panel that asks a model about the page: shown, put away, or the other of the two."""
        shown = self.aside is not None and self.aside.get_visible()
        if (on := not shown if on is None else on) == shown:
            return
        if on:
            if self.aside is None:
                from .aside import Aside
                self.aside = Aside(self)
                self.beside.append(self.aside)
            self.aside.set_visible(True)
            self.aside.focus()
        else:
            self.aside.set_visible(False)
            tab = self.page_tab()
            if tab is not None and tab.view is not None:
                tab.view.grab_focus()

    def copy_url(self, tab=None):
        tab = tab or self.page_tab()
        if tab and tab.url:
            self.get_display().get_clipboard().set(tab.url)
            self.toast("Address copied")

    def copy_clean(self, url=None):
        """The address without what only tells the site who shared it."""
        tab = self.page_tab()
        url = url or (tab.url if tab is not None else "")
        if url:
            self.get_display().get_clipboard().set(clean(url))
            self.toast("Clean link copied")

    def zoom(self, step, tab=None):
        """Zoom the page in or out by `step`, or back to 100% for 0. The
        site keeps it: its pages open at it (zoom.json)."""
        tab = tab or self.page_tab()
        v = tab and tab.view
        if not v:
            return
        z = 1.0 if step == 0 else storage.ZoomStore.clamp(v.get_zoom_level() + step)
        v.set_zoom_level(z)
        self.profile.zoom.set(host_of(v.get_uri() or tab.url), z)
        self.toast(f"{int(round(z * 100))}%")

    def print_page(self, tab=None):
        """The page's print dialog (WebKit's, over this window)."""
        tab = tab or self.page_tab()
        if tab is None or tab.view is None:
            return
        WebKit.PrintOperation.new(tab.view).run_dialog(self)

    # -- the site card ---------------------------------------------------------------

    @property
    def site_card(self):
        if self._site_card is None:
            from .sitecard import SiteCard  # built the first time it's opened, not at launch
            self._site_card = SiteCard(self)
        return self._site_card

    def site_card_open(self):
        return self._site_card is not None and self._site_card.is_open()

    def open_site_card(self, tab=None, anchor=None):
        """The site card for `tab` (the page shortcuts' tab when None),
        hanging from `anchor` (its row, its pin, the site at the column's
        foot) or from where the tab is. Again for the same tab, it goes."""
        tab = tab or self.page_tab()
        if self.closing or tab is None or not tab.url or tab.native is not None:
            return False
        card = self.site_card
        if card.is_open():
            again = card.tab is tab
            card.close()
            if again:
                return False
        card.open(tab, *card.place(tab, anchor))
        return True

    def close_site_card(self):
        if self.site_card_open():
            self._site_card.close()

    def _own_event(self, controller):
        """Whether the event `controller` is handling happened on this
        window itself, not in a popover over it (the site card's events go
        through the window's controllers too)."""
        event = controller.get_current_event() if controller is not None else None
        return event is None or event.get_surface() is self.get_surface()

    def _on_window_press(self, gesture, _n, x, y):
        card = self._site_card
        if card is None or not card.is_open():
            return
        if not self._own_event(gesture):
            return  # inside the card (or another popover): not an outside click
        if card.anchor_hit(self.pick(x, y, Gtk.PickFlags.DEFAULT)):
            return  # what opened it: its own click toggles it
        card.close()

    def page_fullscreen(self, on, tab=None):
        """A page (a video) asked for the whole screen: no column, no gap."""
        if tab is not None and tab.pair is not None:
            tab.pair.solo = tab if on else None
            tab.pair.queue_allocate()
        if on:
            if self._fold_before_page_fullscreen is None:
                self._fold_before_page_fullscreen = self.folded
            self.fold(True)
            self.card.add_css_class("bare")
            self.show_aside(False)
            self.bar.set_visible(False)
            self.show_marks(False)
            self._set_card_gap(0)
            self.fullscreen()
        else:
            self.card.remove_css_class("bare")
            self.show_bar(self.app.settings["address_bar"])
            self.show_marks(self.app.settings["bookmarks_bar"])
            self._set_card_gap(GAP)
            self.unfullscreen()
            was = self._fold_before_page_fullscreen
            self._fold_before_page_fullscreen = None
            self.fold(bool(was))
        return False

    # -- keys ---------------------------------------------------------------------------

    def _on_key(self, _ctrl, keyval, _code, state):
        return keys.pressed(self, keyval, state)

    def _on_key_released(self, _ctrl, keyval, _code, _state):
        if keyval in (Gdk.KEY_Control_L, Gdk.KEY_Control_R) and self.switcher.active:
            self.switcher.take()

    def _on_close_request(self, *_):
        self.closing = True  # nothing re-enters close_tab, select or a wake from here
        self._left()
        self.signin.gone()
        if self.marks_bar is not None:
            self.marks_bar.follow(None)
            self.marks_bar.more.set_create_popup_func(None)  # a callback kept in C
        if self.aside is not None:
            self.aside.gone()
        if self.space is not None and self._spaces_changed in self.app.spaces.watchers:
            self.app.spaces.watchers.remove(self._spaces_changed)
        self.peek_panel.close(animate=False)
        # A closed window keeps the widget that had the focus (a page's view)
        # and, through its handlers, everything that view points back to.
        self.set_focus(None)
        self.cover.lift()
        for timer in self._timers:
            timer.stop()
        if self._dark_handler:
            Adw.StyleManager.get_default().disconnect(self._dark_handler)
            self._dark_handler = None
        # The app saves the session first, while every tab still has its view
        # and history; then the tabs give back their load slots for good.
        self.app.window_closing(self)
        self._let_go_of_tabs()
        if isinstance(self, Gtk.Widget):
            GLib.idle_add(lambda: (unplug(self), False)[1])  # after the close has finished
        return False

    def _let_go_of_tabs(self):
        """Free each tab's place in the app's shared load queue (running or
        waiting) and stop its page, so a closed window holds no slots."""
        for tab in self.all_tabs():
            if tab.pair is not None:
                self.separate(tab, refresh=False)
        running = self.app.load_queue.running
        # Waiting tabs leave the queue first, so a slot freed by one of this
        # window's running tabs never starts another of its own.
        tabs = sorted(self.all_tabs(), key=lambda t: id(t) in running)
        for tab in tabs:
            tab.release()
        for tab in tabs:
            tab.let_go()
