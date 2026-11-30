"""One tab: a web view kept alive while it's worth what it costs."""

import base64
import binascii
import time
from urllib.parse import urlparse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
gi.require_version("JavaScriptCore", "6.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from .web import WORLD, bare, host_of  # noqa: E402

WEB_SCHEMES = ("http", "https", "file", "about", "data", "blob", "javascript", "webkit", "view-source")


def _encode_state(view):
    return base64.b64encode(view.get_session_state().serialize().get_data()).decode()


class Tab:
    """One web view per tab.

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
        self.favicon = None  # Gdk.Paintable | None
        self.last_active = time.time()
        self.floating = False
        self.loading = False
        self.progress = 0.0
        self.reading = False
        self.shares_process = False  # an opener or a popup: one web process for both
        self.dialogs = []  # permission dialogs asked by its page, open now
        self.page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.page.add_css_class("page")
        self.placeholder = None
        self._show_placeholder()
        self.row = None  # built by the window

    @staticmethod
    def decode_state(record):
        """The saved back/forward history in a session record, or None."""
        state = record.get("state") if record else None
        if not state:
            return None
        try:
            return GLib.Bytes.new(base64.b64decode(state, validate=True))
        except (binascii.Error, ValueError, TypeError):
            return None

    @property
    def alive(self):
        """In its window's column, or the page in its Peek: not closed or
        discarded. Deferred work checks this before it makes a view."""
        w = self.window
        peek = getattr(w, "peek_panel", None)
        return self in w.tabs or (peek is not None and peek.tab is self)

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
            self.placeholder.add_css_class("placeholder")
            self.placeholder.set_vexpand(True)
            self.page.append(self.placeholder)
        self.placeholder.set_label(text)
        self.placeholder.set_visible(True)

    def make_view(self, related=None, url_for_shield=None):
        w = self.window
        ucm = w.app.content.for_host(host_of(url_for_shield or self.url))
        props = dict(settings=w.app.web_settings, user_content_manager=ucm)
        if related is not None:
            props["related_view"] = related  # inherits the session
        else:
            props["network_session"] = w.profile.session
        view = WebKit.WebView(**props)
        self.shares_process = related is not None  # a popup runs in its opener's process
        view.set_vexpand(True)
        self._connect(view)
        if self.placeholder:
            self.placeholder.set_visible(False)
        self.page.append(view)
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
        v.connect("load-failed", self._on_load_failed)
        v.connect("load-failed-with-tls-errors", self._on_tls_error)
        v.connect("decide-policy", self._on_decide_policy)
        v.connect("create", self._on_create)
        v.connect("close", lambda *_: self.window.close_tab(self, really=True))
        v.connect("mouse-target-changed", self._on_hover)
        v.connect("permission-request", lambda view, req: self.window.on_permission(view, req, self))
        v.connect("enter-fullscreen", lambda *_: self.window.page_fullscreen(True))
        v.connect("leave-fullscreen", lambda *_: self.window.page_fullscreen(False))
        v.connect("web-process-terminated", self._on_crash)
        v.connect("context-menu", self._on_context_menu)
        click = Gtk.GestureClick(button=0)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        # No view as user data: the gesture belongs to the view, and a view
        # held by its own gesture's handler is a cycle that is never freed.
        click.connect("pressed", self._on_button)
        v.add_controller(click)
        fc = v.get_find_controller()
        fc.connect("counted-matches", lambda c, n: self.window.on_find_count(c, n))
        fc.connect("failed-to-find-text", lambda *_: self.window.on_find_count(None, 0))

    # -- loading, through the queue ------------------------------------------

    def _queue(self, start):
        visible = self.window.active is self
        self.window.app.load_queue.ask(id(self), start, visible=visible)

    def release(self):
        """Give back the load slot (the tab slept, closed, or finished)."""
        self.window.app.load_queue.done(id(self))

    def load(self, url):
        self.url = url
        self.reading = False

        def start():
            if self.view is None:
                self.make_view(url_for_shield=url)
            self.view.load_uri(url)

        self._queue(start)

    def wake(self):
        """Give a sleeping (or never loaded) tab its page back."""
        if self.view is not None or not (self.url or self.state):
            return
        self._queue(self._wake_now)

    def _wake_now(self):
        if self.view is not None:
            return
        view = self.make_view()
        saved = Tab.decode_state({"state": self.state})
        if saved is not None:
            try:
                view.restore_session_state(WebKit.WebViewSessionState.new(saved))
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
        if self.view is None:
            self.release()  # a queued, never-started tab must leave the queue
            return
        if self.floating:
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
            self.state = _encode_state(view)
        except (GLib.Error, AttributeError):
            self.state = None
        view.evaluate_javascript("__seek.scroll().join(',')", -1, WORLD, None, None, got_scroll)

    def _drop_view(self, view):
        if self.view is not view:
            return
        self.close_dialogs()
        self.view = None
        self.loading = False
        self.page.remove(view)
        self._end_process(view)  # asleep: the process goes back now
        self.release()
        self._show_placeholder(self.display_title)
        self.window.update_row(self)

    def close_dialogs(self):
        """Put away what this tab's page asked for: its page is going."""
        for d in list(self.dialogs):
            d.force_close()  # answers with its close response: deny
        self.dialogs.clear()

    def let_go(self):
        """The tab is closed (or its Peek discarded): stop its page and drop
        the view for good. Taken out of the page, the view has nothing left
        holding it and is freed; its web process is ended as well, so a page
        can't outlive its tab even if something still held the view."""
        self.close_dialogs()
        view, self.view = self.view, None
        if view is None:
            return
        view.stop_loading()
        if view.get_parent() is self.page:
            self.page.remove(view)
        self._end_process(view)

    def _end_process(self, view):
        """End a dropped view's web process now, rather than leave it to exit
        by itself once the view is freed (a sandboxed process doing that
        races its D-Bus proxy going away, and complains on stderr). A process
        shared with a popup or opener is left to the other page; this page
        is only asked to close."""
        if self.shares_process:
            view.try_close()
        else:
            view.terminate_web_process()

    def session_record(self):
        state = self.state
        if self.view is not None:
            try:
                state = _encode_state(self.view)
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
        self.favicon = v.get_favicon()
        self.window.update_row(self)

    def _on_progress(self, v, _):
        self.progress = v.get_estimated_load_progress()
        self.window.update_progress(self)

    def _on_loading(self, v, _):
        self.loading = v.is_loading()
        self.window.update_progress(self)

    def _on_load_changed(self, v, event):
        if event == WebKit.LoadEvent.STARTED:
            # A site you've turned blocking off for needs the other content
            # manager, which is fixed when a view is made: so, a new view.
            uri = v.get_uri() or ""
            want = self.window.app.content.for_host(host_of(uri))
            if uri.startswith("http") and v.get_user_content_manager() is not want and not self.floating:
                v.stop_loading()
                GLib.idle_add(self._rebuild_later, v, uri)
                return
        if event == WebKit.LoadEvent.COMMITTED:
            self.reading = False
        if event == WebKit.LoadEvent.FINISHED:
            self.release()
            if not self.window.profile.private:
                self.window.app.history.visit(v.get_uri(), v.get_title() or "")
            if self.scroll:
                x, y = self.scroll
                self.scroll = None
                self.run(f"__seek.scrollTo({x},{y})")
            self.window.app.save_soon()

    def _on_load_failed(self, v, event, uri, error):
        self.release()
        return False

    def _on_tls_error(self, v, failing_uri, cert, errors):
        host = urlparse(failing_uri).hostname or failing_uri
        v.stop_loading()
        d = Adw.AlertDialog.new(
            f"{host} isn't proving who it is",
            "Its certificate isn't valid, so someone could be reading or changing what you "
            "send it. Continue only if you know this site, like a device on your own network.",
        )
        d.add_response("back", "Go Back")
        d.add_response("go", "Continue Anyway")
        d.set_default_response("back")
        d.set_close_response("back")
        d.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)

        d.choose(
            self.window, None,
            lambda dialog, res: self._tls_answer(v, cert, host, failing_uri, dialog.choose_finish(res)),
        )
        return True

    def _tls_answer(self, v, cert, host, failing_uri, answer):
        # WebKit sends no load-failed after a TLS error, so the slot ends here.
        self.release()
        if answer == "go":
            self.window.profile.session.allow_tls_certificate_for_host(cert, host)
            if self.view is v:
                v.load_uri(failing_uri)

    def _open_external(self, uri, scheme):
        def finished(launcher, res):
            try:
                launcher.launch_finish(res)
            except GLib.Error:
                self.window.toast(f"No app opens {scheme}: links")

        Gtk.UriLauncher.new(uri).launch(self.window, None, finished)

    def _on_decide_policy(self, v, decision, kind):
        T = WebKit.PolicyDecisionType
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
            self._open_external(uri, scheme)
            decision.ignore()
            return True
        mods = action.get_modifiers()
        ctrl = bool(mods & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(mods & Gdk.ModifierType.SHIFT_MASK)
        # A link click, in this page or for a new window (target=_blank).
        if action.get_navigation_type() == WebKit.NavigationType.LINK_CLICKED:
            middle = action.get_mouse_button() == 2
            if middle or ctrl:
                self.window.open_tab(uri, after=self, select=shift)
                decision.ignore()
                return True
            if shift:
                self.window.peek(uri, self)
                decision.ignore()
                return True
        return False

    def _rebuild_later(self, view, uri):
        # The tab may have closed, or its view changed, since this was asked.
        if self.alive and self.view is view:
            self.rebuild_view(uri)
        return False

    def rebuild_view(self, uri=None):
        """A new view for this tab, keeping its history (shield toggles)."""
        if self.floating:
            # The view is in the float window: it comes home first, or it
            # would be taken out of a page it isn't in.
            self.window.app.unfloat(bring_back=False)
        self.close_dialogs()
        old = self.view
        state = None
        if old is not None:
            try:
                state = old.get_session_state()
            except GLib.Error:
                state = None
            self.page.remove(old)
            self.view = None
            self._end_process(old)
        view = self.make_view(url_for_shield=uri or self.url)
        if state is not None:
            view.restore_session_state(state)
        view.load_uri(uri or self.url)
        if self.window.active is self:
            view.grab_focus()
        return False

    def _on_create(self, v, action):
        uri = action.get_request().get_uri()
        w = self.window
        peek = w.peek_panel
        after, put_away = self, None
        if self is peek.tab:
            # From a Peek, the popup goes in front of it, not behind it. A
            # target=_blank link opens without an opener, so the Peek can
            # go; a script's window.open() (a sign-in, say) may need its
            # opener, so the Peek is kept: it moves into the column.
            if action.get_navigation_type() == WebKit.NavigationType.LINK_CLICKED:
                after, put_away = peek.origin, self
            else:
                after = peek.keep()
        tab = w.open_tab(None, after=after, select=True)
        tab.url = uri
        view = tab.make_view(related=v, url_for_shield=uri)
        self.shares_process = True  # the opener's process is the popup's too
        w.select(tab)
        if put_away is not None:
            # Not inside the opener's own "create": just after it.
            GLib.idle_add(lambda: (peek.tab is put_away and peek.close(), False)[1],
                          priority=GLib.PRIORITY_HIGH_IDLE)
        return view

    def _on_hover(self, v, hit, mods):
        self.window.show_link(hit.get_link_uri() if hit.context_is_link() else None)

    def _on_crash(self, v, reason):
        if reason == WebKit.WebProcessTerminationReason.TERMINATED_BY_API:
            return
        self.window.toast("This page stopped working, so it was reloaded")
        GLib.timeout_add(500, lambda: (v.reload(), False)[1])

    def _on_button(self, gesture, n_press, x, y):
        v = gesture.get_widget()
        button = gesture.get_current_button()
        if button == 8:
            v.go_back()
        elif button == 9:
            v.go_forward()
        else:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def _on_context_menu(self, v, menu, hit):
        A = WebKit.ContextMenuAction
        for i, item in enumerate(list(menu.get_items())):
            act = item.get_stock_action()
            if act == A.OPEN_LINK_IN_NEW_WINDOW and hit.context_is_link():
                link = hit.get_link_uri()
                gaction = Gio.SimpleAction.new("open-in-tab", None)
                gaction.connect("activate", lambda *_: self.window.open_tab(link, after=self, select=False))
                menu.remove(item)
                menu.insert(WebKit.ContextMenuItem.new_from_gaction(gaction, "Open Link in New Tab", None), i)
            elif act in (
                A.OPEN_IMAGE_IN_NEW_WINDOW,
                A.OPEN_VIDEO_IN_NEW_WINDOW,
                A.OPEN_AUDIO_IN_NEW_WINDOW,
                A.OPEN_FRAME_IN_NEW_WINDOW,
            ):
                menu.remove(item)
        return False
