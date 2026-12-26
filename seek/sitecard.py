"""The site card: what belongs to the page you are on, in one place.

Search's site card (Sources/Search/SiteCard.swift), in Seek's palette: the
site and how private the connection is, its address, its zoom, whether the
blocker works there, what it was allowed this session, what you've hidden on
it, and the few things you do to a page. A click on the site at the column's
foot, on the tab you are on, the tab menu's Site Information… or Ctrl+I
opens it.

It never takes the keys: the caret stays where it was, in the address field
or the page. Esc, a click anywhere else, or one of its actions puts it away.
The window does that part (BrowserWindow.open_site_card); this module is the
card, and the words on it.
"""

import json
import os
import re
import weakref
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import folders  # noqa: E402
from .scalebin import ScaleBin, cut  # noqa: E402
from .names import display  # noqa: E402
from .web import host_of  # noqa: E402

LEAST = 340  # high, however small the window: it may reach outside it
WIDTH = 320
GAP_FROM_ANCHOR = 6

SAFE = "Private connection: what you send can't be read on the way"
UNSAFE = "Not secure: anyone on the network can see what you send"
BAD_CERT = "Not secure: this site couldn't prove who it is, so someone could read what you send"
OWN_FILE = "Your own file"

PERMISSION_NAMES = {
    "camera": "Camera",
    "microphone": "Microphone",
    "location": "Location",
    "notifications": "Notifications",
}


# -- the words (no widgets: tests/unit/test_sitecard.py) --------------------------

def connection(url, cert_errors=False):
    """(kind, words, icon) for a page's connection: kind is "safe", "unsafe"
    or "file". None for a page that has none to speak of (about:blank)."""
    scheme = (url or "").split(":", 1)[0].lower() if ":" in (url or "") else ""
    if scheme == "https":
        if cert_errors:
            return "unsafe", BAD_CERT, "channel-insecure-symbolic"
        return "safe", SAFE, "channel-secure-symbolic"
    if scheme == "http":
        return "unsafe", UNSAFE, "channel-insecure-symbolic"
    if scheme == "file":
        return "file", OWN_FILE, "x-office-document-symbolic"
    return None


def heading(url, title=""):
    """(name, under): the card's first line, in ink, and the dim one under
    it. A site is named by its page's title over its host; a file by its
    name over its folder."""
    try:
        parts = urlparse(url or "")
    except ValueError:
        parts = None
    if parts is not None and parts.scheme == "file":
        path = unquote(parts.path) or "/"
        return (os.path.basename(path.rstrip("/")) or path), (os.path.dirname(path.rstrip("/")) or "/")
    host = ""
    if parts is not None and parts.netloc:
        host = parts.netloc.rsplit("@", 1)[-1].removeprefix("www.")
    under = host or (url or "")
    name = (title or "").strip() or host_of(url) or under
    return name, under


def rules_line(status, count=None):
    """The blocker in a few words, under its switch: how many rules it has
    ("140,123 rules", also while new lists compile), else what it's doing."""
    if count:
        return f"{count} rules"
    status = status or ""
    if status.startswith("On") and "·" in status:
        return status.split("·", 1)[1].strip()
    return status


def hidden_count(n):
    return f"{n} thing{'' if n == 1 else 's'} hidden on this site"


_TAG_WORDS = {
    "div": "Box", "span": "Text", "p": "Paragraph", "a": "Link", "img": "Image", "picture": "Image",
    "video": "Video", "audio": "Audio", "iframe": "Embedded frame", "aside": "Side panel",
    "nav": "Navigation", "header": "Header", "footer": "Footer", "section": "Section",
    "article": "Article", "main": "Main content", "ul": "List", "ol": "List", "li": "List item",
    "button": "Button", "form": "Form", "input": "Field", "table": "Table", "figure": "Figure",
    "svg": "Drawing", "dialog": "Dialog", "ins": "Inserted box", "blockquote": "Quote",
    **{f"h{i}": "Heading" for i in range(1, 7)},
}


def _identifier(text, i):
    """The CSS identifier starting at text[i], unescaped, and where it ends."""
    out = []
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            m = re.match(r"[0-9a-fA-F]{1,6} ?", text[i + 1:])
            if m:
                code = int(m.group().strip(), 16)
                out.append(chr(code) if 0 < code <= 0x10FFFF else "�")
                i += 1 + len(m.group())
            else:
                out.append(text[i + 1])
                i += 2
        elif c.isalnum() or c in "-_" or ord(c) > 127:
            out.append(c)
            i += 1
        else:
            break
    return "".join(out), i


