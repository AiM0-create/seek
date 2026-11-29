"""Seek: a small, quiet web browser for Linux.

A window, a column of tabs and the page. One field takes addresses and
searches. Everything else is a key away and otherwise out of sight.

Built on WebKitGTK -- the engine GNOME Web uses, and the Linux sibling of the
one inside Safari -- so there is no second copy of Chromium to carry around.
"""

import base64
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import gi

try:
    gi.require_foreign("cairo")  # favicons arrive as cairo surfaces (python3-gi-cairo)
    HAS_CAIRO = True
except ImportError:
    HAS_CAIRO = False  # then icons are fetched by address instead (see Icons)
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
gi.require_version("JavaScriptCore", "4.1")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, WebKit2  # noqa: E402

from . import storage  # noqa: E402
from .shield import Shield  # noqa: E402

HERE = Path(__file__).resolve().parent
PAGE_JS = (HERE / "page.js").read_text()
STYLE = (HERE / "style.css").read_bytes()
WORLD = "seek"
WEB_SCHEMES = ("http", "https", "file", "about", "data", "blob", "javascript", "webkit", "view-source")


# ---------------------------------------------------------------------------
# What you typed, and where it goes
# ---------------------------------------------------------------------------

_DOMAIN = re.compile(r"^([a-z0-9-]+\.)+[a-z]{2,63}(:\d+)?([/?#].*)?$", re.I)
_LOCAL = re.compile(r"^(localhost|\d{1,3}(\.\d{1,3}){3}|\[[0-9a-f:]+\])(:\d+)?([/?#].*)?$", re.I)


def address_for(text, settings):
    """An address if what was typed looks like one, else a search for it.

    Returns (url, is_search)."""
    text = text.strip()
    if not text:
        return None, False
    if re.match(r"^[a-z][a-z0-9+.-]*://", text, re.I) or text.startswith(("about:", "data:", "view-source:")):
        return text, False
    if text.startswith(("/", "~/")):
        path = os.path.expanduser(text)
        if os.path.exists(path):
            return GLib.filename_to_uri(os.path.abspath(path)), False
    if " " not in text:
        if _LOCAL.match(text):
            return "http://" + text, False
        if _DOMAIN.match(text):
            return "https://" + text, False
    return settings.search_url(text), True


