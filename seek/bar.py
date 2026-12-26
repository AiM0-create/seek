"""The row above the page: back, forward, reload, the address, and the
site's card, and a menu for the page. There unless it's switched off (Settings, Appearance).

It sits inside the card. A click on the address edits it in place: the field
opens over it. The rest of the row moves the window, as a title bar does."""

import weakref

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from .address import is_local  # noqa: E402
from .menu import Menu  # noqa: E402
from .web import at_rest, host_of  # noqa: E402

DIM = 0.55  # of the address, all but the name


class AddressBar(Gtk.WindowHandle):
    def __init__(self, window):
        super().__init__(visible=False)
        self._window = weakref.ref(window)
        row = Gtk.Box(spacing=2)
        row.add_css_class("address-bar")
        self.back = self._button("go-previous-symbolic", "Back (Alt+←)", lambda v: v.go_back())
        self.forward = self._button("go-next-symbolic", "Forward (Alt+→)", lambda v: v.go_forward())
        self.reload = self._button("view-refresh-symbolic", "Reload (Ctrl+R)",
                                   lambda v: v.stop_loading() if v.is_loading() else v.reload())
        self.label = Gtk.Label(xalign=0, hexpand=True)
        self.label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.address = Gtk.Button(child=self.label, hexpand=True, valign=Gtk.Align.CENTER, margin_start=6, margin_end=6)
        self.address.add_css_class("address")
        self.address.set_tooltip_text("Search or enter address (Ctrl+L)")
        self.address.connect("clicked", lambda _b: self._window().field.open("go"))
        self.lock = Gtk.Image()
        self.site = Gtk.Button(child=self.lock, valign=Gtk.Align.CENTER, tooltip_text="Site Information (Ctrl+I)")
        self.site.connect("clicked", lambda b: self._window().open_site_card(self._window().active, b))
        self.film = Gtk.Button(label="Float", valign=Gtk.Align.CENTER, visible=False)
        self.film.add_css_class("film")
        self.film.connect("clicked", lambda _b: self._window().app.toggle_float())
        self.tabs = Gtk.Button(icon_name="sidebar-show-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Show the Tabs (Ctrl+S)",
                               visible=False)  # while they are collapsed
        self.tabs.connect("clicked", lambda _b: self._window().fold(False))
        self.menu = Menu()
        self.more = Gtk.MenuButton(icon_name="view-more-symbolic", valign=Gtk.Align.CENTER, tooltip_text="This Page",
                                   popover=self.menu)
        me = weakref.ref(self)  # held by C, where a strong one would keep a closed window
        self.more.set_create_popup_func(lambda _b: me()._fill())
        self.row = row
        for w in (self.tabs, self.back, self.forward, self.reload, self.address, self.film, self.site, self.more):
            row.append(w)
        self.set_child(row)

    def _button(self, icon, tip, act):
        b = Gtk.Button.new_from_icon_name(icon)
        b.set_valign(Gtk.Align.CENTER)
        b.set_tooltip_text(tip)

        def clicked(_b):
            tab = self._window().active
            if tab is not None and tab.view is not None:
                act(tab.view)

        b.connect("clicked", clicked)
        return b

    def take_controls(self, controls, end):
        """The window's own buttons, at the end the desktop has them."""
        if controls.get_parent() is not None:
            controls.get_parent().remove(controls)
        self.row.append(controls) if end else self.row.prepend(controls)

    def show(self, tab):
        """What the row says about the tab in front (None: there is none)."""
        if not self.get_visible():
            return
        view = tab.view if tab is not None else None
        self.back.set_sensitive(view is not None and view.can_go_back())
        self.forward.set_sensitive(view is not None and view.can_go_forward())
        self.reload.set_sensitive(view is not None)
        self.more.set_sensitive(view is not None)
        floating = tab is not None and tab.floating
        self.film.set_visible(floating or tab is not None and tab.film and view is not None)
        self.film.set_label("Bring Back" if floating else "Float")
        self.film.set_tooltip_text("Bring the Video Back (Ctrl+Shift+P)" if floating else "Float the Video (Ctrl+Shift+P)")
        loading = tab is not None and tab.loading
        self.reload.set_icon_name("process-stop-symbolic" if loading else "view-refresh-symbolic")
        self.reload.set_tooltip_text("Stop (Esc)" if loading else "Reload (Ctrl+R)")
        url = tab.url if tab is not None else ""
        if url and url != "about:blank" and tab.native is None:
            before, name, after = (GLib.markup_escape_text(p) for p in at_rest(url))
            dim = lambda t: f'<span alpha="{int(DIM * 100)}%">{t}</span>' if t else ""  # noqa: E731
            plain = url.startswith("http://") and not tab.failed and not is_local(host_of(url))
            self.label.set_markup(dim("Not secure — " if plain else "") + dim(before)
                                  + f'<span weight="500">{name}</span>' + dim(after))
        elif tab is not None and tab.native is not None:
            self.label.set_label(tab.title)
        else:
            self.label.set_markup(f'<span alpha="{int(DIM * 100)}%">Search or enter address</span>')
        web = url.startswith(("http://", "https://")) and not tab.failed  # one never reached is neither safe nor unsafe
        self.site.set_visible(web)
        safe = tab is not None and tab.safe
        self.lock.set_from_icon_name("channel-secure-symbolic" if safe else "channel-insecure-symbolic")
        (self.lock.remove_css_class if safe else self.lock.add_css_class)("unsafe")
        (self.lock.add_css_class if safe else self.lock.remove_css_class)("safe")

    def _fill(self):
        """What can be done with the page, for the mouse: the keys do the same."""
        win, menu = self._window, self.menu  # the window by its weak reference: the menu outlives it otherwise
        menu.empty()
        menu.item("Bookmark This Page", lambda: win().bookmark(), "Ctrl+Shift+D")
        menu.item("Save to a Board…", lambda: win().save_to_board(), "Ctrl+Shift+S")
        menu.item("Copy Address", lambda: win().copy_url(), "Ctrl+Shift+C")
        menu.item("Copy Address Without Trackers", lambda: win().copy_clean(), "Ctrl+Alt+C")
        menu.line()
        menu.item("Find on the Page", lambda: win().open_find(), "Ctrl+F")
        menu.item("Zoom In", lambda: win().zoom(0.1), "Ctrl++")
        menu.item("Zoom Out", lambda: win().zoom(-0.1), "Ctrl+−")
        menu.item("Actual Size", lambda: win().zoom(0), "Ctrl+0")
        menu.item("Leave Reading Mode" if win().page_tab() and win().page_tab().reading else "Reading Mode", lambda: win().toggle_reader(), "Ctrl+Shift+R")
        menu.item("Darken This Site, or Not", lambda: win().toggle_dusk(), "Ctrl+Shift+L")
        menu.item("Hide Elements…", lambda: win().start_hiding(), "Ctrl+Shift+H")
        menu.item("Float the Video" if win().app.floating_tab is None else "Bring the Video Back", lambda: win().app.toggle_float(), "Ctrl+Shift+P")
        if win().active is not None and win().active.pair is not None:
            menu.item("Separate the Two Pages", lambda: win().separate(win().active))
        menu.line()
        menu.item("Ask About This Page", lambda: win().show_aside(), "Ctrl+Shift+A")
        menu.item("Save Page…", lambda: win().save_page())
        menu.item("Print…", lambda: win().print_page(), "Ctrl+P")

    def address_spot(self):
        """(x, y, width) of the address in the card, or None when hidden."""
        if not self.get_mapped():
            return None
        ok, b = self.address.compute_bounds(self._window().card)
        return (int(b.get_x()), int(b.get_y()), int(b.get_width())) if ok else None
