"""The tab column: window buttons, pins, the tabs, and the site at its foot.

Laid out like Search's sidebar. One highlight widget glides between rows on
the glide spring; rows make room on the same spring; a row gives a little
under a press. Everything that changes the browser (closing, pinning, moving
tabs) goes out as a signal for the window to act on."""

import difflib
import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import motion  # noqa: E402
from .scalebin import ScaleBin  # noqa: E402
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

_ORDER_START = ("close", "minimize", "maximize")
_ORDER_END = ("minimize", "maximize", "close")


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
    """One row's place in the list. Its height (`room`) is what moves when
    rows make room; the row inside keeps its own height and is clipped."""

    __gtype_name__ = "SeekColumnSlot"

    room = GObject.Property(type=float, default=float(PITCH), minimum=0.0, maximum=200.0)

    def __init__(self, child=None, room=PITCH):
        super().__init__()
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
        if orientation == Gtk.Orientation.VERTICAL:
            h = max(0, round(self.props.room))
            return h, h, -1, -1
        if self.child is None:
            return 0, 0, -1, -1
        return self.child.measure(orientation, -1)

    def do_size_allocate(self, width, height, baseline):
        if self.child is not None:
            h = self.child.measure(Gtk.Orientation.VERTICAL, width)[0]
            self.child.allocate(width, max(h, ROW_H), -1, None)