def host_of(url):
    try:
        return (urlparse(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def bare(url):
    """The address as people say it: no scheme, no www."""
    return re.sub(r"^[a-z]+://(www\.)?", "", url or "", flags=re.I)


class Icons:
    """Site icons by host, cached on disk, for when cairo isn't available to
    take them straight from WebKit -- and for sleeping tabs at launch."""

    def __init__(self):
        self.dir = storage.CACHE / "icons"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.memory = {}

    def _path(self, host):
        return self.dir / (re.sub(r"[^a-z0-9.-]", "_", host.lower()) + ".png")

    def cached(self, url):
        host = host_of(url)
        if not host:
            return None
        if host in self.memory:
            return self.memory[host]
        p = self._path(host)
        if p.exists():
            try:
                self.memory[host] = GdkPixbuf.Pixbuf.new_from_file_at_size(str(p), 16, 16)
                return self.memory[host]
            except GLib.Error:
                pass
        return None

    def fetch(self, page_url, icon_url, callback):
        host = host_of(page_url)
        if not host or not icon_url or not icon_url.startswith(("http://", "https://")):
            return
        import threading
        import urllib.request

        def work():
            try:
                req = urllib.request.Request(icon_url, headers={"User-Agent": "Mozilla/5.0 Seek"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    data = r.read(512 * 1024)
                loader = GdkPixbuf.PixbufLoader()
                loader.write(data)
                loader.close()
                pb = loader.get_pixbuf()
                if pb is None:
                    return
                pb = pb.scale_simple(16, 16, GdkPixbuf.InterpType.BILINEAR)
                pb.savev(str(self._path(host)), "png", [], [])
            except Exception:  # noqa: BLE001 - no icon is fine
                return

            def deliver():
                self.memory[host] = pb
                callback(pb)
                return False

            GLib.idle_add(deliver)

        threading.Thread(target=work, daemon=True).start()


def pixbuf_from_favicon(surface, size=16):
    if surface is None:
        return None
    try:
        w, h = surface.get_width(), surface.get_height()
        pb = Gdk.pixbuf_get_from_surface(surface, 0, 0, w, h)
        return pb.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR) if pb else None
    except Exception:  # noqa: BLE001 - a favicon is never worth a crash
        return None


# ---------------------------------------------------------------------------
# A profile: where a set of windows keeps its cookies and caches
# ---------------------------------------------------------------------------


class Profile:
    def __init__(self, app, private=False):
        self.app = app
        self.private = private
        if private:
            self.context = WebKit2.WebContext.new_ephemeral()
        else:
            manager = WebKit2.WebsiteDataManager(
                base_data_directory=str(storage.DATA / "web"),
                base_cache_directory=str(storage.CACHE / "web"),
            )
            manager.get_cookie_manager().set_persistent_storage(
                str(storage.DATA / "cookies.sqlite"), WebKit2.CookiePersistentStorage.SQLITE
            )
            self.context = WebKit2.WebContext.new_with_website_data_manager(manager)
            self.context.set_favicon_database_directory(str(storage.DATA / "favicons"))
        data = self.context.get_website_data_manager()
        data.set_itp_enabled(True)  # Intelligent Tracking Prevention
        if app.settings["block_third_party_cookies"]:
            data.get_cookie_manager().set_accept_policy(WebKit2.CookieAcceptPolicy.NO_THIRD_PARTY)
        self.context.set_cache_model(WebKit2.CacheModel.WEB_BROWSER)
        self.context.set_spell_checking_enabled(True)
        langs = [l for l in GLib.get_language_names() if "." not in l and l != "C"][:2]
        self.context.set_spell_checking_languages(langs or ["en_US"])
        self.context.connect("download-started", app.on_download)


class Content:
    """The two user content managers every view uses one of: with the ad
    blocker, and without it for the sites you have turned it off for. Both
    carry Seek's page script and the elements you've hidden."""

    def __init__(self, app):
        self.app = app
        self.blocking = self._make()
        self.plain = self._make()
        app.shield.attach(self.blocking)

    def _make(self):
        ucm = WebKit2.UserContentManager()
        ucm.add_script(
            WebKit2.UserScript.new_for_world(
                PAGE_JS,
                WebKit2.UserContentInjectedFrames.TOP_FRAME,
                WebKit2.UserScriptInjectionTime.START,
                WORLD,
                None,
                None,
            )
        )
        ucm.register_script_message_handler_in_world("seek", WORLD)
        ucm.connect("script-message-received::seek", self.app.on_script_message)
        return ucm

    def for_host(self, host):
        return self.plain if self.app.shield.is_allowed(host) else self.blocking

    def apply_hidden(self, hidden):
        for ucm in (self.blocking, self.plain):
            ucm.remove_all_style_sheets()
            for host, selectors in hidden.items():
                allow = [f"*://{host}/*", f"*://*.{host}/*"]
                for sel in selectors:
                    ucm.add_style_sheet(
                        WebKit2.UserStyleSheet.new(
                            f"{sel} {{ display: none !important; }}",
                            WebKit2.UserContentInjectedFrames.TOP_FRAME,
                            WebKit2.UserStyleLevel.USER,
                            allow,
                            None,
                        )
                    )


# ---------------------------------------------------------------------------
# A tab
# ---------------------------------------------------------------------------


class Tab:
    """One web view per tab, kept alive while it's worth what it costs.

    Switching tabs takes one view out and puts another in: the page doesn't
    reload, keep its scroll or forget what you typed. A tab left alone for a
    while (Settings: sleep_after_minutes) gives its web process back and keeps
    its back/forward history and scroll position, so waking it puts you back
    where you were."""

    def __init__(self, window, url="", title="", pinned=False, state=None, home=None):
        self.window = window
        self.url = url
        self.title = title
        self.pinned = pinned
        self.home = home or (url if pinned else None)
        self.state = state  # serialized back/forward history while asleep
        self.scroll = None
        self.view = None
        self.favicon = None
        self.last_active = time.time()
        self.floating = False
        self.loading = False
        self.progress = 0.0
        self.reading = False
        self.page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.page.get_style_context().add_class("page")
        self.placeholder = None
        self._show_placeholder()
        self.row = None  # built by the window

    @property
    def asleep(self):
        return self.view is None

    @property
    def display_title(self):
        return self.title or bare(self.url) or "New Tab"

    # -- the web view -------------------------------------------------------

    def _show_placeholder(self, text=""):
        if self.placeholder is None:
            self.placeholder = Gtk.Label(label=text)
            self.placeholder.get_style_context().add_class("placeholder")
            self.placeholder.set_vexpand(True)
            self.page.pack_start(self.placeholder, True, True, 0)
        self.placeholder.set_label(text)
        self.placeholder.show()

    def make_view(self, related=None, url_for_shield=None):
        w = self.window
        ucm = w.app.content.for_host(host_of(url_for_shield or self.url))
        props = dict(settings=w.app.web_settings, user_content_manager=ucm)
        if related is not None:
            props["related_view"] = related
        else:
            props["web_context"] = w.profile.context
        view = WebKit2.WebView(**props)
        view.set_vexpand(True)
        self._connect(view)
        if self.placeholder:
            self.placeholder.hide()
        self.page.pack_start(view, True, True, 0)
        view.show()
        self.view = view
        return view

    def _connect(self, v):
        v.connect("notify::uri", self._on_uri)
        v.connect("notify::title", self._on_title)
        v.connect("notify::favicon", self._on_favicon)
        v.connect("notify::estimated-load-progress", self._on_progress)
        v.connect("notify::is-playing-audio", lambda *_: self.window.update_row(self))
        v.connect("notify::is-loading", self._on_loading)
        v.connect("load-changed", self._on_load_changed)
        v.connect("load-failed-with-tls-errors", self._on_tls_error)
        v.connect("decide-policy", self._on_decide_policy)
        v.connect("create", self._on_create)
        v.connect("close", lambda *_: self.window.close_tab(self, really=True))
        v.connect("mouse-target-changed", self._on_hover)
        v.connect("permission-request", self.window.on_permission)
        v.connect("enter-fullscreen", lambda *_: self.window.page_fullscreen(True))
        v.connect("leave-fullscreen", lambda *_: self.window.page_fullscreen(False))
        v.connect("web-process-terminated", self._on_crash)
        v.connect("context-menu", self._on_context_menu)
        v.connect("button-press-event", self._on_button)
        v.get_find_controller().connect("counted-matches", self.window.on_find_count)
        v.get_find_controller().connect("failed-to-find-text", lambda *_: self.window.on_find_count(None, 0))

    def load(self, url):
        self.url = url
        self.reading = False
        if self.view is None:
            self.make_view(url_for_shield=url)
        self.view.load_uri(url)

    def wake(self):
        """Give a sleeping (or never loaded) tab its page back."""
        if self.view is not None or not (self.url or self.state):
            return
        view = self.make_view()
        if self.state:
            try:
                st = WebKit2.WebViewSessionState.new(GLib.Bytes.new(base64.b64decode(self.state)))
                view.restore_session_state(st)
                item = view.get_back_forward_list().get_current_item()
                if item:
                    view.go_to_back_forward_list_item(item)
                    self.state = None
                    return
            except (GLib.Error, ValueError, TypeError):
                pass
        self.state = None
        view.load_uri(self.url)

    def sleep(self):
        """Give the web process back; keep what it takes to come back."""
        if self.view is None or self.floating:
            return
        view = self.view

        def got_scroll(v, res):
            try:
                val = v.evaluate_javascript_finish(res)
                self.scroll = [int(x) for x in val.to_string().split(",")]
            except Exception:  # noqa: BLE001
                self.scroll = None
            self._drop_view(view)

        try:
            self.state = base64.b64encode(view.get_session_state().serialize().get_data()).decode()
        except (GLib.Error, AttributeError):
            self.state = None
        view.evaluate_javascript("__seek.scroll().join(',')", -1, WORLD, None, None, got_scroll)

    def _drop_view(self, view):
        if self.view is not view:
            return
        self.view = None
        self.loading = False
        self.page.remove(view)
        view.destroy()
        self._show_placeholder(self.display_title)
        self.window.update_row(self)

    def session_record(self):
        state = self.state
        if self.view is not None:
            try:
                state = base64.b64encode(self.view.get_session_state().serialize().get_data()).decode()
            except (GLib.Error, AttributeError):
                pass
        return {"url": self.url, "title": self.title, "pinned": self.pinned, "home": self.home, "state": state}

    def run(self, script, callback=None):
        if self.view is None:
            return
        def done(v, res):
            try:
                val = v.evaluate_javascript_finish(res)
            except GLib.Error:
                val = None
            if callback:
                callback(val)
        self.view.evaluate_javascript(script, -1, WORLD, None, None, done)

    # -- what the view tells us ---------------------------------------------

    def _on_uri(self, v, _):
        self.url = v.get_uri() or self.url
        self.window.tab_changed(self)

    def _on_title(self, v, _):
        self.title = v.get_title() or ""
        if self.title and not self.window.profile.private:
            self.window.app.history.set_title(self.url, self.title)
        self.window.tab_changed(self)

    def _on_favicon(self, v, _):
        if HAS_CAIRO:
            self.favicon = pixbuf_from_favicon(v.get_favicon())
            self.window.update_row(self)
            return
        db = self.window.profile.context.get_favicon_database()
        page = v.get_uri() or ""
        cached = self.window.app.icons.cached(page)
        if cached:
            self.favicon = cached
            self.window.update_row(self)
        if db is None or not page or cached:
            return
        icon_url = db.get_favicon_uri(page)

        def got(pb):
            if host_of(self.url) == host_of(page):
                self.favicon = pb
                self.window.update_row(self)

        if icon_url:
            self.window.app.icons.fetch(page, icon_url, got)

    def _on_progress(self, v, _):
        self.progress = v.get_estimated_load_progress()
        self.window.update_progress(self)

    def _on_loading(self, v, _):
        self.loading = v.is_loading()
        self.window.update_progress(self)

    def _on_load_changed(self, v, event):
        if event == WebKit2.LoadEvent.STARTED:
            # A site you've turned blocking off for needs the other content
            # manager, which is fixed when a view is made: so, a new view.
            uri = v.get_uri() or ""
            want = self.window.app.content.for_host(host_of(uri))
            if uri.startswith("http") and v.get_user_content_manager() is not want and not self.floating:
                v.stop_loading()
                GLib.idle_add(self.rebuild_view, uri)
                return
        if event == WebKit2.LoadEvent.COMMITTED:
            self.reading = False
        if event == WebKit2.LoadEvent.FINISHED:
            if not self.window.profile.private:
                self.window.app.history.visit(v.get_uri(), v.get_title() or "")
            if self.scroll:
                x, y = self.scroll
                self.scroll = None
                self.run(f"__seek.scrollTo({x},{y})")
            self.window.app.save_soon()

    def _on_tls_error(self, v, failing_uri, cert, errors):
        host = urlparse(failing_uri).hostname or failing_uri
        d = Gtk.MessageDialog(
            transient_for=self.window, modal=True, message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text=f"{host} isn't proving who it is",
        )
        d.format_secondary_text(
            "Its certificate isn't valid, so someone could be reading or changing what you "
            "send it. Continue only if you know this site, like a device on your own network."
        )
        d.add_button("Go Back", Gtk.ResponseType.CANCEL)
        d.add_button("Continue Anyway", Gtk.ResponseType.ACCEPT)
        if d.run() == Gtk.ResponseType.ACCEPT:
            self.window.profile.context.allow_tls_certificate_for_host(cert, host)
            v.load_uri(failing_uri)
        d.destroy()
        return True

    def _on_decide_policy(self, v, decision, kind):
        T = WebKit2.PolicyDecisionType
        if kind == T.RESPONSE:
            if not decision.is_mime_type_supported() and decision.get_response().get_uri().startswith("http"):
                decision.download()
                return True
            return False
        if kind not in (T.NAVIGATION_ACTION, T.NEW_WINDOW_ACTION):
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri()
        scheme = uri.split(":", 1)[0].lower()
        if scheme not in WEB_SCHEMES:
            try:
                Gtk.show_uri_on_window(self.window, uri, Gdk.CURRENT_TIME)
            except GLib.Error:
                self.window.toast(f"No app opens {scheme}: links")
            decision.ignore()
            return True
        mods = action.get_modifiers()
        if kind == T.NAVIGATION_ACTION and action.get_navigation_type() == WebKit2.NavigationType.LINK_CLICKED:
            if action.get_mouse_button() == 2 or mods & Gdk.ModifierType.CONTROL_MASK:
                self.window.open_tab(uri, after=self, select=bool(mods & Gdk.ModifierType.SHIFT_MASK))
                decision.ignore()
                return True
        return False

    def rebuild_view(self, uri=None):
        """A new view for this tab, keeping its history (shield toggles)."""
        old = self.view
        state = None
        if old is not None:
            try:
                state = old.get_session_state()
            except GLib.Error:
                state = None
            self.page.remove(old)
            old.destroy()
            self.view = None
        view = self.make_view(url_for_shield=uri or self.url)
        if state is not None:
            view.restore_session_state(state)
        view.load_uri(uri or self.url)
        if self.window.active is self:
            view.grab_focus()
        return False

    def _on_create(self, v, action):
        uri = action.get_request().get_uri()
        tab = self.window.open_tab(None, after=self, select=True)
        tab.url = uri
        view = tab.make_view(related=v, url_for_shield=uri)
        self.window.select(tab)
        return view

    def _on_hover(self, v, hit, mods):
        self.window.show_link(hit.get_link_uri() if hit.context_is_link() else None)

    def _on_crash(self, v, reason):
        if reason == WebKit2.WebProcessTerminationReason.TERMINATED_BY_API:
            return
        self.window.toast("This page stopped working, so it was reloaded")
        GLib.timeout_add(500, lambda: (v.reload(), False)[1])

    def _on_button(self, v, event):
        if event.button == 8:
            v.go_back()
            return True
        if event.button == 9:
            v.go_forward()
            return True
        return False

    def _on_context_menu(self, v, menu, event, hit):
        A = WebKit2.ContextMenuAction
        for i, item in enumerate(list(menu.get_items())):
            act = item.get_stock_action()
            if act == A.OPEN_LINK_IN_NEW_WINDOW and hit.context_is_link():
                link = hit.get_link_uri()
                gaction = Gio.SimpleAction.new("open-in-tab", None)
                gaction.connect("activate", lambda *_: self.window.open_tab(link, after=self, select=False))
                menu.remove(item)
                menu.insert(WebKit2.ContextMenuItem.new_from_gaction(gaction, "Open Link in New Tab", None), i)
            elif act in (A.OPEN_IMAGE_IN_NEW_WINDOW, A.OPEN_VIDEO_IN_NEW_WINDOW, A.OPEN_AUDIO_IN_NEW_WINDOW, A.OPEN_FRAME_IN_NEW_WINDOW):
                menu.remove(item)
        return False


# ---------------------------------------------------------------------------
# The address field
# ---------------------------------------------------------------------------


class Field(Gtk.Box):
    """One field, and the few places it thinks you mean.

    Nothing typed here goes anywhere until Return: completions come only from
    your own history and open tabs."""

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.get_style_context().add_class("field")
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.START)
        self.set_margin_top(48)
        self.set_size_request(620, -1)
        self.mode = "go"  # go: this tab; new: a new tab; tabs: open tabs only
        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Search or enter address")
        self.entry.get_style_context().add_class("field-entry")
        self.entry.connect("changed", self._on_changed)
        self.entry.connect("key-press-event", self._on_key)
        self.entry.connect("activate", lambda *_: self._activate(self.list.get_selected_row()))
        self.entry.connect("focus-out-event", self._on_focus_out)
        self.pack_start(self.entry, False, False, 0)
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self.list.get_style_context().add_class("field-list")
        self.list.connect("row-activated", lambda _l, row: self._activate(row))
        self.pack_start(self.list, False, False, 0)
        self._completing = False
        self._last_typed = ""
        self.set_no_show_all(True)

    def open(self, mode="go"):
        self.mode = mode
        tab = self.window.active
        if mode == "go" and tab and tab.url:
            text = tab.url
        else:
            text = ""
        self.entry.set_placeholder_text(
            "Find an open tab" if mode == "tabs" else "Search or enter address"
        )
        self._completing = True
        self.entry.set_text(text)
        self._completing = False
        self._last_typed = ""
        self.show()
        self.entry.show()
        self.list.show()
        self.entry.grab_focus()
        self.entry.select_region(0, -1)
        self._fill(text if mode == "tabs" else "")

    def close(self):
        if not self.get_visible():
            return
        self.hide()
        tab = self.window.active
        if tab and tab.view:
            tab.view.grab_focus()

    def _on_focus_out(self, *_):
        # Clicking elsewhere in the window puts it away; switching to another
        # app and back leaves it where it was.
        def check():
            if self.window.is_active() and not self.entry.has_focus():
                self.close()
            return False

        GLib.timeout_add(120, check)
        return False

    def _on_key(self, entry, event):
        key = event.keyval
        if key == Gdk.KEY_Escape:
            self.close()
            return True
        if key in (Gdk.KEY_Down, Gdk.KEY_Up):
            rows = self.list.get_children()
            if not rows:
                return True
            cur = self.list.get_selected_row()
            i = rows.index(cur) if cur in rows else -1
            i = (i + (1 if key == Gdk.KEY_Down else -1)) % len(rows)
            self.list.select_row(rows[i])
            return True
        if key in (Gdk.KEY_BackSpace, Gdk.KEY_Delete):
            self._last_typed = ""  # deleting: don't complete back what was just removed
        if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and event.state & Gdk.ModifierType.MOD1_MASK:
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
        box.get_style_context().add_class("field-row")
        icon = {
            "tab": "view-paged-symbolic", "search": "system-search-symbolic",
            "go": "go-next-symbolic", "history": "document-open-recent-symbolic",
        }[kind]
        box.pack_start(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU), False, False, 0)
        t = Gtk.Label(label=title, xalign=0)
        t.set_ellipsize(Pango.EllipsizeMode.END)
        box.pack_start(t, True, True, 0)
        if subtitle:
            s = Gtk.Label(label=subtitle, xalign=1)
            s.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            s.set_max_width_chars(36)
            s.get_style_context().add_class("dim")
            box.pack_end(s, False, False, 0)
        row.add(box)
        row.show_all()
        return row

    def _fill(self, text, complete=False):
        for c in self.list.get_children():
            self.list.remove(c)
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
            self.list.add(self._row(kind, title, sub, target))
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
        self.close()
        if kind == "tab":
            target.window.present()
            target.window.select(target)
            return
        if self.mode == "new" or w.active is None or (w.active.pinned and host_of(target) != host_of(w.active.home or "")):
            tab = w.open_tab(target, select=True)
        else:
            tab = w.active
            tab.load(target)
            w.select(tab)
        if not w.profile.private and kind == "go":
            w.app.history.visit(target, "", typed=True)


# ---------------------------------------------------------------------------
# A window
# ---------------------------------------------------------------------------


class BrowserWindow(Gtk.ApplicationWindow):
    def __init__(self, app, profile):
        super().__init__(application=app)
        self.app = app
        self.profile = profile
        self.tabs = []
        self.active = None
        self.closed = []  # (record, index) for ⇧Ctrl+T
        self.is_fullscreen = False
        self.set_default_size(1280, 820)
        self.set_title("Seek")
        if profile.private:
            self.get_style_context().add_class("private")
        self._build()
        self.connect("key-press-event", self._on_key)
        self.connect("delete-event", self._on_delete)
        self.connect("window-state-event", self._on_state)

    # -- building the window -------------------------------------------------

    def _build(self):
        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.get_style_context().add_class("titlebar")
        self.sidebar_button = Gtk.Button.new_from_icon_name("sidebar-show-symbolic", Gtk.IconSize.BUTTON)
        self.sidebar_button.set_tooltip_text("Show or hide tabs (Ctrl+Shift+S)")
        self.sidebar_button.connect("clicked", lambda *_: self.toggle_sidebar())
        self.sidebar_button.set_relief(Gtk.ReliefStyle.NONE)
        hb.pack_start(self.sidebar_button)
        self.title_button = Gtk.Button()
        self.title_button.set_relief(Gtk.ReliefStyle.NONE)
        self.title_button.get_style_context().add_class("title-button")
        self.title_label = Gtk.Label(label="Seek")
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_label.set_max_width_chars(70)
        self.title_button.add(self.title_label)
        self.title_button.set_tooltip_text("Search or enter address (Ctrl+L)")
        self.title_button.connect("clicked", lambda *_: self.field.open("go"))
        hb.set_custom_title(self.title_button)
        self.site_button = Gtk.MenuButton()
        self.site_button.set_relief(Gtk.ReliefStyle.NONE)
        self.site_icon = Gtk.Image.new_from_icon_name("security-high-symbolic", Gtk.IconSize.BUTTON)
        self.site_button.add(self.site_icon)
        self.site_button.set_tooltip_text("This site")
        self.site_button.connect("toggled", self._on_site_menu)
        self.site_pop = Gtk.Popover()
        self.site_button.set_popover(self.site_pop)
        hb.pack_end(self.site_button)
        if self.profile.private:
            lbl = Gtk.Label(label="Private")
            lbl.get_style_context().add_class("private-badge")
            hb.pack_end(lbl)
        self.set_titlebar(hb)
        self.headerbar = hb
        hb.show_all()

        self.paned = Gtk.Box()
        self.sidebar = self._build_sidebar()
        self.overlay = Gtk.Overlay()
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.empty = Gtk.Label(label="Ctrl+T to open a page")
        self.empty.get_style_context().add_class("placeholder")
        self.stack.add_named(self.empty, "empty")
        self.overlay.add(self.stack)

        self.progress = Gtk.ProgressBar()
        self.progress.get_style_context().add_class("loading-line")
        self.progress.set_valign(Gtk.Align.START)
        self.progress.set_no_show_all(True)
        self.overlay.add_overlay(self.progress)
        self.overlay.set_overlay_pass_through(self.progress, True)

        self.link_label = Gtk.Label()
        self.link_label.get_style_context().add_class("status-line")
        self.link_label.set_halign(Gtk.Align.START)
        self.link_label.set_valign(Gtk.Align.END)
        self.link_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.link_label.set_max_width_chars(90)
        self.link_label.set_no_show_all(True)
        self.overlay.add_overlay(self.link_label)
        self.overlay.set_overlay_pass_through(self.link_label, True)

        self.toast_label = Gtk.Label()
        self.toast_label.get_style_context().add_class("toast")
        self.toast_label.set_halign(Gtk.Align.CENTER)
        self.toast_label.set_valign(Gtk.Align.END)
        self.toast_label.set_margin_bottom(28)
        self.toast_label.set_no_show_all(True)
        self.overlay.add_overlay(self.toast_label)
        self.overlay.set_overlay_pass_through(self.toast_label, True)
        self._toast_timer = None

        self.find_bar = self._build_find()
        self.overlay.add_overlay(self.find_bar)

        self.field = Field(self)
        self.overlay.add_overlay(self.field)

        self.paned.pack_start(self.sidebar, False, False, 0)
        self.paned.pack_start(self.overlay, True, True, 0)
        self.add(self.paned)
        self.set_sidebar_side(self.app.settings["sidebar_side"])
        self.paned.show_all()

    def _build_sidebar(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.get_style_context().add_class("sidebar")
        box.set_size_request(self.app.settings["sidebar_width"], -1)
        self.pins = Gtk.FlowBox()
        self.pins.set_selection_mode(Gtk.SelectionMode.NONE)
        self.pins.set_max_children_per_line(5)
        self.pins.set_min_children_per_line(1)
        self.pins.set_homogeneous(True)
        self.pins.get_style_context().add_class("pins")
        box.pack_start(self.pins, False, False, 0)
        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list.get_style_context().add_class("tabs")
        self.list.connect("row-selected", self._on_row_selected)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.add(self.list)
        box.pack_start(sc, True, True, 0)
        foot = Gtk.Box(spacing=2)
        foot.get_style_context().add_class("sidebar-foot")
        new = Gtk.Button()
        nb = Gtk.Box(spacing=8)
        nb.pack_start(Gtk.Image.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU), False, False, 0)
        nb.pack_start(Gtk.Label(label="New Tab"), False, False, 0)
        new.add(nb)
        new.set_relief(Gtk.ReliefStyle.NONE)
        new.connect("clicked", lambda *_: self.field.open("new"))
        foot.pack_start(new, True, True, 0)
        menu = Gtk.MenuButton()
        menu.set_relief(Gtk.ReliefStyle.NONE)
        menu.add(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.MENU))
        menu.set_tooltip_text("Seek")
        self.main_pop = Gtk.Popover()
        menu.set_popover(self.main_pop)
        menu.connect("toggled", self._on_main_menu)
        foot.pack_end(menu, False, False, 0)
        box.pack_end(foot, False, False, 0)
        return box

    def _build_find(self):
        box = Gtk.Box(spacing=6)
        box.get_style_context().add_class("find-bar")
        box.set_halign(Gtk.Align.END)
        box.set_valign(Gtk.Align.START)
        box.set_margin_top(10)
        box.set_margin_end(16)
        self.find_entry = Gtk.SearchEntry()
        self.find_entry.set_width_chars(24)
        self.find_entry.connect("search-changed", lambda e: self.find(e.get_text()))
        self.find_entry.connect("activate", lambda *_: self.find_step(1))
        self.find_entry.connect("key-press-event", self._on_find_key)
        self.find_count = Gtk.Label()
        self.find_count.get_style_context().add_class("dim")
        box.pack_start(self.find_entry, False, False, 0)
        box.pack_start(self.find_count, False, False, 0)
        for icon, step in (("go-up-symbolic", -1), ("go-down-symbolic", 1)):
            b = Gtk.Button.new_from_icon_name(icon, Gtk.IconSize.MENU)
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.connect("clicked", lambda _b, s=step: self.find_step(s))
            box.pack_start(b, False, False, 0)
        x = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        x.set_relief(Gtk.ReliefStyle.NONE)
        x.connect("clicked", lambda *_: self.close_find())
        box.pack_start(x, False, False, 0)
        box.show_all()
        box.set_no_show_all(True)
        box.hide()
        return box

    def set_sidebar_side(self, side):
        self.paned.reorder_child(self.sidebar, 0 if side == "left" else 1)
        ctx = self.sidebar.get_style_context()
        ctx.remove_class("left")
        ctx.remove_class("right")
        ctx.add_class(side)

    def toggle_sidebar(self, show=None):
        show = not self.sidebar.get_visible() if show is None else show
        self.sidebar.set_visible(show)

    # -- tabs -------------------------------------------------------------------

    def _make_row(self, tab):
        if tab.pinned:
            btn = Gtk.Button()
            btn.set_relief(Gtk.ReliefStyle.NONE)
            btn.get_style_context().add_class("pin")
            btn.connect("clicked", lambda *_: self.select(tab))
            btn.connect("button-press-event", lambda w, e: self._on_tab_button(tab, e))
            btn.image = Gtk.Image()
            btn.add(btn.image)
            child = Gtk.FlowBoxChild()
            child.add(btn)
            child.show_all()
            child.btn = btn
            return child
        row = Gtk.ListBoxRow()
        row.tab = tab
        eb = Gtk.EventBox()
        box = Gtk.Box(spacing=8)
        box.get_style_context().add_class("tab-row")
        row.icon = Gtk.Image()
        row.icon.set_size_request(16, 16)
        row.label = Gtk.Label(xalign=0)
        row.label.set_ellipsize(Pango.EllipsizeMode.END)
        row.audio = Gtk.Image.new_from_icon_name("audio-volume-high-symbolic", Gtk.IconSize.MENU)
        row.audio.set_no_show_all(True)
        row.close = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
        row.close.set_relief(Gtk.ReliefStyle.NONE)
        row.close.get_style_context().add_class("tab-close")
        row.close.connect("clicked", lambda *_: self.close_tab(tab))
        box.pack_start(row.icon, False, False, 0)
        box.pack_start(row.label, True, True, 0)
        box.pack_start(row.audio, False, False, 0)
        box.pack_end(row.close, False, False, 0)
        eb.add(box)
        eb.connect("button-press-event", lambda w, e: self._on_tab_button(tab, e))
        target = [Gtk.TargetEntry.new("seek/tab", Gtk.TargetFlags.SAME_APP, 0)]
        eb.drag_source_set(Gdk.ModifierType.BUTTON1_MASK, target, Gdk.DragAction.MOVE)
        eb.drag_dest_set(Gtk.DestDefaults.ALL, target, Gdk.DragAction.MOVE)
        eb.connect("drag-data-get", lambda w, c, data, i, t: data.set(data.get_target(), 8, str(id(tab)).encode()))
        eb.connect("drag-data-received", lambda w, c, x, y, data, i, t: self._drop_tab(data.get_data().decode(), tab))
        row.add(eb)
        row.show_all()
        return row

    def _drop_tab(self, tab_id, onto):
        moving = next((t for t in self.tabs if str(id(t)) == tab_id), None)
        if moving is None or moving is onto or moving.pinned:
            return
        self.tabs.remove(moving)
        self.tabs.insert(self.tabs.index(onto), moving)
        self.refresh_rows()

    def _on_tab_button(self, tab, event):
        if event.button == 2:
            self.close_tab(tab)
            return True
        if event.button == 3:
            menu = Gtk.Menu()
            items = [
                ("Unpin" if tab.pinned else "Pin", lambda *_: self.toggle_pin(tab)),
                ("Duplicate", lambda *_: self.open_tab(tab.url, after=tab, select=False)),
                ("Mute" if not (tab.view and tab.view.get_is_muted()) else "Unmute",
                 lambda *_: tab.view and tab.view.set_is_muted(not tab.view.get_is_muted())),
                ("Put to Sleep", lambda *_: (tab.sleep() if tab is not self.active else None)),
                ("Close Tabs Below", lambda *_: self.close_below(tab)),
                ("Close", lambda *_: self.close_tab(tab, really=True)),
            ]
            for label, fn in items:
                mi = Gtk.MenuItem(label=label)
                mi.connect("activate", fn)
                menu.append(mi)
            menu.show_all()
            menu.attach_to_widget(self, None)
            menu.popup_at_pointer(event)
            return True
        return False

    def refresh_rows(self):
        """Put the sidebar back in the order of self.tabs."""
        for c in self.pins.get_children():
            self.pins.remove(c)
        for c in self.list.get_children():
            self.list.remove(c)
        self._selecting = True
        for tab in self.tabs:
            tab.row = self._make_row(tab)
            (self.pins if tab.pinned else self.list).add(tab.row)
            self.update_row(tab)
        self.pins.set_visible(any(t.pinned for t in self.tabs))
        if self.active and not self.active.pinned and self.active.row:
            self.list.select_row(self.active.row)
        self._selecting = False
        self.app.save_soon()

    def update_row(self, tab):
        row = tab.row
        if row is None:
            return
        if tab.pinned:
            if tab.favicon:
                row.btn.image.set_from_pixbuf(tab.favicon)
            else:
                row.btn.image.set_from_icon_name("web-browser-symbolic", Gtk.IconSize.MENU)
            row.btn.set_tooltip_text(tab.display_title)
            ctx = row.btn.get_style_context()
            (ctx.add_class if tab is self.active else ctx.remove_class)("active")
            (ctx.add_class if tab.asleep else ctx.remove_class)("asleep")
            return
        row.label.set_label(tab.display_title)
        row.set_tooltip_text(f"{tab.display_title}\n{bare(tab.url)}")
        if tab.favicon:
            row.icon.set_from_pixbuf(tab.favicon)
        else:
            row.icon.set_from_icon_name("web-browser-symbolic", Gtk.IconSize.MENU)
        ctx = row.get_style_context()
        (ctx.add_class if tab.asleep else ctx.remove_class)("asleep")
        row.audio.set_visible(bool(tab.view and tab.view.is_playing_audio()))

    def _on_row_selected(self, lst, row):
        if getattr(self, "_selecting", False) or row is None:
            return
        if row.tab is not self.active:
            self.select(row.tab)

    def open_tab(self, url, after=None, select=True, pinned=False, title="", state=None, home=None, lazy=False):
        tab = Tab(self, url=url or "", title=title, pinned=pinned, state=state, home=home)
        if pinned:
            idx = sum(1 for t in self.tabs if t.pinned)
        elif after is not None and after in self.tabs:
            idx = self.tabs.index(after) + 1
            # Links opened from one tab line up after it, in the order opened.
            while idx < len(self.tabs) and getattr(self.tabs[idx], "opener", None) is after:
                idx += 1
            tab.opener = after
        else:
            idx = len(self.tabs)
        self.tabs.insert(max(idx, sum(1 for t in self.tabs if t.pinned)) if not pinned else idx, tab)
        self.stack.add_named(tab.page, str(id(tab)))
        tab.page.show()
        self.refresh_rows()
        if lazy:
            self._favicon_for_sleeping(tab)
        elif url:
            self.app.shield.when_ready(lambda: tab.view is None and tab.load(url))
        if select:
            self.select(tab)
        return tab

    def _favicon_for_sleeping(self, tab):
        if self.profile.private or not tab.url:
            return
        cached = self.app.icons.cached(tab.url)
        if cached or not HAS_CAIRO:
            tab.favicon = cached
            self.update_row(tab)
            return
        db = self.profile.context.get_favicon_database()

        def got(db, res):
            try:
                tab.favicon = pixbuf_from_favicon(db.get_favicon_finish(res))
                self.update_row(tab)
            except GLib.Error:
                pass

        db.get_favicon(tab.url, None, got)

    def select(self, tab):
        if tab not in self.tabs:
            return
        prev = self.active
        self.active = tab
        tab.last_active = time.time()
        if prev and prev is not tab:
            prev.last_active = time.time()
            self.update_row(prev)
        if tab.asleep:
            if tab.state or tab.url:
                self.app.shield.when_ready(tab.wake)
        self.stack.set_visible_child(tab.page)
        self._selecting = True
        if tab.pinned:
            self.list.unselect_all()
        elif tab.row:
            self.list.select_row(tab.row)
        self._selecting = False
        self.update_row(tab)
        self.tab_changed(tab)
        self.update_progress(tab)
        if self.find_bar.get_visible():
            self.find(self.find_entry.get_text())
        if tab.view and not self.field.get_visible():
            tab.view.grab_focus()
        self.app.save_soon()

    def close_tab(self, tab, really=False):
        if tab not in self.tabs:
            return
        if tab.pinned and not really:
            # A pin isn't closed by Ctrl+W: it's put down, and goes home next time.
            if tab.view:
                tab._drop_view(tab.view)
            tab.url, tab.state, tab.title = tab.home or tab.url, None, ""
            others = [t for t in self.tabs if not t.pinned]
            if others and tab is self.active:
                self.select(others[0])
            return
        if tab.floating:
            self.app.unfloat()
        i = self.tabs.index(tab)
        self.closed.append((tab.session_record(), i))
        self.closed = self.closed[-30:]
        self.tabs.remove(tab)
        for t in self.tabs:
            if getattr(t, "opener", None) is tab:
                t.opener = None
        if tab.view:
            tab.view.destroy()
        self.stack.remove(tab.page)
        if tab is self.active:
            self.active = None
            opener = getattr(tab, "opener", None)
            nxt = opener if opener in self.tabs else (self.tabs[min(i, len(self.tabs) - 1)] if self.tabs else None)
            if nxt:
                self.select(nxt)
            else:
                self.stack.set_visible_child(self.empty)
                self.tab_changed(None)
                self.field.open("new")
        self.refresh_rows()

    def close_below(self, tab):
        i = self.tabs.index(tab)
        for t in list(self.tabs[i + 1:]):
            if not t.pinned:
                self.close_tab(t)

    def reopen_closed(self):
        if not self.closed:
            return
        rec, i = self.closed.pop()
        tab = self.open_tab(rec["url"], select=False, title=rec["title"], state=rec["state"], lazy=True)
        self.tabs.remove(tab)
        self.tabs.insert(min(i, len(self.tabs)), tab)
        self.refresh_rows()
        self.select(tab)

    def toggle_pin(self, tab):
        tab.pinned = not tab.pinned
        tab.home = tab.url if tab.pinned else None
        self.tabs.remove(tab)
        pins = sum(1 for t in self.tabs if t.pinned)
        self.tabs.insert(pins, tab)
        self.refresh_rows()
        self.toast("Pinned" if tab.pinned else "Unpinned")

    def move_active(self, step):
        t = self.active
        if not t or t.pinned:
            return
        i = self.tabs.index(t)
        j = i + step
        pins = sum(1 for x in self.tabs if x.pinned)
        if pins <= j < len(self.tabs):
            self.tabs[i], self.tabs[j] = self.tabs[j], self.tabs[i]
            self.refresh_rows()

    def cycle(self, step):
        if not self.tabs:
            return
        i = self.tabs.index(self.active) if self.active in self.tabs else 0
        self.select(self.tabs[(i + step) % len(self.tabs)])

    def tab_changed(self, tab):
        if tab is not None:
            self.update_row(tab)
        if tab is not self.active:
            return
        if tab is None:
            self.title_label.set_label("Seek")
            self.set_title("Seek")
            return
        host = host_of(tab.url)
        label = tab.title or bare(tab.url) or "New Tab"
        self.title_label.set_markup(
            f"<b>{GLib.markup_escape_text(label)}</b>"
            + (f"   <span alpha='55%'>{GLib.markup_escape_text(host)}</span>" if host and tab.title else "")
        )
        self.set_title(f"{label} — Seek")
        secure = tab.url.startswith(("https://", "file://")) or not tab.url
        blocking = not self.app.shield.is_allowed(host)
        icon = "security-high-symbolic" if secure and blocking else (
            "security-medium-symbolic" if secure else "security-low-symbolic")
        self.site_icon.set_from_icon_name(icon, Gtk.IconSize.BUTTON)
        self.app.save_soon()

    def update_progress(self, tab):
        if tab is not self.active:
            return
        if tab.loading and tab.progress < 1.0:
            self.progress.set_fraction(max(0.08, tab.progress))
            self.progress.show()
        else:
            self.progress.hide()

    def show_link(self, uri):
        if uri:
            self.link_label.set_label(bare(uri) if len(uri) < 400 else uri[:400])
            self.link_label.show()
        else:
            self.link_label.hide()

    def toast(self, text):
        self.toast_label.set_label(text)
        self.toast_label.show()
        if self._toast_timer:
            GLib.source_remove(self._toast_timer)

        def hide():
            self.toast_label.hide()
            self._toast_timer = None
            return False

        self._toast_timer = GLib.timeout_add(2600, hide)

    # -- finding in page ---------------------------------------------------------

    def open_find(self):
        self.find_bar.show()
        self.find_entry.grab_focus()
        self.find_entry.select_region(0, -1)

    def close_find(self):
        self.find_bar.hide()
        if self.active and self.active.view:
            self.active.view.get_find_controller().search_finish()
            self.active.view.grab_focus()

    def find(self, text):
        v = self.active and self.active.view
        if not v:
            return
        fc = v.get_find_controller()
        if not text:
            fc.search_finish()
            self.find_count.set_label("")
            return
        opts = WebKit2.FindOptions.CASE_INSENSITIVE | WebKit2.FindOptions.WRAP_AROUND
        fc.count_matches(text, opts, 1000)
        fc.search(text, opts, 1000)

    def find_step(self, step):
        v = self.active and self.active.view
        if v:
            fc = v.get_find_controller()
            (fc.search_next if step > 0 else fc.search_previous)()

    def on_find_count(self, fc, count):
        self.find_count.set_label("No matches" if not count else f"{count} match{'es' if count != 1 else ''}")

    def _on_find_key(self, entry, event):
        if event.keyval == Gdk.KEY_Escape:
            self.close_find()
            return True
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and event.state & Gdk.ModifierType.SHIFT_MASK:
            self.find_step(-1)
            return True
        return False

    # -- the site menu ----------------------------------------------------------

    def _on_site_menu(self, button):
        if not button.get_active():
            return
        for c in self.site_pop.get_children():
            self.site_pop.remove(c)
        tab = self.active
        host = host_of(tab.url) if tab else ""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.get_style_context().add_class("menu-box")
        title = Gtk.Label(label=host or "No page", xalign=0)
        title.get_style_context().add_class("menu-title")
        box.pack_start(title, False, False, 0)
        if host:
            row = Gtk.Box(spacing=12)
            lbl = Gtk.Label(label="Block ads and trackers", xalign=0)
            sw = Gtk.Switch()
            sw.set_active(not self.app.shield.is_allowed(host))
            sw.connect("notify::active", lambda s, _: self.set_blocking(host, s.get_active()))
            row.pack_start(lbl, True, True, 0)
            row.pack_end(sw, False, False, 0)
            box.pack_start(row, False, False, 0)
            st = Gtk.Label(label=f"Shield: {self.app.shield.status}", xalign=0)
            st.get_style_context().add_class("dim")
            box.pack_start(st, False, False, 0)
            box.pack_start(Gtk.Separator(), False, False, 4)

        def item(label, accel, fn, sensitive=True):
            b = Gtk.ModelButton()
            b.set_property("text", label)
            b.connect("clicked", lambda *_: fn())
            b.set_sensitive(sensitive)
            box.pack_start(b, False, False, 0)

        has_page = bool(tab and tab.view)
        item("Reading Mode   Ctrl+Shift+R", None, self.toggle_reader, has_page)
        item("Hide Elements…   Ctrl+Shift+H", None, self.start_hiding, has_page)
        n = len(self.app.hidden.get(host, []))
        if n:
            item(f"Bring Back Hidden Elements ({n})", None, lambda: self.app.unhide(host))
        item("Float Video   Ctrl+Shift+P", None, self.app.toggle_float, has_page)
        item("Find on Page   Ctrl+F", None, self.open_find, has_page)
        if tab:
            item("Unpin Tab" if tab.pinned else "Pin Tab   Ctrl+D", None, lambda: self.toggle_pin(tab))
        item("Copy Address   Ctrl+Shift+C", None, self.copy_url, bool(tab and tab.url))
        box.show_all()
        self.site_pop.add(box)

    def set_blocking(self, host, on):
        self.app.shield.set_allowed(host, not on)
        for w in self.app.windows:
            for t in w.tabs:
                if t.view and host_of(t.url) == host:
                    t.rebuild_view()
        self.tab_changed(self.active)
        self.toast(f"Blocking {'on' if on else 'off'} for {host}")

    # -- the main menu ------------------------------------------------------------

    def _on_main_menu(self, button):
        if not button.get_active():
            return
        for c in self.main_pop.get_children():
            self.main_pop.remove(c)
        s = self.app.settings
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.get_style_context().add_class("menu-box")

        def item(label, fn):
            b = Gtk.ModelButton()
            b.set_property("text", label)
            b.connect("clicked", lambda *_: fn())
            box.pack_start(b, False, False, 0)

        item("New Window   Ctrl+N", lambda: self.app.new_window())
        item("New Private Window   Ctrl+Shift+N", lambda: self.app.new_window(private=True))
        box.pack_start(Gtk.Separator(), False, False, 4)

        def setting_row(label, widget):
            r = Gtk.Box(spacing=12)
            r.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
            r.pack_end(widget, False, False, 0)
            box.pack_start(r, False, False, 0)

        combo = Gtk.ComboBoxText()
        for key in storage.SEARCH_ENGINES:
            combo.append(key, {"duckduckgo": "DuckDuckGo"}.get(key, key.title()))
        if s["search_engine"] in storage.SEARCH_ENGINES:
            combo.set_active_id(s["search_engine"])
        combo.connect("changed", lambda c: s.__setitem__("search_engine", c.get_active_id()))
        setting_row("Search with", combo)

        side = Gtk.Switch()
        side.set_active(s["sidebar_side"] == "right")
        def set_side(sw, _):
            s["sidebar_side"] = "right" if sw.get_active() else "left"
            for w in self.app.windows:
                w.set_sidebar_side(s["sidebar_side"])
        side.connect("notify::active", set_side)
        setting_row("Tabs on the right", side)

        sleep = Gtk.SpinButton.new_with_range(0, 600, 5)
        sleep.set_value(s["sleep_after_minutes"])
        sleep.connect("value-changed", lambda sp: s.__setitem__("sleep_after_minutes", int(sp.get_value())))
        sleep.set_tooltip_text("Minutes before an unused tab sleeps (0: never)")
        setting_row("Sleep tabs after (min)", sleep)

        box.pack_start(Gtk.Separator(), False, False, 4)
        st = Gtk.Label(label=f"Ad blocking (Brave lists): {self.app.shield.status}", xalign=0)
        st.get_style_context().add_class("dim")
        st.set_line_wrap(True)
        st.set_max_width_chars(36)
        box.pack_start(st, False, False, 0)
        item("Update Filter Lists Now", lambda: (self.app.shield.refresh(), self.toast("Updating filter lists…")))
        item("Clear History", self.app.clear_history)
        item("Clear Cookies and Site Data…", self.app.clear_site_data)
        box.pack_start(Gtk.Separator(), False, False, 4)
        item("Keyboard Shortcuts   Ctrl+?", self.show_shortcuts)
        item("Quit   Ctrl+Q", self.app.quit_all)
        box.show_all()
        self.main_pop.add(box)

    def show_shortcuts(self):
        d = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.CLOSE, text="Keyboard shortcuts")
        d.format_secondary_markup(GLib.markup_escape_text(SHORTCUTS))
        d.run()
        d.destroy()

    # -- page actions ---------------------------------------------------------------

    def toggle_reader(self):
        tab = self.active
        if not tab or not tab.view:
            return
        if tab.reading:
            tab.reading = False
            tab.view.reload()
            return

        def done(val):
            if val is not None and val.to_boolean():
                tab.reading = True
            else:
                self.toast("Couldn't find an article on this page")

        tab.run("__seek.reader()", done)

    def start_hiding(self):
        tab = self.active
        if tab and tab.view:
            self.app.picking = tab
            tab.run("__seek.picker()")
            tab.view.grab_focus()

    def copy_url(self):
        if self.active and self.active.url:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self.active.url, -1)
            self.toast("Address copied")

    def zoom(self, step):
        v = self.active and self.active.view
        if not v:
            return
        z = 1.0 if step == 0 else min(3.0, max(0.3, round(v.get_zoom_level() + step, 2)))
        v.set_zoom_level(z)
        self.toast(f"{int(round(z * 100))}%")

    def page_fullscreen(self, on):
        if on:
            self._sidebar_was_visible = self.sidebar.get_visible()
            self.sidebar.hide()
            self.fullscreen()
        else:
            self.sidebar.set_visible(getattr(self, "_sidebar_was_visible", True))
            self.unfullscreen()
        return False

    def _on_state(self, w, event):
        self.is_fullscreen = bool(event.new_window_state & Gdk.WindowState.FULLSCREEN)
        return False

    def on_permission(self, view, request):
        kinds = {
            WebKit2.GeolocationPermissionRequest: "know your location",
            WebKit2.NotificationPermissionRequest: "show notifications",
            WebKit2.UserMediaPermissionRequest: "use your camera or microphone",
        }
        if hasattr(WebKit2, "ClipboardPermissionRequest"):
            kinds[WebKit2.ClipboardPermissionRequest] = "read your clipboard"
        what = next((v for k, v in kinds.items() if isinstance(request, k)), None)
        if what is None:
            harmless = tuple(getattr(WebKit2, n) for n in ("PointerLockPermissionRequest", "MediaKeySystemPermissionRequest") if hasattr(WebKit2, n))
            if harmless and isinstance(request, harmless):
                request.allow()  # games and DRM video; harmless, and expected
            else:
                request.deny()
            return True
        if isinstance(request, WebKit2.UserMediaPermissionRequest):
            if request.props.is_for_audio_device and not request.props.is_for_video_device:
                what = "use your microphone"
            elif request.props.is_for_video_device and not request.props.is_for_audio_device:
                what = "use your camera"
        host = host_of(view.get_uri()) or "This page"
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.NONE, text=f"{host} wants to {what}")
        d.add_button("Don't Allow", Gtk.ResponseType.REJECT)
        d.add_button("Allow", Gtk.ResponseType.ACCEPT)
        (request.allow if d.run() == Gtk.ResponseType.ACCEPT else request.deny)()
        d.destroy()
        return True

    # -- keys --------------------------------------------------------------------------

    def _on_key(self, w, event):
        state = event.state & Gtk.accelerator_get_default_mod_mask()
        C, S, A = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK, Gdk.ModifierType.MOD1_MASK
        k = Gdk.keyval_to_lower(event.keyval)
        tab, v = self.active, self.active.view if self.active else None
        ctrl, shift, alt = state == C, state == C | S, state == A
        actions = {}
        if ctrl:
            actions = {
                Gdk.KEY_t: lambda: self.field.open("new"),
                Gdk.KEY_l: lambda: self.field.open("go"),
                Gdk.KEY_k: lambda: self.field.open("tabs"),
                Gdk.KEY_w: lambda: tab and self.close_tab(tab),
                Gdk.KEY_n: lambda: self.app.new_window(),
                Gdk.KEY_r: lambda: v and v.reload(),
                Gdk.KEY_f: self.open_find,
                Gdk.KEY_g: lambda: self.find_step(1),
                Gdk.KEY_d: lambda: tab and self.toggle_pin(tab),
                Gdk.KEY_q: self.app.quit_all,
                Gdk.KEY_Tab: lambda: self.cycle(1),
                Gdk.KEY_Page_Down: lambda: self.cycle(1),
                Gdk.KEY_Page_Up: lambda: self.cycle(-1),
                Gdk.KEY_plus: lambda: self.zoom(0.1),
                Gdk.KEY_equal: lambda: self.zoom(0.1),
                Gdk.KEY_KP_Add: lambda: self.zoom(0.1),
                Gdk.KEY_minus: lambda: self.zoom(-0.1),
                Gdk.KEY_KP_Subtract: lambda: self.zoom(-0.1),
                Gdk.KEY_0: lambda: self.zoom(0),
                Gdk.KEY_bracketleft: lambda: v and v.go_back(),
                Gdk.KEY_bracketright: lambda: v and v.go_forward(),
                Gdk.KEY_question: self.show_shortcuts,
                Gdk.KEY_slash: self.show_shortcuts,
            }
            if Gdk.KEY_1 <= k <= Gdk.KEY_9 and self.tabs:
                n = k - Gdk.KEY_1
                return self.select(self.tabs[-1] if n == 8 else self.tabs[min(n, len(self.tabs) - 1)]) or True
        elif shift:
            actions = {
                Gdk.KEY_t: self.reopen_closed,
                Gdk.KEY_n: lambda: self.app.new_window(private=True),
                Gdk.KEY_r: self.toggle_reader,
                Gdk.KEY_h: self.start_hiding,
                Gdk.KEY_p: self.app.toggle_float,
                Gdk.KEY_s: self.toggle_sidebar,
                Gdk.KEY_c: self.copy_url,
                Gdk.KEY_g: lambda: self.find_step(-1),
                Gdk.KEY_i: lambda: v and v.get_inspector().show(),
                Gdk.KEY_ISO_Left_Tab: lambda: self.cycle(-1),
                Gdk.KEY_Tab: lambda: self.cycle(-1),
                Gdk.KEY_Page_Down: lambda: self.move_active(1),
                Gdk.KEY_Page_Up: lambda: self.move_active(-1),
                Gdk.KEY_question: self.show_shortcuts,
            }
        elif alt:
            actions = {
                Gdk.KEY_Left: lambda: v and v.go_back(),
                Gdk.KEY_Right: lambda: v and v.go_forward(),
            }
            if Gdk.KEY_1 <= k <= Gdk.KEY_9 and self.tabs:
                n = k - Gdk.KEY_1
                return self.select(self.tabs[-1] if n == 8 else self.tabs[min(n, len(self.tabs) - 1)]) or True
        elif state == 0:
            actions = {
                Gdk.KEY_F5: lambda: v and v.reload(),
                Gdk.KEY_F6: lambda: self.field.open("go"),
                Gdk.KEY_F11: lambda: self.unfullscreen() if self.is_fullscreen else self.fullscreen(),
                Gdk.KEY_F12: lambda: v and v.get_inspector().show(),
            }
            if k == Gdk.KEY_Escape and v and tab.loading:
                v.stop_loading()
        fn = actions.get(k) or actions.get(event.keyval)
        if fn:
            fn()
            return True
        return False

    def _on_delete(self, *_):
        self.app.window_closing(self)
        return False


