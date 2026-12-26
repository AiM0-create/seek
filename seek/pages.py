"""Seek's own pages, at seek:// addresses, each in a file of its own. Widgets in a tab, with no web view behind them. No website can open one."""

from importlib import import_module

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from . import plate  # noqa: E402

SCHEME = "seek://"
NAMES = {
    "settings": ("Settings", "preferences-system-symbolic"),
    "history": ("History", "document-open-recent-symbolic"),
    "downloads": ("Downloads", "folder-download-symbolic"),
    "bookmarks": ("Bookmarks", "user-bookmarks-symbolic"),
    "boards": ("Boards", "view-paged-symbolic"),
    "passwords": ("Passwords", "dialog-password-symbolic"),
    "memory": ("Tab Memory", "power-profile-performance-symbolic"),
    "spaces": ("Spaces", "view-grid-symbolic"),
    "sync": ("Sync", "emblem-synchronizing-symbolic"),
    "models": ("Models", "chat-message-new-symbolic"),
    "import": ("Bring Things Over", "document-send-symbolic"),
    "closed": ("Closed Tabs", "user-trash-symbolic"),
    "welcome": ("Welcome", "starred-symbolic"),
}

# Opened from Settings, so each has the way there at its top.
OF_SETTINGS = ("sync", "models", "import", "memory", "spaces", "closed", "passwords")


def kind_of(url):
    """settings, history, downloads and so on; "" for a seek:// address that is none
    of them; None for any other address."""
    if not (url or "").lower().startswith(SCHEME):
        return None
    name = url[len(SCHEME):].strip("/").split("/", 1)[0].split("?", 1)[0].lower()
    return name if name in NAMES else ""


def title_of(url):
    kind = kind_of(url)
    return NAMES[kind][0] if kind else "Nothing here"


def icon_of(url):
    kind = kind_of(url)
    return NAMES[kind][1] if kind else None


# Each page's module is read when the page is first opened.
PLACES = {
    "settings": ("settings_page", "SettingsPage"),
    "history": ("history_page", "HistoryPage"),
    "downloads": ("downloads_page", "DownloadsPage"),
    "bookmarks": ("bookmarks_page", "BookmarksPage"),
    "boards": ("boards_page", "BoardsPage"),
    "passwords": ("passwords_page", "PasswordsPage"),
    "memory": ("memory_page", "MemoryPage"),
    "spaces": ("spaces_page", "SpacesPage"),
    "sync": ("sync_page", "SyncPage"),
    "models": ("models_page", "ModelsPage"),
    "import": ("import_page", "ImportPage"),
    "closed": ("history_page", "ClosedPage"),
    "welcome": ("welcome", "WelcomePage"),
}


def make(tab):
    place = PLACES.get(kind_of(tab.url))
    if place is None:
        return NothingPage(tab)
    module, name = place
    page = getattr(import_module(f".{module}", __package__), name)(tab)
    if kind_of(tab.url) in OF_SETTINGS:
        page.show_way()
    return page


class NothingPage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        names = ", ".join(SCHEME + n for n in NAMES if n != "welcome")
        self.append(plate.label(f"Seek has no page here. It has {names}.", "plate-nothing", halign=Gtk.Align.CENTER))
