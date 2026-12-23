"""seek://passwords: every account kept, by site. A password is read from the
keyring only when it's shown or copied."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import address, plate  # noqa: E402
from .bookmarks_page import result  # noqa: E402
from .pages import Listed  # noqa: E402
from .passwords import FILE_MOST, from_csv, place  # noqa: E402
from .web import base_domain, pin_letter  # noqa: E402

SHOWN_S = 15
DOTS = "•" * 10  # always ten: its length is nobody's business
LISTED = 300  # rows at once; the search finds the rest


class PasswordsPage(Listed):
    def __init__(self, tab):
        self.store = tab.window.app.passwords.store
        self.shown = {}  # row's label -> timer
        add = Gtk.MenuButton(label="Add", valign=Gtk.Align.CENTER)
        add.get_first_child().add_css_class("plate-pill")
        pop = Gtk.Popover()
        add.set_popover(pop)
        add.set_create_popup_func(lambda _b: self._fill_add(pop))
        self.adding = pop
        ends = (add, plate.pill("Import…", self._choose_file)) if self.store.available else ()
        super().__init__(tab, "Passwords", "Search your passwords", *ends)
        self.rows = None
        self.store.watchers.append(self._changed)

    def gone(self):
        if self._changed in self.store.watchers:
            self.store.watchers.remove(self._changed)
        self._hide_all()
        super().gone()

    def _changed(self):
        if self.get_mapped():
            self.fill()

    def fill(self):
        self.store.list(self._listed)

    def _listed(self, rows):
        if self.tab is None or self.tab.native is not self:
            return
        at = self.scroller.get_vadjustment().get_value()
        self._hide_all()
        self.empty()
        self.rows = rows
        words = self.find.get_text().lower().split()
        fit = sorted((r for r in rows if all(w in f"{r.host} {r.user}".lower() for w in words)),
                     key=lambda r: (base_domain(r.host), r.host, r.user.lower()))
        if self.store.locked:
            card = self.group("Locked")
            card.append(plate.line("The keyring is locked", "It asks for its own password",
                                   (plate.pill("Unlock", lambda: self.store.list(self._listed, unlock=True), main=True),)))
        if not self.store.available:
            self.nothing("Passwords need the desktop's keyring: sudo apt install gir1.2-secret-1")
        elif not fit and not self.store.locked:
            self.nothing("Nothing matches" if words else "Sign in somewhere and Seek offers to keep the password")
        elif fit:
            self.groups.append(plate.label(f"{len(fit):,} password{'' if len(fit) == 1 else 's'}, in the desktop's keyring",
                                           "plate-detail"))
        site = card = None
        for r in fit[:LISTED]:
            if base_domain(r.host) != site:
                site = base_domain(r.host)
                card = self.group(site)
            card.append(self._row(r))
        if len(fit) > LISTED:
            self.groups.append(plate.label("Search to find the rest", "plate-nothing", halign=Gtk.Align.CENTER))
        never = self.app.settings["passwords_never"]
        if never and not words:
            card = self.group("Never asked about")
            for host in never:
                card.append(plate.line(host, "", (plate.door("window-close-symbolic", "Ask again",
                                                             lambda h=host: self._ask_again(h)),)))
        GLib.idle_add(lambda: self.scroller.get_vadjustment().set_value(at) and False)

    def _row(self, r):
        letter = Gtk.Label(label=pin_letter(f"https://{r.host}/", r.host) or "·", valign=Gtk.Align.CENTER)
        letter.add_css_class("plate-letter")
        secret = plate.label(DOTS, "plate-secret", max_width_chars=28)
        show = plate.door("view-reveal-symbolic", f"Show for {SHOWN_S} seconds", lambda: self._show(r, secret, show))
        where = r.host + (" · not encrypted (http)" if r.scheme == "http" else "")
        row = plate.line(r.user or "No username", where, (
            secret, show, plate.door("edit-copy-symbolic", "Copy password", lambda: self._copy(r)),
            plate.door("user-trash-symbolic", "Delete", lambda: self._delete(r))), letter)
        row.kept, row.secret, row.show_it = r, secret, show
        return row

    # -- one of them -------------------------------------------------------------------

    def _read(self, r, fn):
        def got(password):
            if password is None:
                self.window.toast("The keyring didn't give it")
            else:
                fn(password)

        self.store.secret(r, got)

    def _show(self, r, secret, show):
        if secret in self.shown:
            self._hide(secret, show)
            return

        def got(password):
            if secret.get_root() is None or secret in self.shown:
                return
            secret.set_label(password)
            show.set_icon_name("view-conceal-symbolic")
            self.shown[secret] = GLib.timeout_add_seconds(SHOWN_S, lambda: self._hide(secret, show, timer=False))

        self._read(r, got)

    def _hide(self, secret, show, timer=True):
        source = self.shown.pop(secret, None)
        if timer and source:
            GLib.source_remove(source)
        secret.set_label(DOTS)
        show.set_icon_name("view-reveal-symbolic")
        return False

    def _hide_all(self):
        for secret, source in self.shown.items():
            GLib.source_remove(source)
            secret.set_label(DOTS)
        self.shown.clear()

    def _copy(self, r):
        def got(password):
            self.get_clipboard().set(password)
            self.window.toast("Password copied")

        self._read(r, got)

    def _delete(self, r):
        plate.ask(self.window, "Delete this password?", f"{r.user or 'The account'} on {r.host}. This can't be undone.",
                  "Delete", lambda: self.store.forget(r))

    def _ask_again(self, host):
        s = self.app.settings
        s["passwords_never"] = [h for h in s["passwords_never"] if h != host]
        self.fill()

    # -- more of them --------------------------------------------------------------------

    def _fill_add(self, pop):
        box = plate.vbox("plate-edit", 8)
        site = Gtk.Entry(placeholder_text="Website", width_chars=30)
        user = Gtk.Entry(placeholder_text="Username or email")
        password = Gtk.PasswordEntry(placeholder_text="Password", show_peek_icon=True)
        for e in (site, user, password):
            box.append(e)

        def save(*_):
            where = place(address.parse(site.get_text()) or "")
            for e, ok in ((site, where), (password, password.get_text())):
                (e.remove_css_class if ok else e.add_css_class)("error")
            if not where or not password.get_text():
                return
            self.store.save(where[0], user.get_text().strip(), where[1], password.get_text(),
                            lambda ok: self.window.toast("Saved in your keyring" if ok else "The keyring refused it"))
            pop.popdown()

        for e in (site, user, password):
            e.connect("activate", save)
        done = plate.pill("Save", save, main=True)
        done.set_halign(Gtk.Align.END)
        box.append(done)
        pop.fields = (site, user, password)
        pop.save = save
        pop.set_child(box)

    def _choose_file(self):
        window = self.window

        def chosen(d, res):
            try:
                file = d.open_finish(res)
                size = file.query_info("standard::size", Gio.FileQueryInfoFlags.NONE, None).get_size()
                if size > FILE_MOST:
                    window.toast("That file is too big to be passwords")
                    return
                _ok, data, _tag = file.load_contents(None)
            except GLib.Error:
                return
            self.bring(bytes(data).decode("utf-8", "replace"))

        Gtk.FileDialog(title="Passwords file (CSV)").open(window, None, chosen)

    def bring(self, text):
        """The CSV another browser or password manager exports."""
        window, found = self.window, from_csv(text)
        if not found or not found[0]:
            window.toast("There are no passwords in that file")
            return

        def done(new, updated, had, refused):
            window.toast(result(new, had, "password") + (f", {updated:,} updated" if updated else "")
                         + (f", {refused:,} refused" if refused else "") + ". Delete the file: it isn't protected")

        self.store.save_many(found[0], done)