class Column(Gtk.Box):
    __gtype_name__ = "SeekColumn"

    # How far the column sits out past its outer edge (0 or negative). The
    # window animates it, and places a folded column by it, to slide the
    # column in and out over the page. (A negative margin would do the same
    # but makes GTK warn on every measure.)
    offset = GObject.Property(type=float, default=0.0, minimum=-4000.0, maximum=0.0)

    __gsignals__ = {
        "tab-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "tab-closed": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "tab-moved": (GObject.SignalFlags.RUN_FIRST, None, (object, int)),
        "tab-action": (GObject.SignalFlags.RUN_FIRST, None, (object, str)),
        # A click on the tab you're on: its site card, from the row.
        "tab-card": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "new-tab": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # Dropped outside every window.
        "tab-out": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # The pointer is on this tab's pin (None: it left).
        "pin-hover": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # The player's button, for a tab playing out of sight.
        "play-pause": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.settings = settings
        self.add_css_class("column")
        self.set_hexpand(False)
        self._tabs = []
        self._shown = []      # unpinned tabs, in row order
        self._slots = {}      # tab -> _Slot
        self._pins = {}       # tab -> Gtk.Button
        self._active = None
        self._highlight_to = None  # the margin-top the highlight is at or going to
        self._menu_tab = None
        self.dragging = None  # the tab being dragged from here
        self._playing = []
        self.width = clamp_width(settings["sidebar_width"])

        root = Gtk.Overlay()
        root.set_vexpand(True)
        self.append(root)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.set_child(body)

        # -- top: window buttons and pins; the empty area drags the window
        handle = Gtk.WindowHandle()
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        top.add_css_class("column-top")
        self.controls = Gtk.WindowControls(side=Gtk.PackType.START)
        self.controls.set_halign(Gtk.Align.START)
        top.append(self.controls)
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

        # -- middle: rows over a track that carries the highlight
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_vexpand(True)
        lists = Gtk.Overlay()
        track = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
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
        body.append(self.scroller)
        self._new_slot = _Slot(self._make_new_row())
        self.rows.append(self._new_slot)

        # -- what plays out of sight
        self.players = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.players.add_css_class("players")
        body.append(self.players)

        # -- foot: the site, then the menu
        foot = Gtk.Box(spacing=2)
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
        self._host.set_ellipsize(Pango.EllipsizeMode.END)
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

        # -- the width handle on the inner edge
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

        # -- the tab context menu's actions
        group = Gio.SimpleActionGroup()
        act = Gio.SimpleAction.new("act", GLib.VariantType.new("s"))
        act.connect("activate", self._on_menu_action)
        group.add_action(act)
        self.insert_action_group("column", group)

        self.set_side(settings["sidebar_side"])
        # Follow the system's button layout only while shown: a handler left on
        # the global Gtk.Settings would keep a closed window's column alive.
        self._layout_handler = None
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)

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
        self.side = "right" if side == "right" else "left"
        for c in ("left", "right"):
            self.remove_css_class(c)
        self.add_css_class(self.side)
        self._grip.set_halign(Gtk.Align.END if self.side == "left" else Gtk.Align.START)
        self.controls.set_halign(Gtk.Align.START if self.side == "left" else Gtk.Align.END)
        self._layout_controls()

    def _layout_controls(self):
        """The window's own buttons, all on the column's outer corner."""
        layout = Gtk.Settings.get_default().props.gtk_decoration_layout or ":close"
        have = {b for part in layout.split(":") for b in part.split(",")}
        if self.side == "left":
            self.controls.set_side(Gtk.PackType.START)
            self.controls.set_decoration_layout(
                ",".join(b for b in _ORDER_START if b in have) + ":")
        else:
            self.controls.set_side(Gtk.PackType.END)
            self.controls.set_decoration_layout(
                ":" + ",".join(b for b in _ORDER_END if b in have))

    def set_width(self, w):
        self.width = clamp_width(w)
        self.set_size_request(self.width, -1)
        # A FlowBox asks for room for a full line; keep that line inside the column.
        self.pins.set_max_children_per_line(max(1, (self.width - 2 * INSET + 6) // (PIN + 6)))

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
        pinned = [t for t in self._tabs if t.pinned]
        shown = [t for t in self._tabs if not t.pinned]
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
        # The highlight moves from where it is, on the same spring as the rows.
        self._place(active, glide=animate, was_row=was_row)

    def _rebuild(self, shown):
        self._slots = {}
        for child in list(_children(self.rows)):
            if child is not self._new_slot:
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
                    slot = _Slot(None)   # the place a moved row leaves behind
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
                _glide(slot, "room", PITCH)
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
        if tab is None or tab not in self._shown:
            if glide and not motion.reduced():
                motion.animate(self.highlight, motion.prop(self.highlight, "opacity"), 0.0, "quick")
            else:
                self.highlight.set_opacity(0)
            return
        y = TOP + self._shown.index(tab) * PITCH
        self._scroll_to(y)
        visible = self.highlight.get_opacity() > 0.01 and was_row
        to, self._highlight_to = self._highlight_to, y
        if glide and visible:
            if to != y:  # already on its way there: keep its speed
                _glide(self.highlight, "margin-top", y)
        else:
            motion.cancel(self.highlight, "margin-top")
            self.highlight.set_margin_top(y)
            if glide and not motion.reduced():
                motion.animate(self.highlight, motion.prop(self.highlight, "opacity"), 1.0, "quick")
            else:
                self.highlight.set_opacity(1)

    def _scroll_to(self, y):
        adj = self.scroller.get_vadjustment()
        page = adj.get_page_size()
        if page <= 0:
            # Not laid out yet: scroll once it is.
            if getattr(self, "_pending_scroll", None) is None:
                self._pending_handler = adj.connect("changed", self._scroll_later)
            self._pending_scroll = y
            return
        value = adj.get_value()
        if y - TOP < value:
            adj.set_value(max(0, y - TOP))
        elif y + PITCH > value + page:
            adj.set_value(y + PITCH - page)

    def _scroll_later(self, adj):
        if adj.get_page_size() <= 0:
            return
        adj.disconnect(self._pending_handler)
        y, self._pending_scroll = self._pending_scroll, None
        # The viewport is mid-allocation here and would ignore a new value.
        GLib.idle_add(lambda: self._scroll_to(y) and False)

    def update(self, tab):
        if tab.pinned:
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
        view = getattr(tab, "view", None)
        row.audio.set_visible(bool(view is not None and view.is_playing_audio()))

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
        self.pins.set_visible(bool(pinned))

    def _make_slot(self, tab, room=PITCH):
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

        bin_ = ScaleBin(row)
        self._add_clicks(bin_, tab, primary=True)

        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(str(id(tab))))
        src.connect("drag-begin", self._on_drag_begin, tab)
        src.connect("drag-cancel", self._on_drag_cancel)
        src.connect("drag-end", self._on_drag_end)
        bin_.add_controller(src)
        bin_.add_controller(self._drop_target(tab))

        slot = _Slot(bin_, room=room)
        slot.row = row
        self._slots[tab] = slot
        return slot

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
        if tab is not None and reason == Gdk.DragCancelReason.NO_TARGET:
            self.emit("tab-out", tab)
        return False

    def _on_drag_end(self, *_):
        self.dragging = None

    def _drop_target(self, onto):
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        target.connect("drop", lambda _t, value, x, y: self._on_drop(value, onto))
        return target

    def _on_drop(self, tab_id, onto):
        moving = next((t for t in self._tabs if str(id(t)) == tab_id), None)
        if moving is None or moving is onto or moving.pinned:
            return False
        rest = [t for t in self._tabs if t is not moving]
        index = rest.index(onto) if onto is not None else len(rest)
        self.emit("tab-moved", moving, index)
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

    # -- the context menu ------------------------------------------------------

    def _popup_menu(self, widget, tab, x, y):
        self._menu_tab = tab
        menu = self.tab_menu(tab)
        pop = Gtk.PopoverMenu.new_from_model(menu)
        pop.set_has_arrow(False)
        pop.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: GLib.idle_add(_unparent, p))
        pop.popup()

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
        last = Gio.Menu()
        if not tab.pinned:
            last.append("Close Tabs Below", "column.act::close-below")
        last.append("Close", "column.act::close")
        menu.append_section(None, last)
        return menu

    def _on_menu_action(self, _action, param):
        tab = self._menu_tab
        if tab is not None:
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
