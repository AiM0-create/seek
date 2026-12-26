"""A browser window: the tab column, and the page on a rounded card.

No title bar. The window's own buttons sit in the column's top corner; the
column folds away (Ctrl+S) and slides back out over the page from the edge.
"""

import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
from gi.repository import Adw, Gdk, GLib, GObject, Gtk, Pango  # noqa: E402

from . import covers, dock, dots, groups, keys, motion, pages, pictures, shortcuts, weigh  # noqa: E402
from .signin import SignIn  # noqa: E402
from .dusk import site as dusk_site  # noqa: E402
from .bar import AddressBar  # noqa: E402
from .column import Column  # noqa: E402
from .ease import Lens  # noqa: E402
from .field import Field  # noqa: E402
from .findbar import FindBar  # noqa: E402
from .menu import Menu  # noqa: E402
from .peek import Peek  # noqa: E402
from .preview import Preview  # noqa: E402
from .scalebin import cut  # noqa: E402
from .switcher import Switcher  # noqa: E402
from .tab import Tab  # noqa: E402
from .timer import Timer  # noqa: E402
from .names import address as shown_address  # noqa: E402
from .window_page import PageActions  # noqa: E402
from .window_rows import Rows  # noqa: E402
from .web import bare  # noqa: E402

GAP = 8           # around the card
HOT_EDGE = 4      # the strip that brings a folded column out at once
NEAR_EDGE = 14    # a little further in from a side, and it comes once the pointer stays;
DOCK_MS = 120     # against the screen's edge, before the tabs step clear of a dock there
NEAR_MS = 40     # at the top or bottom, anywhere the tabs will be: short of a dock on that edge
TOWARDS = 110     # heading for the tabs' edge this near it, and this fast (px/ms), brings them out before it's reached
FAST = 0.5
PAST_MS = 1200    # they wait this long for a pointer that overshot, onto the desktop's own bar
GRACE_MS = 300    # before a folded column goes back, once the pointer has left
TOAST_MS = 2600
OFFER_MS = 8000
PICTURE_MS = 1000  # after the last change of tab: a picture taken during a glide drops a frame
LINK_MS = 120     # a link's address goes this long after the pointer has left it


def unplug(window):
    """Cut every signal handler and controller inside a closed window.

    Handlers on a child (a key controller, a button's lambda) hold the window
    through C, where the garbage collector cannot see: window -> child ->
    handler -> window. The window would never be freed. Once it is closed
    nothing needs them."""
    for button in (window.column.menu_button, window.bar.more):
        button.set_create_popup_func(None)  # a callback kept in C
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


