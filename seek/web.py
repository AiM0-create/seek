"""Everything between Seek and WebKit 6.0: addresses, network sessions,
user content, and the web settings every view shares."""

import os
import re
from pathlib import Path
from urllib.parse import urlparse

import gi

gi.require_version("WebKit", "6.0")
gi.require_version("JavaScriptCore", "6.0")
gi.require_version("Soup", "3.0")
from gi.repository import GLib, Soup, WebKit  # noqa: E402

from . import address, bookmarks, ease, jar, spaces, storage, weigh  # noqa: E402
from .bookmarks import Bookmarks  # noqa: E402
from .history import History  # noqa: E402
from .names import ascii_of, display  # noqa: E402

HERE = Path(__file__).resolve().parent
PAGE_JS = (HERE / "page.js").read_text()
WORLD = "seek"
YOUTUBE = ("*://*.youtube.com/*", "*://*.youtube-nocookie.com/*")
# A page process starts giving memory back past a third of this, and gives
# all it can past half (WebKit's own figure is 3 GB). Never killed for it.
# At 1024 a YouTube tab held 400 to 620 MB, at 512 about 400, for the same
# work of the processor (25 Dec 2026).
PAGE_MEMORY_MB = 512


def address_for(text, settings):
    """An address if what was typed is one (address.py), else a search for
    it, on a site when it starts with one's keyword.

    Returns (url, is_search)."""
    text = text.strip()
    if not text:
        return None, False
    if text.startswith(("/", "~/")):
        path = os.path.expanduser(text)
        if os.path.exists(path):
            return GLib.filename_to_uri(os.path.abspath(path)), False
    url = address.parse(text)
    if url is not None:
        return url, False
    found = address.keyword(text)
    if found:
        return found[0].url(found[1]), True
    return settings.search_url(text), True


def base_domain(host):
    """example.co.uk of www.example.co.uk; the host itself if it has none."""
    try:
        return Soup.tld_get_base_domain(host)
    except GLib.Error:
        return host


def at_rest(url):
    """(before, name, after) of an address when nobody is editing it: the
    name is the part that says whose it is."""
    try:
        p = urlparse(url or "")
        host, port = ascii_of(p.hostname or ""), p.port
    except ValueError:
        return "", bare(url), ""
    if p.scheme not in ("http", "https") or not host:
        return "", bare(url), ""
    host = host.removeprefix("www.") if host.count(".") >= 2 else host
    # The same labels as shown: the name is the last few, in any alphabet.
    count = base_domain(host).count(".") + 1
    labels = display(host).split(".")
    before, name = ".".join(labels[:-count]), ".".join(labels[-count:])
    after = (f":{port}" if port else "") + (p.path if p.path != "/" else "") + (f"?{p.query}" if p.query else "")
    return before + "." if before else "", name, after


