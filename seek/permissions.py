"""When a site asks for something: your place, the camera, a notification. The
answers last for the session and are kept with the profile (web.py)."""

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import WebKit  # noqa: E402

from .ask import ask as question  # noqa: E402
from .web import host_of  # noqa: E402

# the request -> (what the site wants to do, what the answer is remembered as)
WANTS = (
    (WebKit.GeolocationPermissionRequest, "know your location", ["location"]),
    (WebKit.NotificationPermissionRequest, "show notifications", ["notifications"]),
    (WebKit.ClipboardPermissionRequest, "read your clipboard", []),
)
# Games and films; harmless, and expected.
FINE = (WebKit.PointerLockPermissionRequest, WebKit.MediaKeySystemPermissionRequest)


def _wanted(request):
    if isinstance(request, WebKit.UserMediaPermissionRequest):
        if WebKit.user_media_permission_is_for_display_device(request):
            return "see your screen", []  # asked every time
        audio, video = request.props.is_for_audio_device, request.props.is_for_video_device
        if audio != video:
            return ("use your microphone", ["microphone"]) if audio else ("use your camera", ["camera"])
        return "use your camera or microphone", ["camera", "microphone"]
    return next(((what, kinds) for kind, what, kinds in WANTS if isinstance(request, kind)), (None, []))


def asked(tab, request):
    """The page in `tab` asks for something."""
    what, kinds = _wanted(request)
    if what is None:
        (request.allow if isinstance(request, FINE) else request.deny)()
        return True
    # The page that is there, not one on its way: a page can start for
    # another site and ask in its name.
    return ask(tab, host_of(tab.here or ""), what, kinds, request.allow, request.deny)


def ask(tab, host, what, kinds, allow, deny):
    """Ask whether `host` may `what` ("know your location"), unless it was
    answered already this session for every one of `kinds` (camera,
    microphone, location, notifications). The answer is remembered for
    them; the site card's Forget lets the site ask again. Exactly one of
    allow() and deny() is called, once."""
    store = tab.profile.permissions
    if not host:
        kinds = []  # nobody to remember it for
    known = store.answer(host, kinds)
    if known is not None:
        (allow if known else deny)()
        return True

    def answered(yes):
        # Escape, or the tab going, is no answer: denied this time, not remembered.
        if yes is not None:
            for kind in kinds:
                store.set(host, kind, yes)
        (allow if yes else deny)()

    question(tab.window, f"{host or 'This page'} wants to {what}", None, "Don't Allow", "Allow", answered, danger=False, tab=tab)
    return True