class BrowserWindow(Rows, PageActions, Adw.ApplicationWindow):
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
        self.touched = 0.0  # when the pointer was last pressed or a key was, here
        self._came_from_afar = False  # the pointer has been away from the tabs' edge since they were collapsed
        self.column_shown = False  # a folded column, slid out over the page
        self._grace, self._picture_timer, self._toast_timer, self._link_timer, self._near, self._dock = \
            self._timers = [Timer() for _ in range(6)]
        self._was = None  # the pointer's last (distance from the tabs' edge, time, speed towards it)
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
        self._active_handler = self.connect("notify::is-active", lambda *_: self.is_active() or (self._left(), self._lower()))
        self.connect("close-request", self._on_close_request)

    # -- building --------------------------------------------------------------

    def _build(self):
        # root: an overlay over everything, where a folded column slides out.
        self.root = Lens()
        self.box = Gtk.Grid()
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
        self.show_bar()
        self.show_marks(self.app.settings["bookmarks_bar"])

        # The hot edge and the grace for a folded column.
        edge = Gtk.EventControllerMotion()
        edge.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        edge.connect("motion", self._on_root_motion)
        edge.connect("leave", lambda *_: self._pointer_left())
        self.root.add_controller(edge)
        self._edge = edge
        over = Gtk.EventControllerMotion()
        over.connect("enter", lambda *_: self._grace.stop())
        over.connect("leave", lambda *_: self._start_grace())
        self.column.add_controller(over)
        self._over_column = over
        dots.watch(self.column.controls, self.root)
        self._lift = dock.Lift(self.column)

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
        heard("tab-in", lambda _c, tab_id, onto: self._tab_in(tab_id, onto))
        heard("tab-out", lambda _c, t: self.tear_off(t))
        heard("tab-rest", lambda _c, t: self._weigh(t))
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
        self.empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, valign=Gtk.Align.CENTER)
        if self.profile.private:
            self.empty.append(Gtk.Label(label="Private window", css_classes=["empty-title"]))
            self.empty.append(Gtk.Label(label="History, cookies and sign-ins from here are gone once you close it.\n"
                                        "Downloads and bookmarks stay, and sites can still see you.",
                                        css_classes=["empty-words"], justify=Gtk.Justification.CENTER, wrap=True))
        self.empty_go = go = Gtk.Button(label="Search or enter address", halign=Gtk.Align.CENTER, tooltip_text="New Tab (Ctrl+T)", css_classes=["empty-go"])
        go.connect("clicked", lambda _b: self.field.open("new"))
        self.empty.append(go)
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

        self.toast_box = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=28, visible=False)
        self.toast_box.add_css_class("toast")
        self.toast_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.toast_box.append(self.toast_label)
        self.card.add_overlay(self.toast_box)

        self.find_bar = FindBar(self)
        self.card.add_overlay(self.find_bar)

        self.field = Field(self)
        for prop in ("default-width", "maximized"):
            self.connect(f"notify::{prop}", lambda w, _p: w.field.get_visible() and w.field.follow())
        self.card.add_overlay(self.field)

    def _build_drops(self):
        """Where a tab dragged out of the column can go."""
        self.drop_hint = Gtk.Box(visible=False, can_target=False)
        self.drop_hint.add_css_class("drop-hint")
        self.card.add_overlay(self.drop_hint)
        drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        drop.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)  # before the page takes it for its own
        drop.connect("accept", lambda *_: self._dragged() is not None)
        drop.connect("motion", self._on_card_drag)
        drop.connect("leave", lambda _t: self.drop_hint.set_visible(False))
        drop.connect("drop", self._on_card_drop)
        self.card.add_controller(drop)
        # Anywhere else in the window a dragged tab stays where it was.
        stay = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        stay.connect("accept", lambda *_: self._dragged() is not None)
        stay.connect("drop", lambda _t, tab_id, _x, _y: self._tab_in(tab_id) or True)
        self.root.add_controller(stay)
        # Escape takes the drag out of the window too, but at the very moment it ends.
        inside, self._drag_left = Gtk.DropControllerMotion(), None
        inside.connect("enter", lambda *_: setattr(self, "_drag_left", None))
        inside.connect("leave", lambda *_: setattr(self, "_drag_left", time.monotonic()))
        self.root.add_controller(inside)
        self.column.left_with_tab = lambda: self._drag_left is not None and time.monotonic() - self._drag_left > 0.08

    def show_bar(self):
        """The row above the page, unless it's switched off (Settings, Appearance).
        With the tabs at the bottom it is there for the window's own buttons."""
        self.bar.set_visible(self.app.settings["show_address"] or self.column.side == "bottom")
        self.empty_go.set_visible(not self.bar.get_visible())  # the row has the same
        self.bar.show(self.active)
        self.column.bar_says = self.bar.get_visible()
        if self.active is not None:
            self.column.set_site("" if self.active.failed else self.active.url, self.active.safe or self.active.url.startswith("file://"))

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
        col.remove_css_class("over")
        # The card first, so the column is drawn over it when it steps clear of a dock.
        if self.card.get_parent() is None:
            self.box.attach(self.card, 1, 1, 1, 1)
        if col.get_parent() is None:
            self.box.attach(col, 0, 1, 1, 1)
        place = self.box.get_layout_manager().get_layout_child(col)
        place.set_column({"left": 0, "right": 2}.get(col.side, 1))
        place.set_row({"top": 0, "bottom": 2}.get(col.side, 1))
        if col.side == "bottom":
            self.bar.take_controls(col.controls, col.controls_end)

    def set_column_side(self, side):
        self._lower()
        motion.cancel(self.column, "offset")
        self.column.set_side(side)
        self.column.show_folded(self.folded)
        if self.column.side == "bottom":
            self.bar.take_controls(self.column.controls, self.column.controls_end)
        if not self.card.has_css_class("bare"):
            self.show_bar()
        if self.folded:
            # As far past its new edge as it is deep there.
            self.column.props.offset = 0 if self.column_shown else -self.column.extent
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
        if self.field.get_visible():
            self.field.follow()
        self.bar.tabs.set_visible(folded)
        self._came_from_afar = False  # collapsed from a button there: not out again at once
        self._near.stop()
        self._lower()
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
        if not self._own_event(ctrl):
            return
        # How far the pointer is from the edge the column is at.
        side = self.column.side
        far = {"left": x, "right": self.root.get_width() - x, "top": y, "bottom": self.root.get_height() - y}[side]
        self._mind_dock(side, far)
        if not self.folded:
            return
        now = time.monotonic()
        speed = 0.0
        if self._was is not None and 0 < now - self._was[1] < 0.1:
            speed = (self._was[0] - far) / ((now - self._was[1]) * 1000)
        self._was = (far, now, speed)
        if not self.column_shown:
            if self.is_fullscreen():
                return
            hurrying = self._came_from_afar and speed >= FAST and far <= (TOWARDS if self.column.across else NEAR_EDGE)
            if far <= HOT_EDGE or hurrying:
                self._come_out()
            elif far > (self.column.extent if self.column.across else NEAR_EDGE):
                self._near.stop()
                self._came_from_afar = True
            elif self._came_from_afar and not self._near.running:
                self._near.start(NEAR_MS, self._come_out)
            return
        if far < self.column.extent + self._lift.by:
            self._grace.stop()
        else:
            self._start_grace()

    def _mind_dock(self, side, far):
        """A dock that hides comes out over the tabs once the pointer is
        against the edge they share: they step clear of it, and back when the
        pointer is on the page again."""
        if self._lift.by:
            if far > self._lift.by + self.column.extent + NEAR_EDGE:
                self._lower()
        elif far > HOT_EDGE:
            self._dock.stop()
        elif not self._dock.running and (self.column_shown or not self.folded):
            self._dock.start(DOCK_MS, self._step_clear)

    def _step_clear(self):
        state = self.get_surface().get_state() if self.get_mapped() else 0
        if state & (Gdk.ToplevelState.MAXIMIZED | Gdk.ToplevelState.FULLSCREEN | Gdk.ToplevelState.TILED):
            self._lift.to(self.column.side, dock.reach(self.column.side))

    def _lower(self):
        self._dock.stop()
        self._lift.to(self.column.side, 0)
        self._start_grace()

    def _pointer_left(self):
        """Off the window. Over the tabs' edge, on its way to them: a quick
        hand ends up on the desktop's bar, and the tabs are what it was for."""
        self._near.stop()
        was, self._was = self._was, None
        over = was is not None and time.monotonic() - was[1] < 0.1 and was[2] >= FAST and was[0] <= TOWARDS + was[2] * 16
        if over and self.folded and self.column.across and self.is_maximized() and not self.is_fullscreen():
            if not self.column_shown:
                self._come_out()
            if not self._lift.by:
                self._grace.start(PAST_MS, self._grace_over)
        else:
            self._start_grace()

    def _come_out(self):
        self._near.stop()
        self._grace.stop()
        if self.folded and not self.column_shown:
            self._slide(True)

    def _start_grace(self):
        if self.folded and self.column_shown and not self._lift.by and not self._grace.running:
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

    def _weigh(self, tab):
        """The pointer rests on a tab: what its page holds, in its row (from Search, MIT)."""
        if self.app.settings["tab_memory"] and tab.view is not None:
            weigh.ask([tab], lambda got: tab in got and self.column.say(tab, weigh.text(got[tab][1])))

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
        """One of Seek's own pages ("history", or its address). From another of
        them it opens in the same tab, and Back returns; else in the tab that
        has it, or a new one."""
        url = page if page.startswith(pages.SCHEME) else pages.SCHEME + page
        kind, here = pages.kind_of(url), self.active
        if (here is not None and here.native is not None and not here.pinned and here in self.tabs
                and kind not in ("welcome", pages.kind_of(here.url)) and pages.kind_of(here.url) != "welcome"):
            here.visit(url)
            return here
        for t in sorted(self.tabs, key=lambda t: t is not here):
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
            self._link_timer.stop()
            self._hide_link()  # of the page that was in front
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
        elif tab.native is not None and not self.field.get_visible():
            at = self.get_focus()
            if at is None or not at.is_ancestor(tab.native):
                self.set_focus(None)  # not on the window's first button, as GTK would have it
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

    # -- what plays out of sight ---------------------------------------------------------

    def _show_players(self):
        playing = []
        for t in self.all_tabs():
            sound = t.audible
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
        if self.field.get_visible():
            self.field.follow()  # the bar has other buttons for another page
        if tab is None:
            self.set_title("Seek")
            self.column.set_site("", False)
            return
        self.set_title(tab.title or bare(tab.url) or "New Tab")
        self.column.set_site("" if tab.failed else tab.url, tab.safe or tab.url.startswith("file://"))
        self.app.save_soon()

    def update_progress(self, tab):
        if tab is not None and tab not in self.tabs:
            return
        if tab is not self.active:
            return
        self.bar.show(tab)
        if self.field.get_visible():
            self.field.follow()  # the bar has other buttons for another page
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

    def toast(self, text, *offers):
        """A line at the bottom for a moment; longer with `offers`, (label, function) each, to press."""
        self.toast_label.set_label(text)
        while (b := self.toast_label.get_next_sibling()) is not None:
            self.toast_box.remove(b)
        for label, fn in offers:
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _b, fn=fn: (self.toast_box.set_visible(False), fn()))
            self.toast_box.append(b)
        self.toast_box.set_can_target(bool(offers))
        self.toast_box.set_visible(True)
        self._toast_timer.start(OFFER_MS if offers else TOAST_MS, self.toast_box.set_visible, False)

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
            if self.app.settings["darken_pages"]:
                self.toast("Pages are darkened while Seek is dark")
            else:
                self.toast("Light pages aren't darkened", ("Turn On", lambda: self.app.darken(True)))
            return
        on = not tab.darkened
        dusk.choose(tab, on)
        self.toast(f"{host} is darkened" if on else f"{host} is left as it was made")

    def _fill_main_menu(self):
        menu = self.main_pop
        menu.empty()
        menu.item("New Tab", lambda: self.field.open("new"), "Ctrl+T")
        menu.item("New Window", lambda: self.app.new_window(), "Ctrl+N")
        menu.item("New Private Window", lambda: self.app.new_window(private=True), "Ctrl+Shift+N")
        if self.closed:
            menu.item("Reopen Closed Tab", self.reopen_closed, "Ctrl+Shift+T")
        menu.item("Find an Open Tab…", lambda: self.field.open("tabs"), "Ctrl+K")
        if self.active is not None:
            menu.item("Open a Page Beside This One…", lambda: self.field.open("beside"), "Ctrl+Alt+N")
            if self.active.pair is not None:
                menu.item("Separate the Two Pages", lambda: self.separate(self.active))
        menu.line()
        if self.space is not None:
            menu.item("New Space…", self.new_space)
        menu.item("Hide Tabs" if not self.folded else "Show Tabs", lambda: self.fold(not self.folded), "Ctrl+S")
        if not self.bar.get_visible():
            menu.item("Show the Address Bar", lambda: self.app.set_address_bar(True))
        menu.item("Group Tabs by Site", self.group_by_site, "Ctrl+Alt+S")
        if any(not g.pinned for g in groups.of(self.tabs)):
            menu.item("Ungroup All Tabs", self.ungroup_all)
        menu.item("Bookmark All Tabs…", self.bookmark_all)
        menu.line()
        menu.item("History", lambda: self.open_page("history"), "Ctrl+H")
        menu.item("Downloads", lambda: self.open_page("downloads"), "Ctrl+J")
        menu.item("Bookmarks", lambda: self.open_page("bookmarks"), "Ctrl+Shift+O")
        menu.item("Boards", lambda: self.open_page("boards"), "Ctrl+Shift+E")
        menu.item("Passwords", lambda: self.open_page("passwords"))
        menu.item("Tab Memory", lambda: self.open_page("memory"))
        menu.line()
        menu.item("Settings", lambda: self.open_page("settings"), "Ctrl+,")
        menu.line()
        menu.item("Leave Full Screen" if self.is_fullscreen() else "Full Screen",
                  lambda: self.unfullscreen() if self.is_fullscreen() else self.fullscreen(), "F11")
        menu.item("Keyboard Shortcuts", self.show_shortcuts, "Ctrl+?")
        menu.item("Quit", self.app.quit_all, "Ctrl+Q")

    def show_shortcuts(self):
        return shortcuts.show(self)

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
        self.touched = time.monotonic()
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
            self.show_bar()
            self.show_marks(self.app.settings["bookmarks_bar"])
            self._set_card_gap(GAP)
            self.unfullscreen()
            was = self._fold_before_page_fullscreen
            self._fold_before_page_fullscreen = None
            self.fold(bool(was))
        return False

    # -- keys ---------------------------------------------------------------------------

    def _on_key(self, _ctrl, keyval, _code, state):
        self.touched = time.monotonic()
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
            self.disconnect(self._active_handler)
            self.column.left_with_tab = lambda: False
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
