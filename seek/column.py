"""The tab column: window buttons, pins, the tabs, and the site at its foot;
or the same in a strip along the top or the bottom.

Laid out like Search's sidebar. One highlight widget glides between rows on
the glide spring; rows make room on the same spring; a row gives a little
under a press. Everything that changes the browser (closing, pinning, moving
tabs) goes out as a signal for the window to act on."""

import difflib
import math
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gsk, Gtk, Pango  # noqa: E402

from . import groups, motion  # noqa: E402
from .scalebin import ScaleBin  # noqa: E402
from .timer import Timer  # noqa: E402
from .pages import icon_of  # noqa: E402
from .names import display  # noqa: E402
from .web import bare, host_of, pin_letter  # noqa: E402

ROW_H = 28        # a tab row
ROW_GAP = 2       # between rows
PITCH = ROW_H + ROW_GAP
TOP = 6           # above the first row, inside the scrolled list
INSET = 10        # rows and highlight, from the column's sides
PIN = 30          # a pinned tab's square
MIN_W, MAX_W = 176, 440
GRIP = 6          # the width handle
TAB_W, TAB_MIN = 200, 104  # a tab's place in a strip, with room and at the least
CROWDED = 120     # below this the tabs behind have no close button
HEAD_W = 150      # a group's heading in a strip, at most
NEW_W = 34        # the strip's new-tab button
SIDES = ("left", "right", "top", "bottom")
SWIPE = 50        # sideways, brings the next space
SWIPE_SLACK = 8   # before a gesture is taken for one or the other
SLIDE = 0.35      # how much of the column's width a space's row comes from

_ORDER_START = ("close", "minimize", "maximize")
_ORDER_END = ("minimize", "maximize", "close")
AFTER_DRAG_MS = 60  # for GTK to be done with a drag
REST_MS = 1000  # on a tab, before it says what it holds


def clamp_width(w):
    return max(MIN_W, min(MAX_W, int(w)))


def _letter(tab):
    """The tab's letter, or None when a globe should stand in for it."""
    return pin_letter(tab.url, tab.title)


def _overshoot(start, to, kind):
    """How far past `to` a spring from `start` swings, at most."""
    if kind not in motion.SPRINGS:
        return 0.0
    zeta = motion.SPRINGS[kind][1]
    if zeta >= 1.0:
        return 0.0
    return abs(to - start) * math.exp(-zeta * math.pi / math.sqrt(1 - zeta * zeta))


def _glide(widget, name, to, kind="glide", done=None):
    """motion.animate for an integer property that must not go below 0.

    A spring overshoots; margins and heights cannot be negative, so a spring
    that would swing below 0 stops at its target instead."""
    start = float(widget.get_property(name))
    anim = motion.animate(widget, motion.prop(widget, name), to, kind, done=done)
    if isinstance(anim, Adw.SpringAnimation) and to - _overshoot(start, to, kind) < 0:
        anim.set_clamp(True)
    return anim


class _Slot(Gtk.Widget):
    """One row's place in the list. Its height (`room`; in a strip, its
    width) is what moves when rows make room; the row inside keeps its own
    size and is clipped."""

    __gtype_name__ = "SeekColumnSlot"

    room = GObject.Property(type=float, default=float(PITCH), minimum=-1e4, maximum=1e4)  # a spring goes past its ends

    def __init__(self, child=None, room=PITCH, across=False):
        super().__init__()
        self.across = across
        self.full = PITCH  # the room it has once nothing moves
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.props.room = room
        self.child = None
        self.connect("notify::room", lambda *_: self.queue_resize())
        self.connect("destroy", _Slot._release)
        if child is not None:
            self.child = child
            child.set_parent(self)

    @staticmethod
    def _release(widget):
        c = widget.get_first_child()
        while c is not None:
            n = c.get_next_sibling()
            c.unparent()
            c = n
        widget.child = None

    def do_measure(self, orientation, for_size):
        if (orientation == Gtk.Orientation.HORIZONTAL) == self.across:
            h = max(0, round(self.props.room))
            return h, h, -1, -1
        if self.child is None:
            return 0, 0, -1, -1
        return self.child.measure(orientation, -1)

    def do_size_allocate(self, width, height, baseline):
        if self.child is not None and self.across:
            least = self.child.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
            self.child.allocate(max(round(self.full) - ROW_GAP, least), height, -1, None)
        elif self.child is not None:
            h = self.child.measure(Gtk.Orientation.VERTICAL, width)[0]
            self.child.allocate(width, max(h, ROW_H), -1, None)


class Sheet(ScaleBin):
    """The tabs, moved sideways by `shift` as one space gives way to another."""

    __gtype_name__ = "SeekSheet"
    shift = GObject.Property(type=float, default=0.0, minimum=-4000.0, maximum=4000.0)

    def __init__(self, child):
        super().__init__(child)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.connect("notify::shift", lambda *_: self.queue_allocate())

    def do_measure(self, orientation, for_size):
        least, usual, *_ = ScaleBin.do_measure(self, orientation, for_size)
        # A strip never asks for a wider window than there is: its tabs scroll.
        return (min(least, TAB_MIN) if orientation == Gtk.Orientation.HORIZONTAL else least), usual, -1, -1

    def do_size_allocate(self, width, height, baseline):
        child = self.get_child()
        if child is not None:
            move = Gsk.Transform.new().translate(_point(self.shift, 0)) if abs(self.shift) > 0.01 else None
            child.allocate(width, height, baseline, move)