SHORTCUTS = """Ctrl+T  new tab          Ctrl+L  address field
Ctrl+K  find an open tab Ctrl+W  close tab
Ctrl+Shift+T  reopen closed tab
Ctrl+Tab / Ctrl+PgUp/PgDn  next / previous tab
Ctrl+1…8  go to tab, Ctrl+9  last tab
Ctrl+Shift+PgUp/PgDn  move tab
Ctrl+D  pin / unpin      Ctrl+Shift+S  show / hide tabs
Alt+←/→, Ctrl+[ ]  back / forward
Ctrl+R, F5  reload       Ctrl+F  find on page
Ctrl+Shift+R  reading mode
Ctrl+Shift+H  hide elements on this site
Ctrl+Shift+P  float the video
Ctrl+Shift+C  copy address
Ctrl+ + / − / 0  zoom
Ctrl+N  new window       Ctrl+Shift+N  private window
F11  full screen         F12  web inspector
Middle-click or Ctrl+click a link: open in background tab
Alt+Enter in the field: open in a new tab"""


# ---------------------------------------------------------------------------
# The application
# ---------------------------------------------------------------------------


class SeekApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.github.seek.Browser", flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.windows = []
        self.float_window = None
        self.floating_tab = None
        self.picking = None
        self._save_timer = None
        self._quitting = False

    # -- startup --------------------------------------------------------------

    def do_startup(self):
        Gtk.Application.do_startup(self)
        GLib.set_application_name("Seek")
        self.settings = storage.Settings()
        self.history = storage.History()
        self.hidden = storage.read_json(storage.HIDDEN_FILE, {})
        self.shield = Shield(self.settings)
        self.shield.on_status = lambda _t: None
        self.content = Content(self)
        self.icons = Icons()
        self.content.apply_hidden(self.hidden)
        self.shield.start()

        ws = WebKit2.Settings()
        ws.set_enable_developer_extras(True)
        ws.set_enable_smooth_scrolling(True)
        ws.set_enable_back_forward_navigation_gestures(True)
        ws.set_javascript_can_open_windows_automatically(False)
        ws.set_enable_webrtc(True)
        ws.set_enable_media_stream(True)
        ws.set_enable_encrypted_media(True)
        ws.set_media_playback_requires_user_gesture(False)
        self.web_settings = ws

        self.profile = Profile(self)
        self.private_profile = None

        css = Gtk.CssProvider()
        css.load_from_data(STYLE)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._follow_dark_mode()
        GLib.timeout_add_seconds(60, self._sleep_tabs)

    def _follow_dark_mode(self):
        src = Gio.SettingsSchemaSource.get_default()
        if not src or not src.lookup("org.gnome.desktop.interface", True):
            return
        gs = Gio.Settings.new("org.gnome.desktop.interface")
        if "color-scheme" not in gs.list_keys():
            return

        def apply(*_):
            Gtk.Settings.get_default().set_property(
                "gtk-application-prefer-dark-theme", gs.get_string("color-scheme") == "prefer-dark"
            )

        gs.connect("changed::color-scheme", apply)
        apply()
        self._gs = gs

    def do_activate(self):
        if self.windows:
            self.windows[-1].present()
            return
        if not self._restore():
            w = self.new_window()
            w.field.open("new")

    def do_open(self, files, n, hint):
        if not self.windows:
            if not self._restore():
                self.new_window()
        w = self.windows[-1]
        for f in files:
            w.open_tab(f.get_uri(), select=True)
        w.present()

    def new_window(self, private=False):
        if private:
            if self.private_profile is None:
                self.private_profile = Profile(self, private=True)
            profile = self.private_profile
        else:
            profile = self.profile
        w = BrowserWindow(self, profile)
        self.windows.append(w)
        w.show()
        if private:
            w.field.open("new")
        return w

    # -- session ---------------------------------------------------------------

    def _restore(self):
        if not self.settings["restore_session"]:
            return False
        data = storage.read_json(storage.SESSION_FILE, None)
        if not data or not data.get("windows"):
            return False
        for wd in data["windows"]:
            if not wd.get("tabs"):
                continue
            w = self.new_window()
            if wd.get("size"):
                w.resize(*wd["size"])
            w.toggle_sidebar(wd.get("sidebar", True))
            for td in wd["tabs"]:
                url = td.get("home") if td.get("pinned") and not td.get("state") and td.get("home") else td.get("url")
                w.open_tab(url or "", select=False, pinned=td.get("pinned", False), title=td.get("title", ""),
                           state=td.get("state"), home=td.get("home"), lazy=True)
            active = min(wd.get("active", 0), len(w.tabs) - 1)
            if w.tabs:
                w.select(w.tabs[active])
        return bool(self.windows)

    def save_soon(self):
        if self._save_timer is None and not self._quitting:
            self._save_timer = GLib.timeout_add(1500, self.save_session)

    def save_session(self):
        self._save_timer = None
        windows = []
        for w in self.windows:
            if w.profile.private:
                continue
            windows.append({
                "tabs": [t.session_record() for t in w.tabs],
                "active": w.tabs.index(w.active) if w.active in w.tabs else 0,
                "sidebar": w.sidebar.get_visible(),
                "size": list(w.get_size()),
            })
        if windows or self._quitting:
            storage.write_json(storage.SESSION_FILE, {"version": 1, "windows": windows})
        return False

    def window_closing(self, w):
        # The last ordinary window closing is quitting: keep its tabs for next time.
        normal = [x for x in self.windows if not x.profile.private]
        if not w.profile.private and len(normal) == 1:
            self._quitting = True
            self.save_session()
        if w.active and w.active.floating:
            self.unfloat()
        self.windows.remove(w)
        if w.profile.private and not any(x.profile.private for x in self.windows):
            self.private_profile = None  # everything private goes with it
        if not self._quitting and not w.profile.private:
            self.save_session()

    def quit_all(self):
        self._quitting = True
        self.save_session()
        self.quit()

    # -- sleeping ----------------------------------------------------------------

    def _sleep_tabs(self):
        minutes = self.settings["sleep_after_minutes"]
        if minutes > 0:
            cutoff = time.time() - minutes * 60
            for w in self.windows:
                for t in w.tabs:
                    if (t is not w.active and not t.pinned and t.view is not None and not t.floating
                            and not t.view.is_playing_audio() and t.last_active < cutoff):
                        t.sleep()
        return True

    # -- page script messages ------------------------------------------------------

    def on_script_message(self, ucm, result):
        import json
        try:
            msg = json.loads(result.get_js_value().to_string())
        except (ValueError, AttributeError):
            return
        if msg.get("type") == "hide":
            host = (msg.get("host") or "").removeprefix("www.")
            sel = msg.get("selector")
            if host and sel:
                lst = self.hidden.setdefault(host, [])
                if sel not in lst:
                    lst.append(sel)
                storage.write_json(storage.HIDDEN_FILE, self.hidden)
                self.content.apply_hidden(self.hidden)
        elif msg.get("type") == "picker-done":
            self.picking = None

    def unhide(self, host):
        self.hidden.pop(host, None)
        storage.write_json(storage.HIDDEN_FILE, self.hidden)
        self.content.apply_hidden(self.hidden)
        for w in self.windows:
            for t in w.tabs:
                if t.view and host_of(t.url) == host:
                    t.view.reload()

    # -- floating video ---------------------------------------------------------------

    def toggle_float(self):
        if self.floating_tab:
            self.unfloat()
            return
        w = next((x for x in self.windows if x.is_active()), self.windows[-1] if self.windows else None)
        tab = w and w.active
        if not tab or not tab.view:
            return

        def done(val):
            if val is None or not val.to_boolean():
                w.toast("No video on this page")
                return
            self._float(tab)

        tab.run("__seek.float(true)", done)

    def _float(self, tab):
        view = tab.view
        tab.floating = True
        self.floating_tab = tab
        tab.page.remove(view)
        tab._show_placeholder("Playing in a floating window · Ctrl+Shift+P to bring it back")
        fw = Gtk.Window(title=f"{tab.display_title}")
        fw.set_default_size(480, 270)
        fw.set_keep_above(True)
        fw.stick()
        fw.get_style_context().add_class("float")
        fw.add(view)
        fw.connect("delete-event", lambda *_: (self.unfloat(), True)[1])
        fw.connect("key-press-event", lambda _w, e: (self.unfloat(), True)[1] if e.keyval == Gdk.KEY_Escape else False)
        fw.show_all()
        self.float_window = fw

    def unfloat(self):
        tab, fw = self.floating_tab, self.float_window
        if not tab:
            return
        self.floating_tab = self.float_window = None
        view = tab.view
        if fw and view:
            fw.remove(view)
            fw.destroy()
        tab.floating = False
        if view:
            if tab.placeholder:
                tab.placeholder.hide()
            tab.page.pack_start(view, True, True, 0)
            view.show()
            tab.run("__seek.float(false)")
        if tab.window in self.windows:
            tab.window.select(tab)
            tab.window.present()

    # -- downloads -------------------------------------------------------------------

    def on_download(self, ctx, download):
        def destination(dl, suggested):
            folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(Path.home() / "Downloads")
            os.makedirs(folder, exist_ok=True)
            name = os.path.basename(suggested or "download") or "download"
            path = Path(folder) / name
            stem, suffix, n = path.stem, path.suffix, 2
            while path.exists():
                path = Path(folder) / f"{stem} ({n}){suffix}"
                n += 1
            dl.set_destination(GLib.filename_to_uri(str(path)))
            dl.seek_path = path
            self._toast_all(f"Downloading {path.name}…")
            return True

        download.connect("decide-destination", destination)
        download.connect("finished", lambda dl: self._toast_all(
            f"Downloaded {getattr(dl, 'seek_path', Path('file')).name} to Downloads"))
        download.connect("failed", lambda dl, err: self._toast_all(f"Download failed: {err.message}"))

    def _toast_all(self, text):
        w = next((x for x in self.windows if x.is_active()), self.windows[-1] if self.windows else None)
        if w:
            w.toast(text)

    # -- clearing ------------------------------------------------------------------------

    def clear_history(self):
        self.history.clear()
        self._toast_all("History cleared")

    def clear_site_data(self):
        w = self.windows[-1] if self.windows else None
        d = Gtk.MessageDialog(transient_for=w, modal=True, message_type=Gtk.MessageType.WARNING,
                              buttons=Gtk.ButtonsType.NONE, text="Clear all cookies and site data?")
        d.format_secondary_text("You'll be signed out of every site. This can't be undone.")
        d.add_button("Cancel", Gtk.ResponseType.CANCEL)
        d.add_button("Clear", Gtk.ResponseType.ACCEPT)
        if d.run() == Gtk.ResponseType.ACCEPT:
            self.profile.context.get_website_data_manager().clear(WebKit2.WebsiteDataTypes.ALL, 0, None, None)
            self._toast_all("Cookies and site data cleared")
        d.destroy()


def main():
    import sys
    app = SeekApp()
    return app.run(sys.argv)
