"""What a sign-in shows in the window: the accounts under its box, and the
offer to keep a password. Neither takes the caret from the page."""

import time
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, GLib, Graphene, Gtk, Pango  # noqa: E402

from . import plate  # noqa: E402
from .web import base_domain  # noqa: E402  # noqa: E402

SHOWN_S = 0.5     # a list that has only just appeared takes no click meant for the page
GOING_MS = 150    # a click on the list may move the caret first
OFFER_S = 60      # a password isn't held for longer, waiting for an answer
MOST = 6


def _text(text, css, **props):
    w = Gtk.Label(label=text, xalign=0, ellipsize=Pango.EllipsizeMode.END, **props)
    w.add_css_class(css)
    return w


class SignIn:
    def __init__(self, window):
        self._window = weakref.ref(window)
        window.connect("notify::focus-widget", lambda *_: self._focus_moved())
        self.pop = None
        self._same = None
        self.tab = None
        self.rows = []       # [(button, function)]
        self.at = -1
        self.url = ""
        self._since = 0.0
        self._going = 0
        self.card = None     # the offer
        self._offer_timer = 0

    @property
    def window(self):
        return self._window()

    def _focus_moved(self):
        if self.tab is not None and self.window.get_focus() is not self.tab.view:
            self.close()

    # -- the accounts ----------------------------------------------------------------

    def is_open(self):
        return self.pop is not None

    def hang(self, tab, rect, accounts, name_only, locked):
        """Show `accounts` under the box at `rect` (the page's own pixels)."""
        w = self.window
        if w is None or tab.view is None or not tab.view.get_mapped() or w.get_focus() is not tab.view:
            return
        self._stay()
        zoom = tab.view.get_zoom_level()
        x, y, width, height = (n * zoom for n in rect)
        ok, at = tab.view.compute_point(w.card, Graphene.Point().init(x, y))
        if not ok:
            return
        spot = Gdk.Rectangle()
        spot.x, spot.y, spot.width, spot.height = int(at.x), int(at.y), max(1, int(width)), max(1, int(height))
        same = (tab, tab.signin_url, accounts, name_only, locked)
        if self.pop is not None and same == self._same:
            self.pop.set_pointing_to(spot)  # it scrolled
            return
        self.close()
        self._same = same
        self.tab, self.url = tab, tab.signin_url
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("menu-box")
        passwords = w.app.passwords
        url = tab.signin_url
        for kept in accounts[:MOST]:
            self._row(box, kept.user or "No username", kept.host,
                      lambda k=kept: passwords.fill(tab, url, k, name_only))
        if locked:
            self._row(box, "Unlock your passwords", "The keyring asks for its own password",
                      lambda: passwords.store.list(lambda _r: tab.run("window.__seekForms && window.__seekForms.look()"), unlock=True))
        pop = Gtk.Popover(autohide=False, has_arrow=False, can_focus=False, position=Gtk.PositionType.BOTTOM,
                          halign=Gtk.Align.START, child=box)
        pop.add_css_class("accounts")
        pop.set_size_request(max(220, min(360, int(width))), -1)
        pop.set_offset(0, 4)
        pop.set_parent(w.card)
        pop.set_pointing_to(spot)
        self.pop = pop
        self._since = time.monotonic()
        pop.popup()

    def _row(self, box, title, detail, fn):
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        words.append(_text(title, "account-name"))
        words.append(_text(detail, "dim"))
        b = Gtk.Button(child=words, can_focus=False, focus_on_click=False)
        b.add_css_class("flat")
        b.add_css_class("menu-item")
        i = len(self.rows)
        b.connect("clicked", lambda _b: self.pick(i))
        self.rows.append((b, fn))
        box.append(b)

    def pick(self, i):
        tab = self.tab
        if tab is None or time.monotonic() - self._since < SHOWN_S:
            return
        fn, url = self.rows[i][1], self.url
        self.close()
        if tab.signin_url == url:
            fn()

    def key(self, keyval, state):
        """The arrows, Return and Escape, while the list is up."""
        if state:
            return False
        if keyval == Gdk.KEY_Escape:
            self.tab.run("window.__seekForms && window.__seekForms.away()")
            self.close()
            return True
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            n = len(self.rows)
            step = 1 if keyval == Gdk.KEY_Down else -1
            self.at = (self.at + step) % n if self.at >= 0 else (0 if step > 0 else n - 1)
            for i, (b, _fn) in enumerate(self.rows):
                (b.add_css_class if i == self.at else b.remove_css_class)("chosen")
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and self.at >= 0:
            self.pick(self.at)
            return True
        return False

    def close(self, tab=None, soon=False):
        """Put the list away; with `tab`, only if it is that tab's."""
        if tab is not None:
            tab.caret = None
            if tab is not self.tab:
                return
        if soon:
            if not self._going:
                self._going = GLib.timeout_add(GOING_MS, self._gone)
            return
        self._stay()
        pop, self.pop, self.tab, self.rows, self.at = self.pop, None, None, [], -1
        self._same = None
        if pop is not None:
            pop.popdown()
            GLib.idle_add(lambda: (pop.set_child(None), pop.unparent(), False)[2])  # after the click that asked

    def _gone(self):
        self._going = 0
        self.close()
        return False

    def _stay(self):
        if self._going:
            GLib.source_remove(self._going)
            self._going = 0

    # -- the offer ------------------------------------------------------------------

    def offer(self, host, user, scheme, password, changed):
        w = self.window
        if w is None:
            return
        self.drop_offer()
        store, passwords = w.app.passwords.store, w.app.passwords
        name = base_domain(host)
        plate.load_css()
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, halign=Gtk.Align.END, valign=Gtk.Align.START,
                       margin_top=10, margin_end=12)
        card.add_css_class("find-bar")
        card.add_css_class("save-offer")
        card.append(_text(f"Update the password for {name}?" if changed else f"Save the password for {name}?", "account-name",
                          max_width_chars=44))
        card.append(_text(user or "No username", "dim", max_width_chars=44))
        buttons = Gtk.Box(spacing=6)

        def button(text, fn, main=False):
            b = Gtk.Button(label=text, focus_on_click=False)
            b.add_css_class("plate-pill")
            if main:
                b.add_css_class("main")
            b.connect("clicked", lambda _b: (self.drop_offer(), fn()))
            buttons.append(b)
            return b

        def saved(ok):
            w.toast("Saved in your keyring" if ok else "The keyring refused it")

        card.save = button("Update" if changed else "Save", lambda: store.save(host, user, scheme, password, saved), main=True)
        card.later = button("Not Now", lambda: None)
        card.never = button("Never for This Site", lambda: passwords.never(host))
        card.append(buttons)
        self.card = card
        w.card.add_overlay(card)
        self._offer_timer = GLib.timeout_add_seconds(OFFER_S, lambda: self.drop_offer(timer=False))

    def drop_offer(self, timer=True):
        if timer and self._offer_timer:
            GLib.source_remove(self._offer_timer)
        self._offer_timer = 0
        card, self.card = self.card, None
        w = self.window
        if card is not None and w is not None:
            GLib.idle_add(lambda: (card.get_parent() is not None and w.card.remove_overlay(card), False)[1])
        return False

    def gone(self):
        """The window is closing."""
        self.close()
        self.drop_offer()