def _last_compound(sel):
    """The last compound selector of `sel` (what the element itself is),
    leaving escapes, brackets and parentheses whole."""
    start, depth, i = 0, 0, 0
    while i < len(sel):
        c = sel[i]
        if c == "\\":
            m = re.match(r"[0-9a-fA-F]{1,6} ?", sel[i + 1:])
            i += 1 + (len(m.group()) if m else 1)
            continue
        if c in "([":
            depth += 1
        elif c in ")]":
            depth = max(0, depth - 1)
        elif depth == 0 and (c.isspace() or c in ">+~"):
            start = i + 1
        i += 1
    return sel[start:].strip()


def describe_selector(sel):
    """A hidden element named in plain words: what its tag is, and its first
    class or id. "div.promo-box:nth-of-type(2)" is Box “promo-box”."""
    compound = _last_compound((sel or "").strip())
    tag, i = _identifier(compound, 0) if compound[:1] not in ("#", ".", "[", ":", "*") else ("", 0)
    name = ""
    while i < len(compound) and not name:
        c = compound[i]
        if c in "#." and i + 1 < len(compound):
            name, i = _identifier(compound, i + 1)
        elif c in "[(":
            close = "]" if c == "[" else ")"
            j = compound.find(close, i)
            i = len(compound) if j < 0 else j + 1
        else:
            i += 1
    tag = tag.lower()
    word = _TAG_WORDS.get(tag) or (f"{tag} element" if tag else "Element")
    return f"{word} “{name}”" if name else word


# -- the card --------------------------------------------------------------------------

def _label(text, *classes, wrap=False, ellipsize=None, xalign=0.0):
    lab = Gtk.Label(label=text, xalign=xalign)
    for c in classes:
        lab.add_css_class(c)
    if wrap:
        lab.set_wrap(True)
        lab.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize is not None:
        lab.set_ellipsize(ellipsize)
    if wrap or ellipsize is not None:
        # Asks for little and takes the row: the card stays 320 wide.
        lab.set_max_width_chars(1)
        lab.set_hexpand(True)
    return lab


def _button(child, tooltip=None, *classes):
    b = Gtk.Button()
    if isinstance(child, str):
        b.set_label(child)
    else:
        b.set_child(child)
    b.add_css_class("flat")
    for c in classes:
        b.add_css_class(c)
    b.set_focus_on_click(False)  # a click on the card never moves the caret
    b.set_valign(Gtk.Align.CENTER)
    if tooltip:
        b.set_tooltip_text(tooltip)
    return b


def _row(*classes, vertical=False, spacing=8):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                  spacing=spacing)
    box.add_css_class("card-row")
    for c in classes:
        box.add_css_class(c)
    return box


