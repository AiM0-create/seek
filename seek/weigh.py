"""What each tab's page holds in memory. WebKit doesn't say which process is
whose, so each page is asked, and a small helper in its process answers
(page-helper, built by install.sh). Without the helper nobody answers."""

from pathlib import Path

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import Gio, GLib, WebKit  # noqa: E402

from .shield import PAGES  # noqa: E402

FOLDER = Path(__file__).resolve().parent.parent / "page-helper" / "target" / "release"
NAME = "seek-memory"
WAIT_MS = 1500  # a page that hangs doesn't answer


def there():
    return (FOLDER / "libseek_page.so").exists()


def prepare(context):
    """Every page's process made from now on gets the helper, which also runs
    the ad blocker's scripts (shield.py)."""
    if not there():
        return
    PAGES.mkdir(parents=True, exist_ok=True)
    for folder in (FOLDER, PAGES):
        context.add_path_to_sandbox(str(folder), True)

    def give(c):
        c.set_web_process_extensions_directory(str(FOLDER))
        c.set_web_process_extensions_initialization_user_data(GLib.Variant("s", str(PAGES)))

    context.connect("initialize-web-process-extensions", give)


def ask(tabs, done):
    """done({tab: (process, MB)}), once, for the tabs that are awake and
    answered. Two with the same process share it, and the MB."""
    awake = [t for t in tabs if t.view is not None]
    got, left, stop = {}, set(awake), Gio.Cancellable()

    def over():
        nonlocal left
        if left is not None:
            left = None
            done(got)
        return False

    def answered(view, res, tab):
        try:
            process, kb = view.send_message_to_page_finish(res).get_parameters().unpack()
            if kb and left is not None:
                got[tab] = (process, kb / 1024)
        except (GLib.Error, AttributeError, TypeError, ValueError):
            pass
        if left is not None:
            left.discard(tab)
            if not left:
                GLib.source_remove(late)
                over()

    def too_late():
        over()
        stop.cancel()
        return False

    if not awake:
        over()
        return
    late = GLib.timeout_add(WAIT_MS, too_late)
    for t in awake:
        t.view.send_message_to_page(WebKit.UserMessage.new(NAME, None), stop, answered, t)


def text(mb):
    return f"{mb / 1024:.1f} GB" if mb >= 1000 else f"{mb:.0f} MB"
