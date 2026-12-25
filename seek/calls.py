"""Video calls: WebKitGTK as distributions build it can't make them (it has no
WebRTC), so a call's link is offered to another browser on the computer."""

import re
import time
from urllib.parse import urlsplit

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GioUnix", "2.0")
from gi.repository import Gdk, Gio, GioUnix, GLib  # noqa: E402

from .ask import ask  # noqa: E402

SOON_S = 20  # after a press or a key: a page that came by itself, as at start, hands nothing over

# Of a host and those under it, the paths that are a call.
_CALLS = {
    "meet.google.com": r"/([a-z]{3}-[a-z]{4}-[a-z]{3}|lookup/.+|new)/?",
    "zoom.us": r"/(j|s|w|wc|my)/.+",
    "teams.microsoft.com": r"/(l/meetup-join|meet|v2/meetup-join)/.+",
    "teams.live.com": r"/(meet|l/meetup-join)/.+",
    "webex.com": r"/(meet|join|wbxmjs|[^/]+/j\.php).*",
    "meet.jit.si": r"/[^/]+",
    "whereby.com": r"/(?!information|user|blog|signup)[^/]+",
}


def is_call(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        (host == h or host.endswith("." + h)) and re.fullmatch(path, parts.path) for h, path in _CALLS.items())


def other_browser():
    """The computer's own browser; Seek being that, another one. None: there is none."""
    ours = ("seek.desktop", "io.github.seek.Browser.desktop")
    first = Gio.AppInfo.get_default_for_type("x-scheme-handler/https", True)
    for app in [first, *Gio.AppInfo.get_all_for_type("x-scheme-handler/https")]:
        info = app and GioUnix.DesktopAppInfo.new(app.get_id() or "")
        if info and app.get_id() not in ours and "WebBrowser" in (info.get_categories() or "").split(";"):
            return app
    return None


def name_of(app):
    return re.sub(r" (Web )?Browser$", "", app.get_display_name())


def came(tab):
    """A page has come in `tab`. If it's a call, it goes to the other browser:
    asked the first time, and in a private window every time."""
    window, url = tab.window, tab.here or ""
    how = window.app.settings["calls"]
    if how == "here" or not is_call(url) or time.monotonic() - window.touched > SOON_S:
        return
    app = other_browser()
    if app is None:
        return
    if how == "away" and not window.profile.private:
        hand_over(tab, app, url)
        return

    def answered(yes):
        if yes:
            if not window.profile.private:
                window.app.settings["calls"] = "away"
            hand_over(tab, app, url)

    ask(window, f"Open this call in {name_of(app)}?", "Seek can't make video calls yet."
        + ("" if window.profile.private else " The next ones will open there by themselves. Settings, General changes that."),
        "Stay Here", f"Open in {name_of(app)}", answered, danger=False, tab=tab)


def hand_over(tab, app, url):
    window = tab.window
    try:
        app.launch_uris([url], Gdk.Display.get_default().get_app_launch_context())
    except GLib.Error:
        window.toast(f"{name_of(app)} didn't open")
        return
    window.toast(f"The call is in {name_of(app)}")

    def leave():  # the page it was opened from again
        if tab.view is not None and tab.here == url and tab in window.tabs:
            if tab.view.can_go_back():
                tab.view.go_back()
            elif len(window.tabs) > 1 and not tab.pinned:
                window.close_tab(tab)
        return False

    GLib.idle_add(leave)