class SiteCard(Gtk.Popover):
    """The card itself: a popover that never takes the focus (autohide off,
    so it holds no grab), rebuilt from the tab each time it opens."""

    __gtype_name__ = "SeekSiteCard"

    @property
    def window(self):
        return self._window()

    def __init__(self, window):
        super().__init__()
        self._window = weakref.ref(window)  # the window holds the card
        self.tab = None
        self.anchor = None
        self.expanded = False   # the hidden things' list, open
        self._revealed = None   # (host, selector) shown on the page while its row is hovered
        self.set_autohide(False)
        self.set_has_arrow(False)
        self.set_focusable(False)
        self.add_css_class("site-card")
        # With its lists open it can be taller than a small screen, and GTK
        # closes a popover that has no room: it scrolls instead.
        self._view = Gtk.Viewport(scroll_to_focus=True)
        self._scroller = Gtk.ScrolledWindow(child=self._view, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                            propagate_natural_width=True)
        self._bin = ScaleBin(self._scroller)
        self.set_child(self._bin)
        self.connect("closed", lambda *_: self._on_closed())

    # -- opening and closing ---------------------------------------------------

    def is_open(self):
        return self.get_visible() and self.tab is not None

    def open(self, tab, parent, rect, position, anchor=None):
        """Show the card for `tab`, as a child of `parent` pointing at `rect`
        (in the parent's coordinates); `anchor` is what opened it."""
        if self.get_parent() is not parent:
            if self.get_parent() is not None:
                self.unparent()
            self.set_parent(parent)
        self.tab = tab
        self.anchor = anchor
        self.set_pointing_to(rect)
        self.set_position(position)
        # Beside a row, its top lines up with the row's; a little off what it hangs from.
        P = Gtk.PositionType
        self.set_valign(Gtk.Align.START if position in (P.LEFT, P.RIGHT) else Gtk.Align.FILL)
        self.set_halign(Gtk.Align.START if position in (P.TOP, P.BOTTOM) else Gtk.Align.FILL)
        gap = GAP_FROM_ANCHOR
        self.set_offset(*{P.RIGHT: (gap, -6), P.LEFT: (-gap, -6), P.TOP: (0, -gap), P.BOTTOM: (0, gap)}[position])
        tall, y = self.window.get_height(), rect.y
        room = {P.BOTTOM: tall - y - rect.height, P.TOP: y}.get(position, tall) - 2 * gap - 16
        self._scroller.set_max_content_height(max(LEAST, room))
        self.rebuild()
        self._scroller.get_vadjustment().set_value(0)
        self.popup()
        self._bin.come_in()

    def place(self, tab, anchor):
        """(parent, rect, side, anchor) for the card of `tab`. Its parent is the window's
        content, which has no gestures of its own: a click inside a popover
        also goes through its parent's, and a row's would take it for a
        click on the row."""
        w = self.window
        col = w.column
        P = Gtk.PositionType
        away = {"left": P.RIGHT, "right": P.LEFT, "top": P.BOTTOM, "bottom": P.TOP}[col.side]
        side = away
        if anchor is None:
            if tab is w.peek_panel.tab and w.peek_panel.is_open():
                anchor, side = w.peek_panel.host, Gtk.PositionType.BOTTOM
            elif not w.folded or w.column_shown:
                anchor = col.anchor_for(tab) or (col.site_button if col.site_button.get_visible() else None)
        if anchor is col.site_button:
            side = away if col.across else Gtk.PositionType.TOP
        elif anchor is w.bar.site:
            side = Gtk.PositionType.BOTTOM
        rect = Gdk.Rectangle()
        ok, b = anchor.compute_bounds(w.root) if anchor is not None and anchor.get_mapped() else (False, None)
        if ok:
            rect.x, rect.y = int(b.get_x()), int(b.get_y())
            rect.width, rect.height = max(1, int(b.get_width())), max(1, int(b.get_height()))
        else:
            # Nothing to hang from (the column folded away): the page's top corner.
            ok, b = w.card.compute_bounds(w.root)
            x = (int(b.get_x()) if ok else w.card.get_margin_top()) + 24
            if col.side == "right" and ok:
                x = int(b.get_x() + b.get_width()) - 24
            rect.x, rect.y, rect.width, rect.height = x, (int(b.get_y()) if ok else w.card.get_margin_top()) + 8, 1, 1
            side = Gtk.PositionType.BOTTOM
        return w.root, rect, side, anchor

    def anchor_hit(self, widget):
        """Whether `widget` is what opened the card, or inside it."""
        a = self.anchor
        return a is not None and widget is not None and (widget is a or widget.is_ancestor(a))

    def close(self):
        if self.get_visible():
            self.popdown()  # "closed" does the rest
        else:
            self._on_closed()

    def _on_closed(self):
        self._unreveal()
        self._bin.settle()
        self.tab = None
        self.anchor = None
        self.expanded = False

    def act(self, fn):
        """One of the card's actions: the card goes first, then it's done
        (a print dialog or the find bar shouldn't come up under it)."""
        self.close()
        GLib.idle_add(lambda: (fn(), False)[1])

    # -- what's on it -------------------------------------------------------------

    def rebuild(self):
        """Each part gives its row, or None when it has nothing to say here."""
        if self.window is None or self.tab is None:
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("site-card-box")
        box.set_size_request(WIDTH, -1)
        self.sections = {}
        url = self.tab.url or ""
        host = display(host_of(url))
        site = host if url.startswith(("http://", "https://")) else ""
        for name, row in (
            ("head", self._head(url)), ("connection", self._connection(url)), ("address", self._address(url)),
            ("zoom", self._zoom_row()), ("blocking", self._blocking(site)), ("dusk", self._dusk(site)),
            ("awake", self._awake(site)), ("folder", self._folder(site)),
            ("permissions", self._permissions(host)), ("hidden", self._hidden(host)), ("actions", self._actions()),
        ):
            if row is not None:
                box.append(row)
                self.sections[name] = row
        old = self._view.get_child()
        self._view.set_child(box)
        if old is not None:
            # After the click that may have asked for this has finished.
            GLib.idle_add(lambda: (cut(old), False)[1])

    def _head(self, url):
        """The site, and its host."""
        name, under = heading(url, self.tab.title)
        head = _row("card-head", vertical=True, spacing=1)
        self.name_label = _label(name, "card-name", ellipsize=Pango.EllipsizeMode.END)
        self.host_label = _label(under, "card-host", ellipsize=Pango.EllipsizeMode.MIDDLE)
        head.append(self.name_label)
        head.append(self.host_label)
        return head

    def _connection(self, url):
        """The connection."""
        conn = connection(url, url.startswith("https://") and not self.tab.safe)
        if conn is None:
            return None
        kind, words, icon = conn
        row = _row("card-connection", spacing=10)
        self.lock = Gtk.Image.new_from_icon_name(icon)
        self.lock.set_pixel_size(14)
        self.lock.add_css_class("lock")
        self.lock.add_css_class(kind)
        self.lock.set_valign(Gtk.Align.START)
        self.connection_label = _label(words, "card-text", wrap=True)
        row.append(self.lock)
        row.append(self.connection_label)
        return row

    def _address(self, url):
        row = _row("card-address-row")
        self.address = _label(url, "card-address", wrap=True)
        self.address.set_wrap_mode(Pango.WrapMode.CHAR)
        self.address.set_lines(3)
        self.address.set_ellipsize(Pango.EllipsizeMode.END)
        self.address.set_selectable(True)
        self.address.set_valign(Gtk.Align.CENTER)
        self.copy_button = _button("Copy", "Copy the address (Ctrl+Shift+C)", "card-pill")
        self.copy_button.connect("clicked", lambda *_: self._copy())
        row.append(self.address)
        row.append(self.copy_button)
        return row

    def _zoom_row(self):
        row = _row("card-zoom")
        row.append(_label("Zoom", "card-text", ellipsize=Pango.EllipsizeMode.END))
        self.zoom_out = _button(Gtk.Image.new_from_icon_name("list-remove-symbolic"), "Zoom Out (Ctrl+−)", "card-step")
        self.zoom_reset = _button(self._percent(), "Actual Size (Ctrl+0)", "card-percent")
        self.zoom_in = _button(Gtk.Image.new_from_icon_name("list-add-symbolic"), "Zoom In (Ctrl++)", "card-step")
        self.zoom_out.connect("clicked", lambda *_: self._zoom(-0.1))
        self.zoom_reset.connect("clicked", lambda *_: self._zoom(0))
        self.zoom_in.connect("clicked", lambda *_: self._zoom(0.1))
        for b in (self.zoom_out, self.zoom_reset, self.zoom_in):
            b.set_sensitive(self.tab.view is not None)
            row.append(b)
        return row

    def _blocking(self, host):
        """The blocker, for this site."""
        if not host:
            return None
        row = _row("card-blocking")
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        words.set_hexpand(True)
        words.append(_label("Block ads and trackers", "card-text", ellipsize=Pango.EllipsizeMode.END))
        shield = self.window.app.shield
        self.rules_label = _label(rules_line(shield.status, shield.rule_count()), "card-dim",
                                  ellipsize=Pango.EllipsizeMode.END)
        words.append(self.rules_label)
        row.append(words)
        self.blocking = Gtk.Switch()
        self.blocking.set_focus_on_click(False)
        self.blocking.set_valign(Gtk.Align.CENTER)
        self.blocking.set_active(not shield.is_allowed(host))
        self.blocking.connect("notify::active", lambda s, _p: self._set_blocking(host, s.get_active()))
        row.append(self.blocking)
        return row

    def _dusk(self, host):
        """Dark pages, for this site."""
        tab, dusk = self.tab, self.window.app.dusk
        if not host or not dusk.active or tab.reading:
            return None
        row = _row("card-dusk")
        text = _label("Darken this site", "card-text", ellipsize=Pango.EllipsizeMode.END)
        text.set_hexpand(True)
        row.append(text)
        self.dusk = Gtk.Switch(focus_on_click=False, valign=Gtk.Align.CENTER, active=tab.darkened)
        self.dusk.connect("notify::active", lambda s, _p: dusk.choose(tab, s.get_active()))
        row.append(self.dusk)
        return row

    def _awake(self, host):
        """Never asleep, for this site."""
        tab = self.tab
        if not host:
            return None
        row = _row("card-awake")
        text = _label("Keep this site awake", "card-text", ellipsize=Pango.EllipsizeMode.END)
        text.set_hexpand(True)
        text.set_tooltip_text("Its tabs never sleep or close by themselves. They hold their memory for as long as they're open")
        row.append(text)
        self.awake = Gtk.Switch(focus_on_click=False, valign=Gtk.Align.CENTER, active=tab.kept_awake)
        self.awake.connect("notify::active", lambda s, _p: tab.keep_awake(s.get_active()))
        row.append(self.awake)
        return row

    def _folder(self, site):
        """Where its downloads go. Not from a private window: a site with a
        folder is written down."""
        host = host_of(self.tab.url or "")
        if not site or self.tab.profile.private:
            return None
        settings = self.window.app.settings
        of = folders.site_for(settings, host)
        row = _row("card-folder")
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        words.append(_label("Save downloads in", "card-text", ellipsize=Pango.EllipsizeMode.END))
        now = folders.rules(settings)[of] if of else folders.general(settings)
        self.folder_label = _label(folders.short(now), "card-dim", ellipsize=Pango.EllipsizeMode.MIDDLE)
        words.append(self.folder_label)
        row.append(words)
        if of:
            self.folder_reset = _button("Reset", f"Save downloads from {display(of)} as usual again", "card-pill")
            self.folder_reset.connect("clicked", lambda *_: (folders.set_site(settings, of, None), self.rebuild()))
            row.append(self.folder_reset)
        choose = _button("Choose…", None, "card-pill")
        choose.connect("clicked", lambda *_: self._choose_folder(host))
        row.append(choose)
        return row

    def _choose_folder(self, host):
        from .folders_card import choose_for
        window = self.window
        self.act(lambda: choose_for(window, host))

    def _permissions(self, host):
        """What the site was allowed or refused this session."""
        given = self.window.profile.permissions.of(host) if host else []
        if not given:
            return None
        sect = _row("card-permissions", vertical=True, spacing=0)
        sect.append(_label("Permissions", "card-section-title"))
        self.forget_buttons = {}
        for kind, allowed in given:
            line = Gtk.Box(spacing=8)
            line.add_css_class("card-line")
            line.append(_label(PERMISSION_NAMES[kind], "card-text", ellipsize=Pango.EllipsizeMode.END))
            state = _label("Allowed" if allowed else "Refused", "card-dim")
            state.set_hexpand(False)
            line.append(state)
            forget = _button("Forget", f"Ask again next time {host} wants your {PERMISSION_NAMES[kind].lower()}",
                             "card-pill")
            forget.connect("clicked", lambda _b, k=kind: self._forget(host, k))
            line.append(forget)
            self.forget_buttons[kind] = forget
            sect.append(line)
        return sect

    def _hidden(self, host):
        """What you've hidden on the site."""
        hidden = list(self.window.app.hidden.get(host, [])) if host else []
        if not hidden:
            return None
        sect = _row("card-hidden", vertical=True, spacing=0)
        toggle = Gtk.Box(spacing=8)
        self.hidden_label = _label(hidden_count(len(hidden)), "card-text", ellipsize=Pango.EllipsizeMode.END)
        toggle.append(self.hidden_label)
        chevron = Gtk.Image.new_from_icon_name("pan-down-symbolic" if self.expanded else "pan-end-symbolic")
        chevron.add_css_class("card-dim")
        toggle.append(chevron)
        self.hidden_toggle = _button(toggle, None, "card-disclosure")
        self.hidden_toggle.connect("clicked", lambda *_: self._expand(not self.expanded))
        sect.append(self.hidden_toggle)
        self.hidden_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.hidden_list.set_visible(self.expanded)
        self.hidden_rows = []
        for sel in hidden:
            line = Gtk.Box(spacing=8)
            line.add_css_class("card-line")
            line.add_css_class("card-hidden-row")
            line.set_tooltip_text(sel)
            line.append(_label(describe_selector(sel), "card-text", ellipsize=Pango.EllipsizeMode.END))
            back = _button("Bring back", None, "card-pill")
            back.connect("clicked", lambda _b, s=sel: self._unhide(host, s))
            line.append(back)
            hover = Gtk.EventControllerMotion()
            hover.connect("enter", lambda *_a, s=sel: self._reveal(host, s))
            hover.connect("leave", lambda *_a, s=sel: self._unreveal(s))
            line.add_controller(hover)
            line.selector, line.back = sel, back
            self.hidden_rows.append(line)
            self.hidden_list.append(line)
        self.bring_back_all = _button("Bring back all", None, "card-pill", "card-all")
        self.bring_back_all.set_halign(Gtk.Align.END)
        self.bring_back_all.connect("clicked", lambda *_: self._unhide(host, None))
        self.hidden_list.append(self.bring_back_all)
        sect.append(self.hidden_list)
        return sect

    def _actions(self):
        """What you do to the page."""
        w, tab = self.window, self.tab
        row = _row("card-actions", spacing=0)
        row.set_homogeneous(True)
        in_column = tab in w.tabs
        has_page = tab.view is not None
        self.actions = {}
        for key, icon, label, tip, fn, ok in (
            ("reader", "x-office-document-symbolic", "Reader", "Reading Mode (Ctrl+Shift+R)",
             lambda: w.toggle_reader(tab), has_page),
            ("hide", "view-conceal-symbolic", "Hide", "Hide Elements… (Ctrl+Shift+H)",
             lambda: w.start_hiding(tab), has_page),
            ("float", "view-restore-symbolic", "Float", "Float the Video (Ctrl+Shift+P)",
             lambda: w.app.toggle_float(tab), has_page and in_column),
            ("find", "edit-find-symbolic", "Find", "Find on Page (Ctrl+F)", w.open_find, has_page),
            ("print", "printer-symbolic", "Print", "Print… (Ctrl+P)", lambda: w.print_page(tab), has_page),
            ("pin", "view-pin-symbolic", "Unpin" if tab.pinned else "Pin",
             "Unpin Tab" if tab.pinned else "Pin Tab (Ctrl+D)", lambda: w.toggle_pin(tab), in_column),
        ):
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            img = Gtk.Image.new_from_icon_name(icon)
            img.set_pixel_size(16)
            inner.append(img)
            inner.append(_label(label, "card-action-label", xalign=0.5))
            b = _button(inner, tip, "card-action")
            b.set_sensitive(ok)
            b.connect("clicked", lambda _b, f=fn: self.act(f))
            row.append(b)
            self.actions[key] = b
        return row

    def _percent(self):
        v = self.tab.view if self.tab is not None else None
        return f"{int(round((v.get_zoom_level() if v else 1.0) * 100))}%"

    # -- what its controls do ------------------------------------------------------

    def _copy(self):
        tab = self.tab
        self.act(lambda: self.window.copy_url(tab))

    def _zoom(self, step):
        w = self.window
        if w is not None and self.tab is not None:
            w.zoom(step, self.tab)
            self.zoom_reset.set_label(self._percent())

    def _set_blocking(self, host, on):
        w = self.window
        if w is not None and w.app.shield.is_allowed(host) == on:
            w.set_blocking(host, on)

    def _forget(self, host, kind):
        w = self.window
        if w is not None:
            w.profile.permissions.forget(host, kind)
            self.rebuild()

    def _expand(self, on):
        self.expanded = on
        self.rebuild()

    def _unhide(self, host, selector):
        w = self.window
        if w is None:
            return
        self._unreveal()
        w.app.unhide(host, selector)
        self.rebuild()

    def _reveal(self, host, selector):
        """Lift the rule hiding `selector` and outline what it hides, while
        the pointer is on its row."""
        w, tab = self.window, self.tab
        if w is None or tab is None:
            return
        self._revealed = (host, selector)
        w.app.content.apply_hidden(w.app.hidden, reveal=self._revealed)
        tab.run(f"__seek.outline({json.dumps(selector)})")

    def _unreveal(self, selector=None):
        if self._revealed is None or (selector is not None and self._revealed[1] != selector):
            return
        self._revealed = None
        w = self.window
        if w is not None:
            w.app.content.apply_hidden(w.app.hidden)
        if self.tab is not None:
            self.tab.run("__seek.outline(null)")
