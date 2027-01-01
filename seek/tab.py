"""One tab: a web view kept alive while it's worth what it costs."""

import base64
import binascii
import json
import time
from html import escape
import weakref
from urllib.parse import urlparse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
gi.require_version("JavaScriptCore", "6.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from . import calls, covers, pages, permissions  # noqa: E402
from .address import clean, is_local  # noqa: E402
from .ask import ask  # noqa: E402
from .web import WORLD, bare, host_of, origin, web_context  # noqa: E402

HTTPS_WAIT_S = 4  # for a site that never answers over https

WEB_SCHEMES = ("http", "https", "file", "about", "data", "blob", "javascript", "webkit", "view-source")


# Other computers' files: opened by itself, a link to one tells them who you are.
NEVER_OUT = ("smb", "cifs", "nfs", "sftp", "ftp", "ftps", "dav", "davs", "afp", "ssh", "telnet", "vnc", "rdp", "file")

SENDING_S = 60 * 60  # an upload not over by then never will be
TRACK_S = 5
SETTLED_S = 10  # since it was left: a title until then is still the page's coming
STIRRED_S = 10 * 60  # a page that changed its title with nobody looking is at something

CRASHES, CRASH_WINDOW_S = 2, 60  # a page that stops more often than this isn't loaded again


def _notice(title, words):
    return f"""<!doctype html><meta name="color-scheme" content="light dark"><title>{title}</title>
<body style="font:16px system-ui;display:grid;place-content:center;height:90vh;text-align:center">
<h1 style="font-size:22px;margin:0 0 .4em">{title}</h1><p style="margin:0;opacity:.7">{words}</p>"""


def _failed(uri, error):
    """What to say when a page didn't come: the reason in plain words, and a way on.
    `error`: None when somebody stopped it."""
    host = escape(host_of(uri) or uri)
    monitor = Gio.NetworkMonitor.get_default()
    if error is None:
        title, words = "Stopped", f"You stopped <b>{host}</b> before it came."
    elif not monitor.get_network_available() and not is_local(host_of(uri) or ""):
        title, words = "You're offline", "Check your Wi-Fi or cable, then try again."
    elif error.matches(Gio.resolver_error_quark(), Gio.ResolverError.NOT_FOUND) or "resolving" in error.message:
        title, words = "Can't find this site", f"There's nothing at <b>{host}</b>. Check the address for a typing mistake."
    else:
        title, words = "This site didn't answer", f"<b>{host}</b> may be down, or busy. Try again in a moment."
    style = ("display:inline-block;margin-top:1.4em;padding:.5em 1.2em;border-radius:99px;text-decoration:none;"
             "background:light-dark(#1c1c1c,#f0f0f0);color:light-dark(#fff,#1c1c1c)")
    small = f'<p style="margin:2em 0 0;opacity:.45;font-size:12px">{escape(error.message if error else "")}</p>'
    body = "background:light-dark(#fff,#1c1c1c)"
    return _notice(title, words).replace('<body style="', f'<body style="{body};', 1) + (
        f'<p style="margin:0"><a href="{escape(uri)}" style="{style}">Try Again</a></p>{small}')


STOPPED = _notice("This page keeps stopping", "Seek has stopped loading it. Press Ctrl+R to try again.")
HUNG = _notice("You stopped this page", "It wasn't responding. Press Ctrl+R to load it again.")


def _encode_state(view):
    return base64.b64encode(view.get_session_state().serialize().get_data()).decode()


class Tab:
    """One web view per tab.

    Switching tabs takes one view out and puts another in: the page doesn't
    reload, keep its scroll or forget what you typed. A tab left alone for a
    while (Settings: sleep_after_minutes) gives its web process back and keeps
    its back/forward history and scroll position, so waking it puts you back
    where you were."""

    @property
    def window(self):
        # Held weakly: the window holds its tabs, and a view's handlers hold
        # the tab through C, so a strong ref back would keep a closed window.
        return self._window()

    def __init__(self, window, url="", title="", pinned=False, state=None, home=None):
        self._window = weakref.ref(window)
        self.profile = window.profile  # its sign-ins, for good: the window may show another space
        self.url = url
        self.title = title
        self.pinned = pinned
        self.group = None  # the group or folder it's in (groups.py)
        self.home = home or (url if pinned else None)
        self.state = state  # serialized back/forward history while asleep
        self.scroll = None
        self.panels = None  # and that of the panels in it, with the page's address
        self.view = None
        self.native = None  # one of Seek's own pages, in place of a view
        self.depths = {}  # how far down each of Seek's own pages it left was scrolled, by address
        self.trail, self.onward = [], []  # what Back and Forward go to where a page of Seek's own is on the way
        self.here = None  # the address of the page that is there; url may be one on its way
        self._asked = None  # the address you chose, until its page comes
        self._opened_by = None  # the tab (weak) whose link opened this one; a tab that only brought a file closes
        self._apps = None  # another app being asked about; False: refused, for this page
        self._stuck = None  # the question about a page that doesn't answer
        self._crashes = []  # when its page last stopped
        self.upgraded = None  # the http address being tried over https
        self._leaving = None  # the page still on its way as https was asked for: it may yet arrive
        self._posting = False  # a form is on its way: not to be asked for again
        self.favicon = None  # Gdk.Paintable | None
        self.last_active = time.time()
        self.left = 0.0  # when it was last left, for Ctrl+Tab; 0 if never looked at
        self.picture = None  # a small one of its page (pictures.py)
        self.pair = None  # the split it's in (split.py)
        self.sounding = 0.0  # since when it has been playing
        self.ahead = 0.0  # when its page began to load with nobody there yet; 0 once seen
        self.heard = 0.0  # when its page last stopped playing something
        self._began = 0.0  # since when it has been
        self.sending = {}  # what its page is asking for now -> since when, if it sends something
        self.stirred = 0.0  # when its page last changed its title with nobody looking
        self.session = None  # the page's sessionStorage while asleep
        self.halted = False  # paused from the column's player
        self.quiet = False  # what plays in it is muted
        self.film = False  # a video in it can be floated
        self.hushed = False  # muted by it, its sound being out of reach
        self.floating = False
        self.failed = self._failing = False  # what shows says that the page didn't come
        self.loading = False
        self.progress = 0.0
        self.reading = False
        self.darkened = False  # by Seek (dusk.py)
        self.dark_itself = None  # what its page measured, None until it has
        self.dusk_choice = None  # switched by hand in a private window
        self.token = None  # what its pages' form script signs its messages with (passwords.py)
        self.signin_url = None  # the page that script is in
        self.sent = self.named = self.caret = None  # a sign-in on its way, the name before it, the box in use
        self.made = None  # passwords.Made, until the page goes
        self.moved_on = False  # a new page came since
        self.kin = None  # the tabs whose pages share this tab's web process (opener and popups)
        self._tied = None  # the tab (weak) that opened this one, while its page can still reach it
        self.dialogs = []  # permission dialogs asked by its page, open now
        self.page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.page.add_css_class("page")
        self.placeholder = None
        self._show_placeholder()
        self.row = None  # built by the window

    def move_to(self, window):
        """Its window from now on. The page stays as it is."""
        self._window = weakref.ref(window)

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
        if getattr(w, "closing", False):
            return False  # its window is going: nothing new for its tabs
        peek = getattr(w, "peek_panel", None)
        return self in w.all_tabs() or (peek is not None and peek.tab is self)

    @property
    def safe(self):
        """Whether its page came over a connection nobody else can read."""
        if not self.url.startswith("https://") or self.failed:
            return False
        if self.view is None:
            return True
        try:
            ok, _cert, errors = self.view.get_tls_info()
            return not (ok and int(errors))
        except (TypeError, ValueError):
            return True

    @property
    def both(self):
        """The two of its split, in their order; or just itself."""
        return self.pair.tabs if self.pair is not None else (self,)

    @property
    def asleep(self):
        return self.view is None and self.native is None

    @property
    def display_title(self):
        address = bare(self.url)
        if address.count("/") == 1:
            address = address.rstrip("/")  # google.com, not google.com/
        return self.title or address or "New Tab"

    # -- the web view -------------------------------------------------------

    def _show_placeholder(self, text=""):
        if self.placeholder is None:
            self.placeholder = Gtk.Label(label=text)
            self.placeholder.add_css_class("placeholder")
            self.placeholder.set_vexpand(True)
            self.placeholder.connect("activate-link", lambda l, _uri: (l.get_root().app.unfloat(), True)[1])
            self.page.append(self.placeholder)
        self.placeholder.set_text(text)
        self.placeholder.set_visible(True)

    def make_view(self, related=None, url_for_shield=None, session=None):
        w = self.window
        ucm = w.app.content.for_host(host_of(url_for_shield or self.url))
        if session:
            ucm = w.app.content.giving(ucm, session)
        props = dict(settings=w.app.web_settings, user_content_manager=ucm)
        if related is not None:
            props["related_view"] = related  # inherits the session
        else:
            props["network_session"] = self.profile.session
            props["web_context"] = web_context()
        view = WebKit.WebView(**props)
        view.set_vexpand(True)
        self._connect(view)
        if self.placeholder:
            self.placeholder.set_visible(False)
        self.page.append(view)
        self.view = view
        self.here = None
        return view

    def _connect(self, v):
        handlers = (
            ("notify::uri", self._on_uri),
            ("notify::title", self._on_title),
            ("notify::favicon", self._on_favicon),
            ("notify::estimated-load-progress", self._on_progress),
            ("notify::is-playing-audio", self._on_sound),
            ("notify::is-loading", self._on_loading),
            ("notify::is-web-process-responsive", self._on_answering),
            ("load-changed", self._on_load_changed),
            ("resource-load-started", self._on_resource),
            ("load-failed", self._on_load_failed),
            ("load-failed-with-tls-errors", self._on_tls_error),
            ("decide-policy", self._on_decide_policy),
            ("create", self._on_create),
            ("close", self._on_close),
            ("mouse-target-changed", self._on_hover),
            ("permission-request", lambda _view, req: permissions.asked(self, req)),
            ("enter-fullscreen", lambda *_: self.window.page_fullscreen(True, self)),
            ("leave-fullscreen", lambda *_: self.window.page_fullscreen(False, self)),
            ("web-process-terminated", self._on_crash),
            ("context-menu", self._on_context_menu),
        )
        for signal, handler in handlers:
            v.connect(signal, handler)
        click = Gtk.GestureClick(button=0)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        # No view as user data: the gesture belongs to the view, and a view
        # held by its own gesture's handler is a cycle that is never freed.
        click.connect("pressed", self._on_button)
        v.add_controller(click)
        fc = v.get_find_controller()
        fc.connect("counted-matches", lambda c, n: self.window.find_bar.counted(n))
        fc.connect("failed-to-find-text", lambda *_: self.window.find_bar.counted(0))

    # -- loading, through the queue ------------------------------------------

    def _queue(self, start):
        def begin():
            self.last_active = time.time()  # it may have waited: left alone from now on
            self.ahead = 0.0 if self.window.on_screen(self) else time.monotonic()
            start()

        self.window.app.load_queue.ask(id(self), begin, visible=self.window.on_screen(self))

    def release(self):
        """Give back the load slot (the tab slept, closed, or finished)."""
        self.window.app.load_queue.done(id(self))

    def load(self, url):
        if self.native is not None and url != self.url:
            self.trail.append(self.native.spot())
            self.onward = []
        self._load(url)

    def visit(self, url):
        """One of Seek's own pages, in this tab. To the one it was come to
        from, that is a step back."""
        was = self.trail[-1] if self.trail else None
        if was is not None and (was == url or url == "seek://settings" and pages.kind_of(was) == "settings"):  # in the section it was in
            self.back()
        else:
            self.load(url)

    def can_go(self, back):
        if self.view is not None and (self.view.can_go_back() if back else self.view.can_go_forward()):
            return True
        return bool(self.trail) if back else self.native is not None and bool(self.onward)

    def back(self):
        if self.view is not None and self.view.can_go_back():
            self.view.go_back()
        elif self.trail:
            self._step(self.trail, self.onward)

    def forward(self):
        if self.view is not None and self.view.can_go_forward():
            self.view.go_forward()
        elif self.native is not None and self.onward:
            self._step(self.onward, self.trail)

    def _step(self, there, here):
        here.append(self.native.spot() if self.native is not None else self.url)
        url = there.pop()
        self._load(url)
        if self.native is not None:
            self.native.scroll_down(self.depths.get(url, 0))

    def _load(self, url):
        self.url = url
        self.reading = False
        if pages.kind_of(url) is not None:
            self._show_native()
            return
        self._drop_native()

        def start():
            if self.view is None:
                self.make_view(url_for_shield=url)
            self._posting = False
            self._asked = url
            # Before it is asked for: as the load starts, WebKit may still
            # name the page this one takes over from.
            self._leaving = (self.view.get_uri() or "about:blank") if self.view.is_loading() else None
            if not self._other_way(self.view, url):
                self.view.load_uri(url)

        self._queue(start)

    def wake(self):
        """Give a sleeping (or never loaded) tab its page back."""
        if not self.asleep or not (self.url or self.state):
            return
        if pages.kind_of(self.url) is not None:
            self._show_native()
            return
        self._queue(self._wake_now)

    # -- Seek's own pages --------------------------------------------------------

    def _show_native(self):
        if self.view is not None:
            self._drop_view(self.view)
        self._drop_native()
        self.release()
        self.state = None
        self.title = pages.title_of(self.url)
        self.placeholder.set_visible(False)
        self.native = pages.make(self)
        self.page.append(self.native)
        self.window.tab_changed(self)

    def _drop_native(self):
        page, self.native = self.native, None
        if page is not None:
            self.depths[page.spot()] = page.depth()
            page.gone()
            self.page.remove(page)
            self.title = ""

    def _wake_now(self):
        if self.view is not None:
            return
        session, self.session = self.session, None
        view = self.make_view(session=session)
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

    @property
    def kept_awake(self):
        """Whether its site was told to stay awake, in its card."""
        host = host_of(self.url)
        return bool(host) and (host in self.profile.awake or host in self.window.app.settings["awake_sites"])

    def keep_awake(self, on):
        """Keep this tab's site awake, or let it sleep again."""
        host = host_of(self.url)
        if not host:
            return
        if self.profile.private:
            (self.profile.awake.add if on else self.profile.awake.discard)(host)
        else:
            s = self.window.app.settings
            s["awake_sites"] = sorted({*s["awake_sites"], host} if on else {*s["awake_sites"]} - {host})

    def keeps_awake(self):
        """Why this tab can't be put to sleep by itself, or None. Waking it
        couldn't give back what it is in the middle of."""
        v = self.view
        if self.window.on_screen(self):
            return "on screen"
        if self.pinned:
            return "pinned"
        if self.kept_awake:
            return "kept awake"
        if self.floating:
            return "floating"
        if self.dialogs:
            return "asking something"
        if v.is_playing_audio() or self.halted:
            return "playing"
        off = WebKit.MediaCaptureState.NONE
        if any(state != off for state in (v.get_camera_capture_state(), v.get_microphone_capture_state(),
                                          v.get_display_capture_state())):
            return "in a call"
        if self.loading:
            return "still loading"
        front = self.window.active
        if self.kin is not None and front in self.kin:
            return "opened the page on screen"
        if self.kin is not None and any(t.view is not None and (t.tied_to(self) or self.tied_to(t)) for t in self.kin):
            return "tied to a pop-up"
        if any(since and time.monotonic() - since < SENDING_S for since in self.sending.values()):
            return "sending something"
        return None

    def tied_to(self, tab):
        """Whether this tab's page can still reach `tab`'s, which opened it. A
        sign-in's pop-up hands its answer over that way; were either put to
        sleep, there'd be nobody to hand it to. A plain link that opens a new
        tab has no such tie."""
        return self._tied is not None and self._tied() is tab

    def _ask_tied(self):
        def said(answer):
            if answer is not None and not answer.to_boolean():
                self._tied = None

        self.run("!!window.opener", said)

    def busy(self):
        """Why this tab isn't put to sleep early, only to spare memory, though
        it may be once it has been left alone for as long as Settings says."""
        if self.sending:
            return "still asking for something"
        if time.time() - self.stirred < STIRRED_S:
            return "its title changed"
        if self.kin is not None and any(t is not self and t.view is not None for t in self.kin):
            return "shares its process"
        return None

    def sleep(self, if_idle=False, done=None, early=False):
        """Give the web process back; keep what it takes to come back. With
        if_idle, not when something was typed into the page, or something
        else keeps it awake by now; with early, not when it is busy either.
        done() is called once either way."""
        done = done or (lambda: None)
        if self.view is None:
            self.release()  # a queued, never-started tab must leave the queue
            done()
            return
        if self.floating:
            done()
            return
        view = self.view

        def got_scroll(v, res):
            typed, session, panels = False, None, None
            try:
                x, y, typed, session, panels = json.loads(v.call_async_javascript_function_finish(res).to_string())
                self.scroll = [int(x), int(y)]
            except Exception:  # noqa: BLE001
                self.scroll = None
                typed = early  # no answer: not sure enough to let it go early
            if self.view is not view or if_idle and (typed or self.keeps_awake() or early and self.busy()):
                self.scroll = None
                self.state = None
            else:
                self.session, self.panels = session, panels
                self._drop_view(view)
            done()

        try:
            self.state = _encode_state(view)
        except (GLib.Error, AttributeError):
            self.state = None
        busy = "await __seek.busy() || " if early else ""  # asked last, typed() is what was typed meanwhile too
        ask = f"const busy = {busy}false; return JSON.stringify([...__seek.scroll(), busy || __seek.typed(), __seek.session(), __seek.panels()])"
        covers.save(self, lambda: view.call_async_javascript_function(ask, -1, None, WORLD, None, None, got_scroll))

    def _on_resource(self, v, resource, request):
        """What the page asks for, until it has it: a page still sending or
        waiting for something isn't one to put to sleep."""
        if v is not self.view:
            return
        sends = request.get_http_method() not in ("GET", "HEAD", "OPTIONS")
        key = object()
        self.sending[key] = time.monotonic() if sends else 0
        going = self.sending  # this page's: the next has its own
        resource.connect("finished", lambda _r: going.pop(key, None))

    def _drop_view(self, view):
        if self.view is not view:
            return
        self.close_dialogs()
        self.view = None
        self.halted = self.hushed = False
        self.loading = False
        self.sending = {}
        self.page.remove(view)
        self._retire(view)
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
        self._drop_native()
        view, self.view = self.view, None
        if view is None:
            return
        view.stop_loading()
        if view.get_parent() is self.page:
            self.page.remove(view)
        self._retire(view)

    def _retire(self, view):
        """A view this tab has just dropped (closed, slept or replaced).

        A view with its own process has that process ended at once. A view
        that shares its process with a popup or opener is different: WebKit
        keeps a popup's view (and so its page) alive after it is dropped, and
        ending the process would end the other page too. While another page
        of the group still lives, the view is disposed, which closes its
        page and drops its handlers; otherwise the process is ended. Nothing
        here ever closes the tab (no try_close())."""
        self.window.app.content.let_go(view)
        group, self.kin, self._tied = self.kin, None, None
        others = []
        if group is not None:
            group.discard(self)
            others = [t for t in group if t.view is not None]
            if len(group) <= 1:
                for t in group:
                    t.kin = None  # a lone survivor shares its process with nobody now
        if others:
            # Disposed, the view closes its page and drops its handlers (as
            # GTK 3's destroy did); the process stays for the other page.
            view.run_dispose()
        else:
            # Its own process, closed, slept or replaced alike: ended now, so
            # a slept tab really gives its memory back (WebKit would keep the
            # process cached). Ending a dropped view's process can't come
            # back into this tab.
            view.terminate_web_process()

    def session_record(self):
        state = self.state
        if self.view is not None:
            try:
                state = _encode_state(self.view)
            except (GLib.Error, AttributeError):
                pass
        return {"url": self.url, "title": self.title, "pinned": self.pinned, "home": self.home, "state": state,
                "group": self.group.id if self.group is not None else None,
                "left": int(time.time() if self.window.on_screen(self) else self.last_active)}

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

    # A view this tab has dropped still says that its title and address are
    # gone as its process ends: that isn't news about the tab.

    def _on_uri(self, v, _):
        if v is not self.view:
            return
        uri = v.get_uri()
        if not uri or origin(uri) != origin(self.here):
            return  # a page on its way: its address shows when it's here
        self.url = self.here = uri
        if not v.is_loading():
            self.window.app.dusk.moved(self)
        self.window.tab_changed(self)

    def _on_title(self, v, _):
        if v is not self.view:
            return
        title = v.get_title() or ""
        if not title and self.title and v.is_loading():
            return  # a new page is on its way: the old name until it has one
        changed = title != self.title and time.time() - self.last_active > SETTLED_S
        self.title = title
        if changed and not self.window.on_screen(self):
            self.stirred = time.time()
        if self.title and not self.profile.private:
            self.profile.history.set_title(self.url, self.title)
        self.window.tab_changed(self)

    @property
    def audible(self):
        """Playing something that can be heard."""
        return self.view is not None and self.view.is_playing_audio() and not self.quiet

    def listen(self):
        """Ask the page whether what plays in it is muted."""
        if self.view is None or not self.view.is_playing_audio():
            return

        def said(val):
            quiet = bool(val is not None and val.to_boolean())
            if self.view is not None and quiet != self.quiet:
                self.quiet = quiet
                self._sounded(self.view)

        self.run("__seek.quiet()", said)

    def look_for_film(self):
        """Ask the page whether it has a video to float."""
        def said(val):
            film = bool(val is not None and val.to_boolean())
            if self.view is not None and not self.floating and film != self.film:
                self.film = film
                self.window.tab_changed(self)

        if self.view is not None and not self.floating:
            self.run("__seek.floats()", said)

    def _on_sound(self, v, _):
        self.quiet = False
        self.listen()
        self._sounded(v)

    def _sounded(self, v):
        if v.is_playing_audio() and not self.quiet and not self.hushed:
            self.halted = False  # playing again, whoever started it
            self._began = self._began or time.time()
        elif self._began:
            # A page that blips as it loads has no place in a track to lose.
            if time.time() - self._began >= TRACK_S:
                self.heard = time.time()
            self._began = 0.0
        self.window.app.screen.heard(self)
        self.window.update_row(self)

    def _on_favicon(self, v, _):
        if v is not self.view:
            return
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
            self.failed, self._failing = self._failing, False  # the first to start after a failure is what says so
            if self._other_way(v, v.get_uri() or ""):
                return
            self._on_its_way(v.get_uri() or "")
        if event == WebKit.LoadEvent.COMMITTED:
            self._asked = self._apps = None
            self.here = v.get_uri()
            self.heard = self.stirred = self._began = 0.0
            if self.here:
                self.url = self.here
                self.window.tab_changed(self)
            self.reading = self.film = False
            if self._leaving is None or v.get_uri() != self._leaving:
                self.upgraded = self._leaving = None
            self._posting = False
            self.apply_zoom(v)
            self.window.app.dusk.page_came(self)
            self.window.app.passwords.page_came(self)
            GLib.idle_add(lambda: self.view is v and calls.came(self) and False)
            self.window.page_came(self, covers.AFTER_COMMIT_MS)
        if event == WebKit.LoadEvent.FINISHED:
            self.window.app.content.given(v)
            self.release()
            self.window.page_came(self)
            if self.moved_on:
                self.window.app.passwords.settle(self)
            if self.title != (v.get_title() or ""):
                self.title = v.get_title() or ""
                self.window.tab_changed(self)
            if not self.profile.private:
                self.profile.history.visit(v.get_uri(), v.get_title() or "")
            if self.scroll:
                x, y = self.scroll
                self.scroll = None
                self.run(f"__seek.scrollTo({x},{y})")
            if self.panels:
                href, panels = self.panels
                self.panels = None
                self.run(f"__seek.scrollPanels({json.dumps(href)}, {json.dumps(panels)})")
            if self._tied is not None:
                self._ask_tied()
            self.window.app.save_soon()

    def _on_its_way(self, uri):
        """A page is asked for. One you chose may show its address at once;
        one the page there went to shows when it comes, or that page would
        stand under the other's name for as long as the other takes."""
        if self._asked and host_of(uri) == host_of(self._asked):
            return
        self._stay()

    def _stay(self):
        """The page that is there is still the one."""
        self._asked = None
        if self.here and self.url != self.here:
            self.url = self.here
            self.window.tab_changed(self)

    def _other_way(self, v, uri):
        """Whether `uri` is to be loaded in a new view, or over https, instead."""
        # A site you've turned blocking off for needs the other content
        # manager, which is fixed when a view is made: so, a new view.
        want = self.window.app.content.for_host(host_of(uri))
        if uri.startswith("http") and self.window.app.content.like(v) is not want and not self.floating:
            v.stop_loading()
            GLib.idle_add(self._rebuild_later, v, uri)
            return True
        return self._try_https(v, uri)

    def apply_zoom(self, view=None):
        """The zoom remembered for the site the page is on (zoom.json)."""
        view = view or self.view
        w = self.window
        if view is None or w is None:
            return
        z = self.profile.zoom.get(host_of(view.get_uri() or self.url))
        if abs(view.get_zoom_level() - z) > 1e-3:
            view.set_zoom_level(z)

    def _try_https(self, v, uri):
        """Ask for an http page over https first (Settings). _plain_http goes
        back to http when the site has none."""
        w = self.window
        parts = urlparse(uri)
        try:
            port = parts.port
        except ValueError:
            return False
        if (parts.scheme != "http" or not w.app.settings["https_first"] or self._posting or port not in (None, 80)
                or is_local(parts.hostname) or parts.hostname in self.profile.http_only):
            return False
        self.upgraded = uri
        v.stop_loading()
        secure = parts._replace(scheme="https", netloc=parts.netloc.removesuffix(":80")).geturl()

        def go():
            if self.view is v and self.upgraded == uri:
                v.load_uri(secure)
                GLib.timeout_add_seconds(HTTPS_WAIT_S, lambda: v.is_loading() and self._plain_http(v, uri) and False)
            return False

        GLib.idle_add(go)
        return True

    def _plain_http(self, v, uri):
        """https didn't work out for `uri` (failed, or took too long)."""
        if self.view is not v or self.upgraded != uri:
            return False
        self.upgraded = None
        self.profile.http_only.add(urlparse(uri).hostname)
        v.load_uri(uri)
        return True

    def _say_failed(self, v, uri, error):
        self._asked = None
        self.url = self.here = uri  # the page saying so takes its place
        self.window.tab_changed(self)
        if not uri.startswith(("http://", "https://")):
            return False
        self.failed = self._failing = True
        v.load_alternate_html(_failed(uri, error), uri, None)
        return True

    def stop(self):
        """Stop loading. Where no page had come yet there is none to stay at, and
        WebKit may go on saying that it loads: a page says so, and tries again."""
        v, url = self.view, self.url
        if v is None or not v.is_loading():
            return
        v.stop_loading()

        def empty():
            return v.get_back_forward_list().get_current_item() is None

        def settle():
            if self.view is v and empty() and not self.failed and self.url == url:
                # Stopped before its process was there, that view shows nothing any more.
                self._say_failed(self._fresh_view(url) if v.is_loading() else v, url, None)
                self.release()
            return False

        if empty():
            GLib.timeout_add(150, settle)

    def _on_load_failed(self, v, event, uri, error):
        if self.upgraded is not None and uri.startswith("https:"):
            if self._plain_http(v, self.upgraded):
                return True
        elif self.upgraded is not None and uri == self.upgraded:
            return True  # stopped by _try_https: https is on its way
        if error.matches(WebKit.NetworkError.quark(), WebKit.NetworkError.CANCELLED) or error.matches(
                WebKit.PolicyError.quark(), WebKit.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE):
            if not v.is_loading():
                self._stay()  # stopped, or it became a download
        else:
            if self._say_failed(v, uri, error):
                self.window.page_came(self)
                self.release()
                return True
        self.window.page_came(self)
        self.release()
        return False

    def _on_tls_error(self, v, failing_uri, cert, errors):
        if self.upgraded is not None and self._plain_http(v, self.upgraded):
            return True  # http was asked for, not this
        host = urlparse(failing_uri).hostname or failing_uri
        v.stop_loading()
        ask(self.window, f"{host} isn't proving who it is",
            "Its certificate isn't valid, so someone could be reading or changing what you "
            "send it. Continue only if you know this site, like a device on your own network.",
            "Go Back", "Continue Anyway", lambda yes: self._tls_answer(v, cert, host, failing_uri, yes), tab=self)
        return True

    def _tls_answer(self, v, cert, host, failing_uri, go_on):
        # WebKit sends no load-failed after a TLS error, so the slot ends here.
        self.release()
        if go_on is True:
            self.profile.session.allow_tls_certificate_for_host(cert, host)
            if self.view is v:
                self._asked = self.url = failing_uri
                v.load_uri(failing_uri)
        elif self.view is v:
            self._stay()

    def _ask_external(self, uri, scheme, gesture):
        """A link another app opens. The site is asked about by name first:
        any page, or an ad in it, can send one."""
        if scheme in NEVER_OUT:
            return
        if scheme == "mailto" and gesture:
            self._open_external(uri, scheme)
            return
        if self._apps is False and gesture:
            self._apps = None  # refused before, but this one was clicked
        if self._apps is not None:
            return
        app = Gio.AppInfo.get_default_for_uri_scheme(scheme)
        if app is None:
            if gesture:
                self.window.toast(f"No app opens {scheme}: links")
            return

        def answered(yes):
            if self._apps is asked:  # not for a page that came since
                self._apps = None if yes else False
            if yes:
                self._open_external(uri, scheme)

        self._apps = asked = ask(self.window, f"Open {app.get_display_name()}?",
                         f"{host_of(self.here or '') or 'This page'} wants to open a link in it.",
                         "Cancel", "Open", answered, danger=False, tab=self)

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
        if scheme == "seek":
            decision.ignore()  # a website has no business opening Seek's pages
            return True
        self._posting = action.get_request().get_http_method() == "POST"
        if self._posting or action.get_navigation_type() == WebKit.NavigationType.FORM_SUBMITTED:
            self.window.app.passwords.form_sent(self)
        if scheme not in WEB_SCHEMES:
            self._ask_external(uri, scheme, action.is_user_gesture())
            decision.ignore()
            return True
        mods = action.get_modifiers()
        ctrl = bool(mods & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(mods & Gdk.ModifierType.SHIFT_MASK)
        # A link click, in this page or for a new window (target=_blank).
        if action.get_navigation_type() == WebKit.NavigationType.LINK_CLICKED:
            middle = action.get_mouse_button() == 2
            if middle or ctrl:
                self.window.open_from(uri, self, select=shift)
                decision.ignore()
                return True
            if mods & Gdk.ModifierType.ALT_MASK:
                self.window.open_beside(uri, self)
                decision.ignore()
                return True
            if shift:
                if self.window.app.settings["peek"]:
                    self.window.peek(uri, self)
                else:
                    self.window.open_tab(uri, after=self)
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
        view = self._fresh_view(uri or self.url)
        view.load_uri(uri or self.url)
        if self.window.active is self:
            view.grab_focus()
        return False

    def _fresh_view(self, uri):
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
            self._retire(old)
        view = self.make_view(url_for_shield=uri)
        if state is not None:
            view.restore_session_state(state)
        return view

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
        view = tab.make_view(related=v, url_for_shield=uri)
        # Blank until its page comes: until then the opener can write in it.
        tab.url = tab.here = "about:blank"
        if uri and uri != "about:blank":
            tab._opened_by = weakref.ref(self)
        # The opener's process is the popup's too.
        group = self.kin if self.kin is not None else set()
        group.update((self, tab))
        self.kin = tab.kin = group
        tab._tied = weakref.ref(self)  # until its page says otherwise
        w.select(tab)
        if put_away is not None:
            # Not inside the opener's own "create": just after it.
            GLib.idle_add(lambda: (peek.tab is put_away and peek.close(), False)[1],
                          priority=GLib.PRIORITY_HIGH_IDLE)
        return view

    def only_a_download(self):
        """The link that opened this tab was a file, which is being written: back to
        where it was. Any sooner, and the download would go with the tab."""
        opener = self._opened_by() if self._opened_by is not None else None
        w = self.window
        if self.alive and self._opened_by is not None and self.here == "about:blank":
            if opener in w.tabs and w.active is self:
                w.select(opener)
            w.close_tab(self, really=True, remember=False)
        return False

    def _on_close(self, v):
        # The page closed itself (window.close()). Only this tab's current
        # view, and only while the tab is open: a dropped or replaced view,
        # or a tab already on its way out, closes nothing.
        if v is self.view and self.alive:
            self.window.close_tab(self, really=True)

    def _on_hover(self, v, hit, mods):
        self.window.show_link(hit.get_link_uri() if hit.context_is_link() else None)

    def _on_answering(self, v, _):
        """Its page stopped answering, or answers again. Only that page hangs:
        the window and the other tabs go on, and here is the way out."""
        if v is not self.view:
            return
        if v.get_is_web_process_responsive():
            if self._stuck is not None:
                self._stuck.close()
            return
        if self._stuck is not None or not self.window.on_screen(self):
            return

        def answered(yes):
            self._stuck = None
            if yes and self.view is v:
                v.terminate_web_process()
                v.load_alternate_html(HUNG, self.url, None)

        self._stuck = ask(self.window, "This page isn't responding",
                          f"{host_of(self.here or '') or 'It'} has been busy for a while. You can wait, or stop it. "
                          "Your other tabs aren't affected.", "Wait", "Stop Page", answered, tab=self)

    def _on_crash(self, v, reason):
        if reason == WebKit.WebProcessTerminationReason.TERMINATED_BY_API:
            return
        now = time.monotonic()
        self._crashes = [t for t in self._crashes if now - t < CRASH_WINDOW_S] + [now]
        if len(self._crashes) > CRASHES:
            self._crashes = []
            v.load_alternate_html(STOPPED, self.url, None)
            return
        self.window.toast("This page stopped working, so it was reloaded")
        GLib.timeout_add(500, lambda: (v.reload(), False)[1])

    def _on_button(self, gesture, n_press, x, y):
        v = gesture.get_widget()
        button = gesture.get_current_button()
        if button == 8:
            self.back()
        elif button == 9:
            self.forward()
        else:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def _add_clean_link(self, menu, i, link):
        action = Gio.SimpleAction.new("copy-clean", None)
        action.connect("activate", lambda *_: self.window.copy_clean(link))
        menu.insert(WebKit.ContextMenuItem.new_from_gaction(action, "Copy Clean Link", None), i + 1)

    def _add_page_items(self, menu, chosen):
        """For the page itself, or the words chosen in it, what a browser's menu is opened for."""
        w = self.window
        at = next((i for i, item in enumerate(menu.get_items()) if item.get_stock_action() == WebKit.ContextMenuAction.INSPECT_ELEMENT),
                  menu.get_n_items())
        if at and menu.get_item_at_position(at - 1).is_separator():
            at -= 1

        def search(value):
            words = " ".join((value.to_string() if value is not None else "").split())[:300]
            if words:
                w.open_from(w.app.settings.search_url(words), self, select=True)

        items = [("search-chosen", "Search the Web for This", lambda: self.run("String(getSelection())", search))] if chosen else [
            ("page-bookmark", "Bookmark This Page", w.bookmark), ("page-board", "Save to a Board…", w.save_to_board),
            ("page-find", "Find on the Page", w.open_find), ("page-reader", "Reading Mode", w.toggle_reader),
            ("page-save", "Save Page…", w.save_page), ("page-print", "Print…", w.print_page)]
        menu.insert(WebKit.ContextMenuItem.new_separator(), at)
        for i, (name, label, fn) in enumerate(items, at + 1):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda *_, fn=fn: fn())
            menu.insert(WebKit.ContextMenuItem.new_from_gaction(action, label, None), i)

    def _on_context_menu(self, v, menu, hit):
        A = WebKit.ContextMenuAction
        for i, item in enumerate(list(menu.get_items())):
            act = item.get_stock_action()
            if act == A.OPEN_LINK_IN_NEW_WINDOW and hit.context_is_link():
                link = hit.get_link_uri()
                if not link.lower().startswith(("http://", "https://")):
                    menu.remove(item)  # Seek's own pages and your files aren't a site's to open
                    continue
                gaction = Gio.SimpleAction.new("open-in-tab", None)
                gaction.connect("activate", lambda *_: self.window.open_from(link, self))
                menu.remove(item)
                menu.insert(WebKit.ContextMenuItem.new_from_gaction(gaction, "Open Link in New Tab", None), i)
                beside = Gio.SimpleAction.new("open-beside", None)
                beside.connect("activate", lambda *_: self.window.open_beside(link, self))
                menu.insert(WebKit.ContextMenuItem.new_from_gaction(beside, "Open Link Beside This Page", None), i + 1)
            elif act == A.COPY_LINK_TO_CLIPBOARD and hit.context_is_link() and clean(hit.get_link_uri()) != hit.get_link_uri():
                self._add_clean_link(menu, i, hit.get_link_uri())
            elif (act == A.OPEN_IMAGE_IN_NEW_WINDOW and hit.context_is_image()
                    and hit.get_image_uri().lower().startswith(("http://", "https://"))):
                picture = Gio.SimpleAction.new("open-picture", None)
                picture.connect("activate", lambda *_, uri=hit.get_image_uri(): self.window.open_from(uri, self))
                menu.remove(item)
                menu.insert(WebKit.ContextMenuItem.new_from_gaction(picture, "Open Image in New Tab", None), i)
            elif act in (
                A.OPEN_IMAGE_IN_NEW_WINDOW,
                A.OPEN_VIDEO_IN_NEW_WINDOW,
                A.OPEN_AUDIO_IN_NEW_WINDOW,
                A.OPEN_FRAME_IN_NEW_WINDOW,
            ):
                menu.remove(item)
        if hit.context_is_media() and self in self.window.tabs:
            aloft = Gio.SimpleAction.new("float", None)
            aloft.connect("activate", lambda *_: self.window.app.toggle_float(self))
            menu.prepend(WebKit.ContextMenuItem.new_separator())
            menu.prepend(WebKit.ContextMenuItem.new_from_gaction(aloft, "Bring the Video Back" if self.floating else "Float the Video", None))
        # Only what is the web's: not a file of yours a page points at.
        src = hit.get_image_uri() if hit.context_is_image() else ""
        link = hit.get_link_uri() if hit.context_is_link() else ""
        src = src if src.startswith(("http://", "https://", "data:image/")) else ""
        link = link if link.lower().startswith(("http://", "https://")) else ""
        plain = not (hit.context_is_link() or hit.context_is_image() or hit.context_is_media() or hit.context_is_editable())
        if plain and not self.window.little:
            self._add_page_items(menu, hit.context_is_selection())
        if src or link:
            menu.append(WebKit.ContextMenuItem.new_separator())
        for name, what in (("Picture", {"picture": src}), ("Link", {"link": link})):
            if any(what.values()):
                action = Gio.SimpleAction.new(f"board-{name.lower()}", None)
                action.connect("activate", lambda *_, what=what: self.window.save_to_board(self, **what))
                menu.append(WebKit.ContextMenuItem.new_from_gaction(action, f"Save {name} to a Board…", None))
        return False
