"""Which folder a download goes in: its site's, else its kind's inside the
Downloads folder, else that folder itself. No widgets (folders_card.py)."""

from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

KINDS = ("Pictures", "Videos", "Music", "Documents", "Archives", "Apps")
# What the desktop calls an archive, or nothing in particular.
APPS = (".deb", ".rpm", ".appimage", ".flatpakref", ".flatpak", ".snap", ".exe", ".msi", ".dmg", ".pkg", ".apk")
ICONS = {
    "image-x-generic": "Pictures", "video-x-generic": "Videos", "audio-x-generic": "Music",
    "x-office-document": "Documents", "x-office-spreadsheet": "Documents", "x-office-presentation": "Documents",
    "text-x-generic": "Documents", "package-x-generic": "Archives",
}


def kind_of(name, mime=""):
    """One of KINDS, or "" for what is none of them. The name comes first: it
    is what the file is opened by, and sites are careless with the other."""
    if name.lower().endswith(APPS):
        return "Apps"
    kind, unsure = Gio.content_type_guess(name, None)
    if unsure or kind == "application/octet-stream":
        kind = Gio.content_type_from_mime_type(mime or "") or kind
    return ICONS.get(Gio.content_type_get_generic_icon_name(kind) or "", "")


def rules(settings):
    """{site: folder}, without trusting the file they were kept in."""
    kept = settings["downloads_sites"]
    return {k: v for k, v in kept.items() if k and isinstance(v, str) and v.startswith("/")} if isinstance(kept, dict) else {}


def site_for(settings, host):
    """The site with a folder that `host` belongs to, or "": drive.google.com
    is google.com's too, unless it has its own."""
    of = rules(settings)
    while host:
        if host in of:
            return host
        host = host.partition(".")[2]
    return ""


def set_site(settings, host, folder):
    """A folder for a site; None takes it away."""
    now = {k: v for k, v in rules(settings).items() if k != host}
    settings["downloads_sites"] = dict(sorted({**now, host: str(folder)}.items())) if folder else now


def general(settings):
    chosen = settings["downloads_folder"]
    if chosen and Path(chosen).is_dir():
        return Path(chosen)
    return Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or Path.home() / "Downloads")


def place(settings, hosts, name, mime=""):
    """(folder, the site whose folder is missing or ""). `hosts`: the page's
    first, then the file's own. A folder that was chosen is never made anew:
    it may be on a disk that isn't there now."""
    missing = ""
    for host in hosts:
        site = site_for(settings, host)
        if site:
            folder = Path(rules(settings)[site])
            if folder.is_dir():
                return folder, ""
            missing = site
            break
    folder = general(settings)
    kind = kind_of(name, mime) if settings["downloads_by_kind"] else ""
    return (folder / kind if kind else folder), missing


def short(folder):
    folder, home = str(folder), str(Path.home())
    return "~" + folder[len(home):] if folder.startswith(home + "/") else folder