def host_of(url):
    try:
        return (urlparse(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def origin(url):
    """The part of an address a page can't change without another page coming."""
    try:
        p = urlparse(url or "")
        return p.scheme, p.netloc
    except ValueError:
        return None


_IP_HOST = re.compile(r"^(\d{1,3}(\.\d{1,3}){3}|[0-9a-f:]*:[0-9a-f:.]*)$", re.I)


def pin_letter(url, title):
    """The letter a tab shows without a favicon, or None for a globe icon.

    A site's own name gives it; an IP address or localhost has no name worth
    a letter, so the page title does, and with none the caller draws a globe."""
    host = host_of(url)
    if host and host != "localhost" and not _IP_HOST.match(host):
        return host[:1].upper()
    if not host and url:
        host = bare(url)
        if host and host[:1].isalpha():
            return host[:1].upper()
    return next((c.upper() for c in (title or "") if c.isalpha()), None)


def bare(url):
    """The address as people say it: no scheme, no www."""
    return re.sub(r"^[a-z]+://(www\.)?", "", url or "", flags=re.I)


def web_settings(smooth=False):
    ws = WebKit.Settings()
    ws.set_enable_developer_extras(True)
    ws.set_enable_smooth_scrolling(smooth)
    ws.set_enable_back_forward_navigation_gestures(True)  # two-finger swipe: back / forward
    ws.set_javascript_can_open_windows_automatically(False)
    ws.set_enable_webrtc(True)
    ws.set_enable_media_stream(True)
    ws.set_enable_encrypted_media(True)
    ws.set_media_playback_requires_user_gesture(False)
    return ws


_context = None
camera = False  # whether pages may ask for the camera (Settings, Privacy); as the app starts


def web_context():
    """The WebKit context every view shares, with a limit on page memory
    (which can only be given as it is made)."""
    global _context
    if _context is None:
        limits = WebKit.MemoryPressureSettings.new()
        limits.set_memory_limit(PAGE_MEMORY_MB)
        _context = WebKit.WebContext(memory_pressure_settings=limits)
        weigh.prepare(_context)
        if camera:
            # WebKit's sandbox hides every camera. PipeWire's door shows them,
            # and each site still has to ask (permissions.py).
            _context.add_path_to_sandbox(os.path.join(GLib.get_user_runtime_dir(), "pipewire-0"), False)
        _context.set_cache_model(WebKit.CacheModel.WEB_BROWSER)
        _context.set_spell_checking_enabled(True)
        langs = [l for l in GLib.get_language_names() if "." not in l and l != "C"][:2]
        _context.set_spell_checking_languages(langs or ["en_US"])
    return _context


PERMISSION_KINDS = ("camera", "microphone", "location", "notifications")


class SitePermissions:
    """What each site was allowed or refused, for as long as Seek runs.

    Asked once, a site isn't asked again until its answer is forgotten (the
    site card's Forget)."""

    def __init__(self):
        self._given = {}  # host -> {kind: bool}

    def of(self, host):
        """[(kind, allowed)] for `host`, in PERMISSION_KINDS order."""
        given = self._given.get(host or "", {})
        return [(k, given[k]) for k in PERMISSION_KINDS if k in given]

    def set(self, host, kind, allowed):
        if host and kind in PERMISSION_KINDS:
            self._given.setdefault(host, {})[kind] = bool(allowed)

    def forget(self, host, kind):
        given = self._given.get(host or "")
        if given is not None:
            given.pop(kind, None)
            if not given:
                del self._given[host]

    def answer(self, host, kinds):
        """True or False when every kind asked has the same stored answer;
        None when any of them still has to be asked."""
        given = self._given.get(host or "", {})
        answers = {given.get(k) for k in kinds}
        if not kinds or None in answers or len(answers) != 1:
            return None
        return answers.pop()


class Profile:
    """A network session and what goes with it. The session is made the
    first time something asks for it: making it starts WebKit's networking,
    which a window need not wait for to be shown."""

    def __init__(self, app, private=False, key=""):
        self.app = app
        self.private = private
        self.key = key  # spaces.py; "" is the first
        self._data, self._cache = spaces.folders(key)
        if key:
            self._data.mkdir(parents=True, exist_ok=True)
        self._history = self._bookmarks = None
        self.jar = None if private else jar.Jar(app.settings, self._data)  # its session cookies
        self._session = None
        self.permissions = SitePermissions()
        self.awake = set()  # hosts kept awake from a private window: written nowhere
        self.http_only = set()  # hosts found to have no https, until Seek quits
        # A private window's zooms go with it; the others' are kept in zoom.json.
        self.zoom = storage.ZoomStore(None if private else self._data / storage.ZOOM_FILE.name)

    @property
    def history(self):
        """What this profile visited; a private window suggests from the first's."""
        if self._history is None:
            first = self.app.profile
            self._history = first.history if self.private else History(self._data / storage.HISTORY_DB.name)
        return self._history

    @property
    def bookmarks(self):
        if self._bookmarks is None:
            first = self.app.profile
            self._bookmarks = first.bookmarks if self.private else Bookmarks(self._data / bookmarks.FILE.name)
        return self._bookmarks

    def erase(self):
        """Empty it, now. Its folder goes the next time Seek starts."""
        self.history.clear()
        self.bookmarks.tree = []
        self.bookmarks.changed()
        self.clear()

    def clear(self, done=None):
        """Its cookies and site data. done(manager, result) after."""
        for tab in self.app.every_tab():
            if tab.profile is self:
                tab.session = None  # a sleeping page's, which would come back with it
        self.session  # opened first, or it would be filled from the file after this
        if self.jar is not None:
            self.jar.forget()

        def cleared(manager, res):
            if self.jar is not None:
                self.jar.forget()  # and what was read meanwhile
                self.jar.changed()
            if done is not None:
                done(manager, res)

        self.session.get_website_data_manager().clear(WebKit.WebsiteDataTypes.ALL, 0, None, cleared)

    @property
    def session(self):
        if self._session is None:
            self._session = self._make_session()
        return self._session

    @session.setter
    def session(self, value):
        self._session = value

    def _make_session(self):
        app = self.app
        if self.private:
            session = WebKit.NetworkSession.new_ephemeral()
        else:
            back = self.jar.before()
            session = WebKit.NetworkSession.new(str(self._data / "web"), str(self._cache / "web"))
            session.get_cookie_manager().set_persistent_storage(
                str(self._data / "cookies.sqlite"), WebKit.CookiePersistentStorage.SQLITE
            )
        session.set_itp_enabled(True)  # Intelligent Tracking Prevention
        session.get_website_data_manager().set_favicons_enabled(True)
        self._apply_cookies(session)
        if self.jar is not None:
            self.jar.open(session.get_cookie_manager(), back)
        session.connect("download-started", lambda _s, download: app.downloads.start(download, self))
        return session

    def _apply_cookies(self, session):
        P = WebKit.CookieAcceptPolicy
        session.get_cookie_manager().set_accept_policy(
            P.NO_THIRD_PARTY if self.app.settings["block_third_party_cookies"] else P.ALWAYS)

    def apply_cookies(self):
        if self._session is not None:
            self._apply_cookies(self._session)


class Content:
    """The two user content managers every view uses one of: with the ad
    blocker, and without it for the sites you have turned it off for. Both
    carry Seek's page script and the elements you've hidden."""

    def __init__(self, app):
        self.app = app
        self._own = {}  # a view's own manager -> (the one it is like, the script that gives its session back)
        self._hidden = ({}, None)
        self.blocking = self._make(True)
        self.plain = self._make(False)

    def _make(self, blocks):
        ucm = self._bare()
        if not blocks:
            return ucm
        self.app.shield.attach(ucm)
        # YouTube serves its ads itself, so no rule can stop them (youtube.js).
        F, T = WebKit.UserContentInjectedFrames.ALL_FRAMES, WebKit.UserScriptInjectionTime.START
        ucm.add_script(WebKit.UserScript.new(
            (HERE / "youtube.js").read_text(), F, T, YOUTUBE, None))
        ucm.add_script(WebKit.UserScript.new_for_world(
            (HERE / "youtube-mute.js").read_text(), F, T, WORLD, YOUTUBE, None))
        return ucm

    def giving(self, like, session):
        """A manager for one view alone, that has the page it wakes find its
        sessionStorage as it left it, before any script of its own runs: some
        sites keep a sign-in or a form half filled only there. In a shared one
        the script would reach the site's other tabs too."""
        ucm = self._make(like is self.blocking)
        script = WebKit.UserScript.new_for_world(
            f"""try {{
              const [origin, items] = {session};
              if (location.origin === origin && !sessionStorage.length)
                for (const [k, v] of items) sessionStorage.setItem(k, v);
            }} catch (e) {{}}""",
            WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, WORLD, None, None)
        ucm.add_script(script)
        self._own[ucm] = [like, script]
        self._hide(ucm, *self._hidden)
        return ucm

    def given(self, view):
        """Its page has come: what it kept is its own again."""
        own = self._own.get(view.get_user_content_manager())
        if own is not None and own[1] is not None:
            view.get_user_content_manager().remove_script(own[1])
            own[1] = None

    def like(self, view):
        """Which of the two managers this view's is, or was made like."""
        ucm = view.get_user_content_manager()
        return self._own.get(ucm, (ucm,))[0]

    def let_go(self, view):
        ucm = view.get_user_content_manager()
        if self._own.pop(ucm, None) is not None:
            self.app.shield.detach(ucm)

    def _bare(self):
        ucm = WebKit.UserContentManager()
        ucm.add_script(
            WebKit.UserScript.new_for_world(
                PAGE_JS,
                WebKit.UserContentInjectedFrames.TOP_FRAME,
                WebKit.UserScriptInjectionTime.START,
                WORLD,
                None,
                None,
            )
        )
        if not camera:
            ucm.add_script(WebKit.UserScript.new(
                (HERE / "camera-off.js").read_text(), WebKit.UserContentInjectedFrames.TOP_FRAME, WebKit.UserScriptInjectionTime.START, None, None))
        # Video calls: Seek's side listens before the page's side knocks.
        F, T = WebKit.UserContentInjectedFrames.ALL_FRAMES, WebKit.UserScriptInjectionTime.START
        self.app.calling.attach(ucm, WORLD)
        ucm.add_script(WebKit.UserScript.new_for_world((HERE / "rtc-door.js").read_text(), F, T, WORLD, None, None))
        ucm.add_script(WebKit.UserScript.new((HERE / "rtc.js").read_text(), F, T, None, None))
        ucm.register_script_message_handler("seek", WORLD)
        ucm.connect("script-message-received::seek", self.app.on_script_message)
        return ucm

    def for_host(self, host):
        off = not self.app.settings["block_ads"] or self.app.shield.is_allowed(host)
        return self.plain if off else self.blocking

    def apply_hidden(self, hidden, reveal=None):
        """Every remembered selector as a user style sheet; `reveal`, a
        (host, selector), is left out (the site card shows it on hover)."""
        self._hidden = (hidden, reveal)
        for ucm in (self.blocking, self.plain, *self._own):
            self._hide(ucm, hidden, reveal)

    def _hide(self, ucm, hidden, reveal):
        ucm.remove_all_style_sheets()
        if self.app.settings["underline_links"]:
            ucm.add_style_sheet(ease.underline())
        for host, selectors in hidden.items():
            allow = [f"*://{host}/*", f"*://*.{host}/*"]
            for sel in selectors:
                if reveal == (host, sel):
                    continue
                ucm.add_style_sheet(
                    WebKit.UserStyleSheet.new(
                        f"{sel} {{ display: none !important; }}",
                        WebKit.UserContentInjectedFrames.TOP_FRAME,
                        WebKit.UserStyleLevel.USER,
                        allow,
                        None,
                    )
                )