class Column(Gtk.Box):
    __gtype_name__ = "SeekColumn"

    # How far the column sits out past its outer edge (0 or negative). The
    # window animates it, and places a folded column by it, to slide the
    # column in and out over the page. (A negative margin would do the same
    # but makes GTK warn on every measure.) At the top or the bottom the
    # column is a strip, its tabs side by side (`across`).
    offset = GObject.Property(type=float, default=0.0, minimum=-4000.0, maximum=0.0)

    __gsignals__ = {
        "tab-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "tab-closed": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "tab-moved": (GObject.SignalFlags.RUN_FIRST, None, (object, int, object)),  # its place, its group
        "tab-to-group": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        "group-moved": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),  # to where this tab is
        "group-action": (GObject.SignalFlags.RUN_FIRST, None, (object, str)),
        "tab-action": (GObject.SignalFlags.RUN_FIRST, None, (object, str)),
        # A click on the tab you're on: its site card, from the row.
        "tab-card": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "new-tab": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # The button that folds the column away, or keeps it out again.
        "fold": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # A tab of another window let go here: its id, and what it was let go on.
        "tab-in": (GObject.SignalFlags.RUN_FIRST, bool, (str, object)),
        # Dropped outside every window.
        "tab-out": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # The pointer is on this tab's pin (None: it left).
        "tab-rest": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "pin-hover": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # The player's button, for a tab playing out of sight.
        # The buttons of the spaces, a swipe or a wheel's notch over them.
        "space": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "space-step": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
        "space-menu": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        "space-new": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "tab-to-space": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        "play-pause": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.settings = settings
        self.add_css_class("column")
        self.set_hexpand(False)
        self._tabs = []
        self._shown = []      # what has a row, in order: tabs and the groups' headings
        self._slots = {}      # tab or group -> _Slot
        self._pins = {}       # tab -> Gtk.Button
        self._active = None
        self._highlight_to = None  # the margin-top the highlight is at or going to
        self._menu_tab = None
        self._menu_group = None
        self.dragging = None  # the tab being dragged from here
        self.left_with_tab = lambda: False  # whether the drag is outside the window (window.py)
        self._resting, self._rested = Timer(), None  # the tab the pointer is on, weakly
        self._playing = []
        self.width = clamp_width(settings["sidebar_width"])

        self.across = False
        self.bar_says = False  # the address bar is there too
        self.pitch = TAB_W  # a tab's place in a strip: narrower as there are more

        root = Gtk.Overlay()
        root.set_vexpand(True)
        self.append(root)
        self.body = body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.set_child(body)
        # Says how long a strip is, as it's laid out: the tabs share that.
        self._rule = Gtk.DrawingArea(can_target=False, visible=False)
        self._rule.connect("resize", lambda *_: GLib.idle_add(lambda: self._fit() and False))
        root.add_overlay(self._rule)

        self._build_top(body)
        self._build_rows(body)
        self._build_players(body)
        self._build_spaces(body)
        self._build_foot(body)
        self._build_grip(root)
        self._build_actions()
        self.set_side(settings["sidebar_side"])
        # Follow the system's button layout only while shown: a handler left on
        # the global Gtk.Settings would keep a closed window's column alive.
        self._layout_handler = None
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)

    def _build_top(self, body):
        """Top: window buttons and pins; the empty area drags the window."""
        self.handle = handle = Gtk.WindowHandle()
        self.top = top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        top.add_css_class("column-top")
        self.buttons = Gtk.Box()
        self.controls = Gtk.WindowControls(side=Gtk.PackType.START, valign=Gtk.Align.CENTER)
        self.fold_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.fold_button.add_css_class("fold")
        self.fold_button.connect("clicked", lambda _b: self.emit("fold"))
        self._between = Gtk.Box(hexpand=True)
        for w in (self.controls, self._between, self.fold_button):
            self.buttons.append(w)
        top.append(self.buttons)
        self.pins = Gtk.FlowBox()
        self.pins.add_css_class("pins")
        self.pins.set_selection_mode(Gtk.SelectionMode.NONE)
        self.pins.set_homogeneous(True)
        self.pins.set_column_spacing(6)
        self.pins.set_row_spacing(6)
        self.pins.set_min_children_per_line(1)
        self.pins.set_halign(Gtk.Align.START)
        self.pins.set_visible(False)
        top.append(self.pins)
        self.set_width(self.width)
        handle.set_child(top)
        body.append(handle)

    def _build_rows(self, body):
        """Middle: rows over a track that carries the highlight."""
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_vexpand(True)
        lists = Gtk.Overlay()
        self.track = track = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        track.set_can_target(False)
        self.highlight = Gtk.Box()
        self.highlight.add_css_class("highlight")
        self.highlight.set_size_request(-1, ROW_H)
        self.highlight.set_valign(Gtk.Align.START)
        self.highlight.set_margin_start(INSET)
        self.highlight.set_margin_end(INSET)
        self.highlight.set_margin_top(TOP)
        self.highlight.set_opacity(0)
        track.append(self.highlight)
        lists.set_child(track)
        self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.rows.add_css_class("rows")
        self.rows.set_valign(Gtk.Align.START)
        self.rows.set_margin_top(TOP)
        self.rows.set_margin_bottom(8)
        self.rows.set_margin_start(INSET)
        self.rows.set_margin_end(INSET)
        lists.add_overlay(self.rows)
        lists.set_measure_overlay(self.rows, True)
        self.scroller.set_child(lists)
        self.sheet = Sheet(self.scroller)
        self.sheet.set_vexpand(True)
        body.append(self.sheet)
        turn = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        turn.connect("scroll", self._on_strip_wheel)
        self.sheet.add_controller(turn)
        self._new_slot = _Slot(self._make_new_row())
        self._new_slot.label = self._new_slot.child.get_child().get_last_child()
        self.rows.append(self._new_slot)
        # In a strip, what is left beside the tabs: it moves the window.
        self._rest = Gtk.WindowHandle(hexpand=True, visible=False, child=Gtk.Box())
        self._rest.set_size_request(24, -1)
        body.append(self._rest)

    def _build_players(self, body):
        """What plays out of sight."""
        self.players = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.players.add_css_class("players")
        body.append(self.players)

    def _build_spaces(self, body):
        """The spaces, there from the first one so that a second is easy to find."""
        self.dots = Gtk.Box(spacing=2, visible=False, valign=Gtk.Align.CENTER)
        self.dots.add_css_class("spaces")
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL |
                                          Gtk.EventControllerScrollFlags.DISCRETE)
        wheel.connect("scroll", lambda _c, _dx, dy: (self.emit("space-step", 1 if dy > 0 else -1), True)[1])
        self.dots.add_controller(wheel)
        body.append(self.dots)
        self.spaces, self.space = [], None
        swipe = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        swipe.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)  # before the list scrolls
        swipe.connect("scroll-begin", lambda _c: self._swipe_begin())
        swipe.connect("scroll", self._on_swipe)
        swipe.connect("scroll-end", lambda _c: self._swipe_end())
        self.add_controller(swipe)
        self._swiped = None

    def _build_foot(self, body):
        """Foot: the site, then the menu."""
        self.foot = foot = Gtk.Box(spacing=2)
        foot.add_css_class("column-foot")
        self.site_button = Gtk.Button()
        self.site_button.add_css_class("flat")
        self.site_button.add_css_class("site")
        self.site_button.set_hexpand(True)
        site = Gtk.Box(spacing=6)
        self._lock = Gtk.Image.new_from_icon_name("channel-secure-symbolic")
        self._lock.set_pixel_size(12)
        self._host = Gtk.Label(xalign=0)
        self._host.add_css_class("host")
        self._host.set_ellipsize(Pango.EllipsizeMode.START)  # the end of a host says whose it is
        site.append(self._lock)
        site.append(self._host)
        self.site_button.set_child(site)
        self.site_button.set_visible(False)
        self.menu_button = Gtk.MenuButton()
        self.menu_button.set_icon_name("open-menu-symbolic")
        self.menu_button.add_css_class("flat")
        self.menu_button.set_tooltip_text("Seek")
        foot.append(self.site_button)
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        foot.append(spacer)
        foot.append(self.menu_button)
        self._site_spacer = spacer
        body.append(foot)

    def _build_grip(self, root):
        """The width handle on the inner edge."""
        self._grip = Gtk.Box()
        self._grip.add_css_class("grip")
        self._grip.set_size_request(GRIP, -1)
        self._grip.set_cursor(Gdk.Cursor.new_from_name("col-resize", None))
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_grip_begin)
        drag.connect("drag-update", self._on_grip_update)
        drag.connect("drag-end", self._on_grip_end)
        self._grip.add_controller(drag)
        root.add_overlay(self._grip)

    def _build_actions(self):
        """The tab context menu's actions."""
        group = Gio.SimpleActionGroup()
        act = Gio.SimpleAction.new("act", GLib.VariantType.new("s"))
        act.connect("activate", self._on_menu_action)
        group.add_action(act)
        self.insert_action_group("column", group)

    def _on_map(self, _w):
        if self._layout_handler is None:
            self._layout_handler = Gtk.Settings.get_default().connect(
                "notify::gtk-decoration-layout", lambda *_: self._layout_controls())
            self._layout_controls()

    def _on_unmap(self, _w):
        if self._layout_handler is not None:
            Gtk.Settings.get_default().disconnect(self._layout_handler)
            self._layout_handler = None

    # -- side and width -----------------------------------------------------

    def set_side(self, side):
        self.side = side if side in SIDES else "left"
        for c in SIDES:
            self.remove_css_class(c)
        self.add_css_class(self.side)
        self._turn(self.side in ("top", "bottom"))
        self._grip.set_halign(Gtk.Align.START if self.side == "right" else Gtk.Align.END)
        self.show_folded(False)
        self._layout_controls()

    def _turn(self, across):
        """The tabs under each other, or side by side in a strip."""
        O, A = Gtk.Orientation, Gtk.Align
        self.across = across
        way = O.HORIZONTAL if across else O.VERTICAL
        for box in (self.body, self.top, self.track, self.rows, self.players):
            box.set_orientation(way)
        (self.add_css_class if across else self.remove_css_class)("strip")
        self._grip.set_visible(not across)
        self._rule.set_visible(across)
        self._rest.set_visible(across)
        self._between.set_visible(not across)
        for w in (self.sheet, self.foot):  # not what their insides ask for
            w.set_hexpand(not across)
        self.set_vexpand(not across)
        self.foot.set_valign(A.CENTER if across else A.FILL)
        self.pins.set_valign(A.CENTER if across else A.FILL)
        self._host.set_max_width_chars(20 if across else -1)
        self.scroller.set_policy(*((Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER) if across
                                   else (Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)))
        self.scroller.set_propagate_natural_width(across)
        motion.cancel(self.highlight, "margin-top")
        motion.cancel(self.highlight, "margin-start")
        self.highlight.set_valign(A.CENTER if across else A.START)
        self.highlight.set_halign(A.START if across else A.FILL)
        self.highlight.set_margin_top(0 if across else TOP)
        self.highlight.set_margin_start(0 if across else INSET)
        self.highlight.set_margin_end(0 if across else INSET)
        self.highlight.set_size_request(self.pitch - ROW_GAP if across else -1, ROW_H)
        self.rows.set_valign(A.CENTER if across else A.START)
        self.rows.set_halign(A.START if across else A.FILL)
        self.rows.set_margin_top(0 if across else TOP)
        self.rows.set_margin_bottom(0 if across else 8)
        for set_margin in (self.rows.set_margin_start, self.rows.set_margin_end):
            set_margin(0 if across else INSET)
        self._highlight_to = None
        self._new_slot.across = across
        self._new_slot.full = NEW_W if across else PITCH
        self._new_slot.props.room = self._new_slot.full
        self._new_slot.label.set_visible(not across)
        self.set_width(self.width)
        playing, self._playing = [t for t, *_ in self._playing], []
        self.set_players(playing)
        self.set_tabs(self._tabs, self._active)

    @property
    def extent(self):
        """How far it reaches in from its edge."""
        if self.across:
            return self.measure(Gtk.Orientation.VERTICAL, -1)[1]
        return max(self.width, self.measure(Gtk.Orientation.HORIZONTAL, -1)[0])

    def show_folded(self, folded):
        self.fold_button.set_icon_name(f"sidebar-show{'-right' if self.side == 'right' else ''}-symbolic")
        what = "the tabs" if self.across else "the tab column"
        self.fold_button.set_tooltip_text(f"Show {what} (Ctrl+S)" if folded else f"Hide {what} (Ctrl+S)")

    def _layout_controls(self):
        """The window's own buttons, on the column's outer corner; in a strip,
        at the end where the desktop has them. At the bottom they are in the
        row above the page (bar.py)."""
        layout = Gtk.Settings.get_default().props.gtk_decoration_layout or ":close"
        first, _, last = layout.partition(":")
        have = {b for part in (first, last) for b in part.split(",")}
        end = self.side == "right" or self.across and "close" not in first.split(",")
        order = ",".join(b for b in (_ORDER_END if end else _ORDER_START) if b in have)
        self.controls.set_side(Gtk.PackType.END if end else Gtk.PackType.START)
        self.controls.set_decoration_layout(f":{order}" if end else f"{order}:")
        self.controls_end = end
        if self.side == "bottom":
            return
        home = self.body if self.across and end else self.buttons
        if self.controls.get_parent() is not home:
            if self.controls.get_parent() is not None:
                self.controls.get_parent().remove(self.controls)
            home.append(self.controls)
        if home is self.buttons:
            for w in (self.fold_button, self._between, self.controls) if end else (
                    self.controls, self._between, self.fold_button):
                self.buttons.reorder_child_after(w, self.buttons.get_last_child())

    # -- in a strip -----------------------------------------------------------

    def _room(self, item):
        """The place a row has in the list, along it."""
        if not self.across:
            return PITCH
        if isinstance(item, groups.Group):
            slot = self._slots.get(item)
            return min(HEAD_W, slot.child.measure(Gtk.Orientation.HORIZONTAL, -1)[1] + ROW_GAP) if slot else HEAD_W
        return self.pitch

    def _fit(self):
        """Share the strip among the tabs, now that it's this long."""
        long = self._rule.get_width()
        if not self.across or long <= 0:
            return
        heads = [x for x in self._shown if isinstance(x, groups.Group)]
        used = NEW_W + sum(self._room(g) for g in heads)
        child = self.body.get_first_child()
        while child is not None:
            if child is not self.sheet and child.get_visible():
                used += child.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            child = child.get_next_sibling()
        tabs = len(self._shown) - len(heads)
        pitch = max(TAB_MIN, min(TAB_W, (long - used) // tabs)) if tabs else TAB_W
        changed, self.pitch = pitch != self.pitch, pitch
        for item, slot in self._slots.items():
            room = self._room(item)
            if slot.full != room:
                slot.full = room
                motion.cancel(slot, "room")
                slot.props.room = room
                slot.queue_resize()
        if changed:
            self.highlight.set_size_request(pitch - ROW_GAP, ROW_H)
        if self._active in self._shown:
            self._place(self._active, glide=False)

    def _on_strip_wheel(self, _ctrl, _dx, dy):
        if not self.across:
            return False
        adj = self.scroller.get_hadjustment()
        adj.set_value(adj.get_value() + dy * self.pitch / 2)
        return True

    def set_width(self, w):
        self.width = clamp_width(w)
        self.set_size_request(-1 if self.across else self.width, -1)
        self._line_pins()

    def _line_pins(self):
        """A FlowBox asks for room for a full line; keep that line inside the
        column. A strip has them all in one."""
        n = max(1, len(self._pins)) if self.across else max(1, (self.width - 2 * INSET + 6) // (PIN + 6))
        self.pins.set_min_children_per_line(n if self.across else 1)
        self.pins.set_max_children_per_line(n)

    def _grip_x(self, x, y):
        root = self.get_root()
        ok, p = self._grip.compute_point(root, _point(x, y))
        return p.x if ok else x

    def _on_grip_begin(self, gesture, x, y):
        self._drag_from = (self.width, self._grip_x(x, y))

    def _on_grip_update(self, gesture, dx, dy):
        ok, sx, sy = gesture.get_start_point()
        if not ok or not getattr(self, "_drag_from", None):
            return
        start_w, start_x = self._drag_from
        now = self._grip_x(sx + dx, sy + dy)
        sign = 1 if self.side == "left" else -1
        self.set_width(start_w + sign * (now - start_x))

    def _on_grip_end(self, gesture, dx, dy):
        self._drag_from = None
        self.settings["sidebar_width"] = self.width

    # -- the site at the foot -----------------------------------------------

    def set_site(self, url, secure):
        url = url or ""
        if url.startswith("seek://"):
            url = ""  # Seek's own page is no site
        if url.startswith("file://"):
            # Your own file: its name, and no lock (there's no connection).
            path = GLib.filename_from_uri(url)[0] if url.startswith("file:///") else ""
            name = path.rstrip("/").rsplit("/", 1)[-1] if path else bare(url)
            self._host.set_label(name)
            self._lock.set_from_icon_name("x-office-document-symbolic")
            self._lock.remove_css_class("safe")
            self._lock.remove_css_class("unsafe")
            self.site_button.set_tooltip_text(f"{name} — your own file · Site Information (Ctrl+I)")
            self.site_button.set_visible(True)
            self._site_spacer.set_visible(False)
            return
        host = host_of(url) or bare(url)
        if not host or not url.startswith(("http://", "https://")):
            self.site_button.set_visible(False)
            self._site_spacer.set_visible(True)
            return
        if self.across and self.bar_says:
            # A strip's room is the tabs': the address bar has the site and its card.
            self.site_button.set_visible(False)
            self._site_spacer.set_visible(True)
            return
        host = display(host)
        self._host.set_label(host)
        self._lock.set_from_icon_name(
            "channel-secure-symbolic" if secure else "channel-insecure-symbolic")
        self._lock.remove_css_class("safe" if not secure else "unsafe")
        self._lock.add_css_class("safe" if secure else "unsafe")
        self.site_button.set_tooltip_text(
            f"{host} — {'secure connection' if secure else 'not secure'} · Site Information (Ctrl+I)")
        self.site_button.set_visible(True)
        self._site_spacer.set_visible(False)

    def anchor_for(self, tab):
        """What the site card hangs from for `tab`: its row or its pin."""
        if tab in self._pins:
            return self._pins[tab]
        slot = self._slots.get(tab)
        return slot.child if slot is not None else None

    # -- tabs ---------------------------------------------------------------

    def set_tabs(self, tabs, active, animate=False):
        """Show `tabs` in this order. Without `animate` the rows are rebuilt
        and the highlight put in place at once; with it, rows that stay are
        kept and the others make or give up room on the glide spring."""
        was_row = self._active in self._shown
        self._tabs = list(tabs)
        pinned = [t for t in self._tabs if t.pinned and t.group is None]
        shown = groups.lines(self._tabs, active)
        self._set_pins(pinned)
        if animate and not motion.reduced():
            self._reflow(shown)
        else:
            self._rebuild(shown)
        self._shown = shown
        for tab, slot in self._slots.items():
            at = tab.pair.tabs.index(tab) if getattr(tab, "pair", None) is not None else None
            (slot.add_css_class if at == 0 else slot.remove_css_class)("split-first")
            (slot.add_css_class if at == 1 else slot.remove_css_class)("split-second")
            if isinstance(tab, groups.Group):
                self._update_heading(tab)
            else:
                (slot.row.add_css_class if tab.group is not None else slot.row.remove_css_class)("in-group")
                for i in range(groups.COLOURS):
                    of = tab.group is not None and tab.group.colour == i
                    (slot.row.add_css_class if of else slot.row.remove_css_class)(f"colour-{i}")
        # The highlight moves from where it is, on the same spring as the rows.
        self._place(active, glide=animate, was_row=was_row)
        if self.across:
            self._fit()

    def _rebuild(self, shown):
        self._slots = {}
        for child in list(_children(self.rows)):
            if child is not self._new_slot:
                # Stopped first: ended by the removal itself, a row on its way
                # out would be removed a second time from inside it.
                motion.cancel(child, "room")
                self.rows.remove(child)
        for tab in shown:
            slot = self._make_slot(tab)
            self.rows.insert_child_after(slot, self._new_slot.get_prev_sibling())
            self.update(tab)

    def _reflow(self, shown):
        old = self._shown
        ops = difflib.SequenceMatcher(a=[id(t) for t in old], b=[id(t) for t in shown],
                                      autojunk=False).get_opcodes()
        order = []
        survivors = set(shown)
        for tag, i1, i2, j1, j2 in ops:
            for tab in old[i1:i2] if tag in ("delete", "replace") else ():
                slot = self._slots.pop(tab, None) if tab not in survivors else None
                if slot is None:
                    slot = _Slot(None, self._room(tab), self.across)   # the place a moved row leaves behind
                    self.rows.append(slot)
                slot.set_can_target(False)
                order.append(slot)
                _glide(slot, "room", 0, done=lambda s=slot: _drop(self.rows, s))
            for tab in shown[j1:j2]:
                slot = self._slots.get(tab)
                if tag == "equal":
                    order.append(slot)
                    continue
                if slot is not None:
                    slot.props.room = 0
                else:
                    slot = self._make_slot(tab, room=0)
                    self.rows.append(slot)
                order.append(slot)
                _glide(slot, "room", self._room(tab))
                self.update(tab)
        prev = None
        for slot in order:
            if slot.get_parent() is None:
                self.rows.append(slot)
            self.rows.reorder_child_after(slot, prev)
            prev = slot
        self.rows.reorder_child_after(self._new_slot, prev)

    def select(self, tab):
        """Scroll the tab's row into view, then glide the highlight to it."""
        if groups.lines(self._tabs, tab) != self._shown:
            self.set_tabs(self._tabs, tab, animate=True)  # a folded group shows the tab in front
            return
        self._place(tab, glide=True)

    def _place(self, tab, glide, was_row=None):
        """Move the highlight to `tab`. `was_row`: whether the highlight was
        on a row before (set_tabs passes it, as the rows have changed)."""
        if was_row is None:
            was_row = self._active in self._shown
        self._active = tab
        for t, b in self._pins.items():
            (b.add_css_class if t is tab else b.remove_css_class)("active")
        for t, slot in self._slots.items():
            row = slot.row
            (row.add_css_class if t is tab else row.remove_css_class)("selected")
            if not isinstance(t, groups.Group):
                # In a crowded strip the title has the room; a middle click closes too.
                row.close.set_visible(t is tab or not self.across or self.pitch >= CROWDED)
        if tab is None or tab not in self._shown:
            if glide and not motion.reduced():
                motion.animate(self.highlight, motion.prop(self.highlight, "opacity"), 0.0, "quick")
            else:
                self.highlight.set_opacity(0)
            return
        y = (0 if self.across else TOP) + sum(self._slots[x].full for x in self._shown[:self._shown.index(tab)])
        along = "margin-start" if self.across else "margin-top"
        self._scroll_to(y)
        visible = self.highlight.get_opacity() > 0.01 and was_row
        to, self._highlight_to = self._highlight_to, y
        if glide and visible:
            if to != y:  # already on its way there: keep its speed
                _glide(self.highlight, along, y)
        else:
            motion.cancel(self.highlight, along)
            self.highlight.set_property(along, y)
            if glide and not motion.reduced():
                motion.animate(self.highlight, motion.prop(self.highlight, "opacity"), 1.0, "quick")
            else:
                self.highlight.set_opacity(1)

    def _scroll_to(self, y):
        adj = self.scroller.get_hadjustment() if self.across else self.scroller.get_vadjustment()
        top, room = (0, self.pitch) if self.across else (TOP, PITCH)
        page = adj.get_page_size()
        if page <= 0 or y + room > adj.get_upper() + 1:
            # Not laid out yet, or a new tab's place is still growing: scroll once it is there.
            if getattr(self, "_pending_scroll", None) is None:
                self._pending_handler = adj.connect("changed", self._scroll_later)
            self._pending_scroll = y
            if page <= 0:
                return
        value = adj.get_value()
        if y - top < value:
            adj.set_value(max(0, y - top))
        elif y + room > value + page:
            adj.set_value(y + room - page)
        if adj.get_value() != value:
            # Set while the viewport is being laid out, it is kept but not shown.
            GLib.idle_add(lambda: self.scroller.get_child().queue_allocate())

    def _scroll_later(self, adj):
        if adj.get_page_size() <= 0:
            return
        adj.disconnect(self._pending_handler)
        y, self._pending_scroll = self._pending_scroll, None
        # The viewport is mid-allocation here and would ignore a new value.
        GLib.idle_add(lambda: self._scroll_to(y) and False)

    def update(self, tab):
        if isinstance(tab, groups.Group):
            self._update_heading(tab)
            return
        if tab.pinned and tab.group is None:
            b = self._pins.get(tab)
            if b is None:
                return
            self.fill_icon(b.icon_slot, tab, pin=True)
            (b.add_css_class if tab.asleep else b.remove_css_class)("asleep")
            return
        slot = self._slots.get(tab)
        if slot is None:
            return
        row = slot.row
        row.title.set_label(tab.display_title)
        row.set_tooltip_text(f"{tab.display_title}\n{bare(tab.url)}" if tab.url else tab.display_title)
        self.fill_icon(row.icon_slot, tab)
        (row.add_css_class if tab.asleep else row.remove_css_class)("asleep")
        row.audio.set_visible(tab.audible)

    # -- building -------------------------------------------------------------

    def fill_icon(self, holder, tab, pin=False):
        child = holder.get_first_child()
        if child is not None:
            holder.remove(child)
        own = icon_of(tab.url)
        if own is not None:
            img = Gtk.Image.new_from_icon_name(own)
            img.set_pixel_size(16)
            img.add_css_class("own-page")
            holder.append(img)
        elif tab.favicon is not None:
            img = Gtk.Image.new_from_paintable(tab.favicon)
            img.set_pixel_size(16)
            holder.append(img)
        else:
            text = _letter(tab)
            if text is None:
                globe = Gtk.Image.new_from_icon_name("network-workgroup-symbolic")
                globe.set_pixel_size(16)
                globe.add_css_class("pin-globe" if pin else "letter-globe")
                holder.append(globe)
                return
            letter = Gtk.Label(label=text)
            letter.add_css_class("pin-letter" if pin else "letter")
            if not pin:
                letter.set_size_request(16, 16)
            holder.append(letter)

    def _set_pins(self, pinned):
        while (child := self.pins.get_first_child()) is not None:
            self.pins.remove(child)
        self._pins = {}
        for tab in pinned:
            b = Gtk.Button()
            b.add_css_class("pin")
            b.set_size_request(PIN, PIN)
            b.icon_slot = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            b.set_child(b.icon_slot)
            b.connect("clicked", lambda _b, t=tab: self.emit("tab-activated", t))
            self._add_clicks(b, tab, primary=False)
            over = Gtk.EventControllerMotion()
            over.connect("enter", lambda _c, _x, _y, t=tab: self.emit("pin-hover", t))
            over.connect("leave", lambda _c: self.emit("pin-hover", None))
            b.add_controller(over)
            self.pins.append(b)
            child = b.get_parent()
            child.set_focusable(False)
            self._pins[tab] = b
            self.update(tab)
        self._line_pins()
        self.pins.set_visible(bool(pinned))

    def _new(self, item, bin_, row, room):
        slot = _Slot(bin_, across=self.across)
        slot.row = row
        self._slots[item] = slot
        slot.full = self._room(item)
        slot.props.room = slot.full if room is None else room
        return slot

    def _make_heading(self, group, room):
        row = Gtk.Box(spacing=8)
        row.add_css_class("tab-row")
        row.add_css_class("group-row")
        row.set_size_request(-1, ROW_H)
        row.mark = Gtk.Image(pixel_size=12)
        row.mark.set_size_request(16, 16)
        row.title = Gtk.Label(xalign=0, hexpand=True)
        row.title.add_css_class("title")
        row.title.set_ellipsize(Pango.EllipsizeMode.END)
        row.count = Gtk.Label()
        row.count.add_css_class("count")
        for part in (row.mark, row.title, row.count):
            row.append(part)
        bin_ = ScaleBin(row)
        click = Gtk.GestureClick(button=0)

        def pressed(g, _n, x, y):
            if g.get_current_button() == 1:
                _press(g.get_widget(), 0.97)
            elif g.get_current_button() == 3:
                g.set_state(Gtk.EventSequenceState.CLAIMED)
                self._menu_group = group
                self._show_menu(g.get_widget(), self.group_menu(group), x, y)

        def released(g, *_):
            if g.get_current_button() == 1:
                _press(g.get_widget(), 1.0)
                self.emit("group-action", group, "fold")

        click.connect("pressed", pressed)
        click.connect("released", released)
        click.connect("stopped", lambda g: _press(g.get_widget(), 1.0))
        bin_.add_controller(click)
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(f"group:{group.id}"))
        src.connect("drag-begin", lambda s, _d: s.set_icon(Gtk.WidgetPaintable.new(s.get_widget()), 20, 14))
        bin_.add_controller(src)
        bin_.add_controller(self._drop_target(group))
        return self._new(group, bin_, row, room)

    def _update_heading(self, group):
        slot = self._slots.get(group)
        if slot is None:
            return
        row = slot.row
        inside = sum(1 for t in self._tabs if t.group is group)
        if group.pinned:
            row.mark.set_from_icon_name("folder-symbolic" if group.collapsed else "folder-open-symbolic")
        else:
            row.mark.set_from_icon_name("pan-end-symbolic" if group.collapsed else "pan-down-symbolic")
        row.title.set_label(group.name)
        row.count.set_label(str(inside) if group.collapsed else "")
        row.set_tooltip_text(f"{group.name} · {inside} tab{'' if inside == 1 else 's'}")
        for i in range(groups.COLOURS):
            (row.add_css_class if i == group.colour else row.remove_css_class)(f"colour-{i}")

    def _make_slot(self, tab, room=None):
        if isinstance(tab, groups.Group):
            return self._make_heading(tab, room)
        row = Gtk.Box(spacing=8)
        row.add_css_class("tab-row")
        row.set_size_request(-1, ROW_H)
        row.icon_slot = Gtk.Box(valign=Gtk.Align.CENTER)
        row.icon_slot.set_size_request(16, 16)
        row.title = Gtk.Label(xalign=0, hexpand=True)
        row.title.add_css_class("title")
        row.title.set_ellipsize(Pango.EllipsizeMode.END)
        row.audio = Gtk.Image.new_from_icon_name("audio-volume-high-symbolic")
        row.audio.set_pixel_size(12)
        row.audio.add_css_class("audio")
        row.audio.set_visible(False)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic")
        close.add_css_class("tab-close")
        close.set_valign(Gtk.Align.CENTER)
        close.set_tooltip_text("Close Tab")
        close.connect("clicked", lambda *_: self.emit("tab-closed", tab))
        row.append(row.icon_slot)
        row.append(row.title)
        row.append(row.audio)
        row.append(close)
        row.close = close

        bin_ = ScaleBin(row)
        self._add_clicks(bin_, tab, primary=True)

        over = Gtk.EventControllerMotion()
        over.connect("enter", lambda *_: self._over(tab))
        over.connect("leave", lambda *_: self._over(None))
        bin_.add_controller(over)

        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(str(id(tab))))
        src.connect("drag-begin", self._on_drag_begin, tab)
        src.connect("drag-cancel", self._on_drag_cancel)
        src.connect("drag-end", self._on_drag_end)
        bin_.add_controller(src)
        bin_.add_controller(self._drop_target(tab))

        return self._new(tab, bin_, row, room)

    def _over(self, tab):
        """The pointer came to this tab's row (None: it left)."""
        self._resting.stop()
        was = self._rested and self._rested()
        self._rested = tab and weakref.ref(tab)
        if was is not None and was in self._slots:
            # Its title again, and nothing else: GTK is still using what was
            # under the pointer, and crashes if that is taken out here.
            self._slots[was].row.title.set_label(was.display_title)
        if tab is not None:
            self._resting.start(REST_MS, self.emit, "tab-rest", tab)

    def say(self, tab, text):
        """In place of its title, for as long as the pointer stays."""
        if self._rested is not None and self._rested() is tab and tab in self._slots:
            self._slots[tab].row.title.set_label(text)

    def _make_new_row(self):
        row = Gtk.Box(spacing=8)
        row.add_css_class("tab-row")
        row.add_css_class("new-tab")
        row.set_size_request(-1, ROW_H)
        plus = Gtk.Image.new_from_icon_name("list-add-symbolic")
        plus.set_pixel_size(12)
        plus.set_size_request(16, 16)
        row.append(plus)
        row.append(Gtk.Label(label="New tab", xalign=0, hexpand=True))
        bin_ = ScaleBin(row)
        click = Gtk.GestureClick()
        # The gesture belongs to bin_: its handlers find bin_ through it, as
        # a closure over bin_ would be a cycle Python can't collect.
        click.connect("pressed", lambda g, *_: _press(g.get_widget(), 0.97))
        click.connect("released", lambda g, *_: (_press(g.get_widget(), 1.0), self.emit("new-tab")))
        click.connect("stopped", lambda g: _press(g.get_widget(), 1.0))
        bin_.add_controller(click)
        bin_.add_controller(self._drop_target(None))
        return bin_

    def _add_clicks(self, widget, tab, primary):
        # The handlers reach the widget through the gesture, never by closing
        # over it: the widget owns the gesture, so that would be a reference
        # cycle Python can't collect, and the row (and its tab) would stay.
        click = Gtk.GestureClick(button=0)

        def pressed(g, n, x, y):
            button = g.get_current_button()
            if button == 1 and primary:
                _press(g.get_widget(), 0.97)
            elif button == 3:
                g.set_state(Gtk.EventSequenceState.CLAIMED)
                self._popup_menu(g.get_widget(), tab, x, y)

        def released(g, n, x, y):
            button = g.get_current_button()
            if button == 1 and primary:
                _press(g.get_widget(), 1.0)
                # The tab you're on: a click shows its site card.
                self.emit("tab-card" if tab is self._active else "tab-activated", tab)
            elif button == 2:
                self.emit("tab-closed", tab)

        click.connect("pressed", pressed)
        click.connect("released", released)
        if primary:
            click.connect("stopped", lambda g: _press(g.get_widget(), 1.0))
        widget.add_controller(click)

    def _on_drag_begin(self, src, _drag, tab):
        self.dragging = tab
        slot = self._slots.get(tab)
        if slot is not None:
            src.set_icon(Gtk.WidgetPaintable.new(slot.row), 20, 14)

    def _on_drag_cancel(self, _src, _drag, reason):
        tab, self.dragging = self.dragging, None
        # Wayland calls every drag that ended without a drop an error, Escape
        # too: it was let go outside if it had left the window before.
        outside = reason == Gdk.DragCancelReason.NO_TARGET or reason == Gdk.DragCancelReason.ERROR and self.left_with_tab()
        if tab is not None and outside:
            GLib.timeout_add(AFTER_DRAG_MS, lambda: self.emit("tab-out", tab) and False)  # the row it began in goes with it
        return False

    def _on_drag_end(self, *_):
        self.dragging = None

    def _drop_target(self, onto):
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        target.connect("drop", lambda _t, value, x, y: self._on_drop(value, onto))
        return target

    def _on_drop(self, tab_id, onto):
        """Something from the column let go on a tab, a group's heading, or
        (None) the last row."""
        group = next((g for g in groups.of(self._tabs) if f"group:{g.id}" == tab_id), None)
        if group is not None:
            on = onto if not isinstance(onto, groups.Group) else next(t for t in self._tabs if t.group is onto)
            self.emit("group-moved", group, on)
            return True
        moving = next((t for t in self._tabs if str(id(t)) == tab_id), None)
        if moving is None:
            return self.emit("tab-in", tab_id, onto)
        if moving is onto:
            return False
        if isinstance(onto, groups.Group):
            if moving.pinned and not onto.pinned:
                return False
            self.emit("tab-to-group", moving, onto)
            return True
        into = onto.group if onto is not None else None
        if moving.pinned and (into is None or not into.pinned):
            return False
        rest = [t for t in self._tabs if t is not moving]
        index = rest.index(onto) if onto is not None else len(rest)
        self.emit("tab-moved", moving, index, into)
        return True

    # -- what plays out of sight -----------------------------------------------

    def set_players(self, tabs):
        """A row for each of these, with play and pause."""
        now = [(t, t.halted, t.display_title, t.favicon) for t in tabs]
        if now == self._playing:
            return
        self._playing = now
        while (child := self.players.get_first_child()) is not None:
            self.players.remove(child)
        for tab in tabs:
            row = Gtk.Box()
            go = Gtk.Button(hexpand=True, tooltip_text="Go to the tab")
            box = Gtk.Box(spacing=8)
            icon = Gtk.Box(valign=Gtk.Align.CENTER)
            icon.set_size_request(16, 16)
            self.fill_icon(icon, tab)
            box.append(icon)
            title = Gtk.Label(label=tab.display_title, xalign=0, hexpand=True)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(14 if self.across else -1)
            box.append(title)
            go.set_child(box)
            go.connect("clicked", lambda _b, t=tab: self.emit("tab-activated", t))
            row.append(go)
            b = Gtk.Button.new_from_icon_name(
                "media-playback-start-symbolic" if tab.halted else "media-playback-pause-symbolic")
            b.set_tooltip_text("Play" if tab.halted else "Pause")
            b.add_css_class("play-pause")
            b.connect("clicked", lambda _b, t=tab: self.emit("play-pause", t))
            row.append(b)
            self.players.append(row)
        self.players.set_visible(bool(tabs))

    # -- the spaces ------------------------------------------------------------

    def set_spaces(self, spaces, current):
        self.spaces, self.space = list(spaces), current
        while (child := self.dots.get_first_child()) is not None:
            self.dots.remove(child)
        for i, s in enumerate(self.spaces):
            b = Gtk.Button.new_from_icon_name(s.icon + "-symbolic")
            b.set_tooltip_text(s.name + (f" (Ctrl+Alt+{i + 1})" if i < 9 else ""))
            b.add_css_class("flat")
            b.add_css_class(f"colour-{s.colour}")
            if s.id == current:
                b.add_css_class("current")
            b.space = s
            if len(self.spaces) > 1:
                b.connect("clicked", lambda _b, s=s: self.emit("space", s))
            else:  # nowhere to go: what can be done with it
                b.connect("clicked", lambda b, s=s: self.emit("space-menu", s, b))
            menu = Gtk.GestureClick(button=3)
            menu.connect("pressed", lambda g, _n, _x, _y, s=s: self.emit("space-menu", s, g.get_widget()))
            b.add_controller(menu)
            drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            drop.connect("drop", lambda _t, _v, _x, _y, s=s: self._drop_on_space(s))
            b.add_controller(drop)
            self.dots.append(b)
        if self.spaces:
            add = Gtk.Button.new_from_icon_name("list-add-symbolic")
            add.set_tooltip_text("New Space…")
            add.add_css_class("flat")
            add.add_css_class("add")
            add.connect("clicked", lambda _b: self.emit("space-new"))
            self.dots.append(add)
        self.dots.set_visible(bool(self.spaces))

    def _drop_on_space(self, space):
        tab = self.dragging
        if tab is None or space.id == self.space:
            return False
        # After the drag has ended: the row it began in goes with the tab.
        GLib.idle_add(lambda: self.emit("tab-to-space", tab, space) and False)
        return True

    def slide_in(self, side):
        """The row that has just been put in comes from `side`."""
        if motion.reduced():
            self.sheet.set_property("shift", 0.0)
            return
        motion.animate(self.sheet, motion.prop(self.sheet, "shift"), 0.0, "glide", start=side * self.width * SLIDE)

    # Two fingers sideways over the tabs. A gesture that sets off up or down
    # is the list's own; one that has brought a space brings no other.

    def _swipe_begin(self):
        self._swiped = [0.0, 0.0, None]  # how far, and whether it's a swipe: None not known yet, "done" it was

    def _on_swipe(self, ctrl, dx, dy):
        go = self._swiped
        if go is None or self.across or len(self.spaces) < 2 or ctrl.get_unit() != Gdk.ScrollUnit.SURFACE:
            return False
        if go[2] is None:
            go[0] += dx
            go[1] += dy
            if max(abs(go[0]), abs(go[1])) < SWIPE_SLACK:
                return False
            go[2] = abs(go[0]) > 1.5 * abs(go[1])
        elif go[2] is True:
            go[0] += dx
        if go[2] is not True:
            return go[2] == "done"
        if abs(go[0]) >= SWIPE:
            step = 1 if go[0] > 0 else -1
            at = next((i for i, s in enumerate(self.spaces) if s.id == self.space), 0)
            if 0 <= at + step < len(self.spaces):
                go[2] = "done"
                self.emit("space-step", step)
                return True
            go[0] = step * SWIPE  # past the last: the row gives a little, and goes back
        if not motion.reduced():
            motion.cancel(self.sheet, "shift")
            self.sheet.set_property("shift", -go[0] * 0.6)
        return True

    def _swipe_end(self):
        go, self._swiped = self._swiped, None
        if go is not None and go[2] is True:
            self.slide_back()

    def slide_back(self):
        if motion.reduced():
            self.sheet.set_property("shift", 0.0)
        else:
            motion.animate(self.sheet, motion.prop(self.sheet, "shift"), 0.0, "glide")

    # -- the context menu ------------------------------------------------------

    def _popup_menu(self, widget, tab, x, y):
        self._menu_tab, self._menu_group = tab, None
        self._show_menu(widget, self.tab_menu(tab), x, y)

    def _show_menu(self, widget, menu, x, y):
        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_has_arrow(False)
        pop.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: GLib.idle_add(_unparent, p))
        # GTK puts the lines between its parts in when idle: opened before
        # that, the menu is too short by them and hides its last item.
        GLib.idle_add(lambda: pop.get_parent() and pop.popup())

    def tab_menu(self, tab):
        """The right-click menu's model for `tab`."""
        view = getattr(tab, "view", None)
        muted = bool(view is not None and view.get_is_muted())
        menu = Gio.Menu()
        if tab.url:
            info = Gio.Menu()
            info.append("Site Information…", "column.act::site-info")
            menu.append_section(None, info)
        first = Gio.Menu()
        first.append("Unpin" if tab.pinned else "Pin", "column.act::pin")
        if getattr(tab, "pair", None) is not None:
            first.append("Separate", "column.act::separate")
        elif tab is not self._active and self._active is not None and not (tab.pinned or self._active.pinned):
            first.append("Show Beside This Page", "column.act::beside")
        if not tab.pinned and len(self._tabs) > 1:
            first.append("Move to a New Window", "column.act::window")
        first.append("Duplicate", "column.act::duplicate")
        first.append("Unmute" if muted else "Mute", "column.act::mute")
        if not tab.asleep:
            first.append("Put to Sleep", "column.act::sleep")
        menu.append_section(None, first)
        into = Gio.Menu()
        for g in groups.of(self._tabs):
            if g.pinned == tab.pinned and g is not tab.group:
                into.append(g.name, f"column.act::group:{g.id}")
        word = "Folder" if tab.pinned else "Group"
        into.append(f"New {word}…", "column.act::group-new")
        first.append_submenu(f"Move to {word}", into)
        if tab.group is not None:
            first.append(f"Take Out of {word}", "column.act::group-out")
        others = [s for s in self.spaces if s.id != self.space]
        if others:
            to = Gio.Menu()
            for s in others:
                to.append(s.name, f"column.act::space:{s.id}")
            first.append_submenu("Move to Space", to)
        last = Gio.Menu()
        if not tab.pinned:
            last.append("Close Tabs After" if self.across else "Close Tabs Below", "column.act::close-below")
        last.append("Close", "column.act::close")
        menu.append_section(None, last)
        return menu

    def group_menu(self, group):
        menu, first, last = Gio.Menu(), Gio.Menu(), Gio.Menu()
        first.append("Unfold" if group.collapsed else "Fold", "column.act::fold")
        first.append("Edit…", "column.act::edit")
        last.append("Delete Folder, Keep Its Pins" if group.pinned else "Ungroup", "column.act::ungroup")
        last.append("Delete Folder and Its Pins" if group.pinned else "Close Group", "column.act::close")
        menu.append_section(None, first)
        menu.append_section(None, last)
        return menu

    def _on_menu_action(self, _action, param):
        tab = self._menu_tab
        if self._menu_group is not None:
            self.emit("group-action", self._menu_group, param.get_string())
        elif tab is not None:
            self.emit("tab-action", tab, param.get_string())


def _press(widget, to):
    motion.animate(widget, motion.prop(widget, "scale"), to, "press")


def _drop(box, widget):
    if widget.get_parent() is box:
        box.remove(widget)


def _unparent(widget):
    widget.unparent()
    return False


def _children(widget):
    c = widget.get_first_child()
    while c is not None:
        yield c
        c = c.get_next_sibling()


def _point(x, y):
    from gi.repository import Graphene
    p = Graphene.Point()
    p.x, p.y = x, y
    return p
