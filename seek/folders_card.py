"""Choosing folders for downloads: a dialog with one for each site."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import address, folders, plate  # noqa: E402
from .names import ascii_of, display  # noqa: E402
from .web import host_of  # noqa: E402


def choose(window, title, start, then):
    """then(path) once a folder is chosen."""
    dialog = Gtk.FileDialog(title=title, initial_folder=Gio.File.new_for_path(str(start)))

    def chosen(d, res):
        try:
            folder = d.select_folder_finish(res)
        except GLib.Error:
            return  # put away without choosing
        if folder is not None and folder.get_path():
            then(folder.get_path())

    dialog.select_folder(window, None, chosen)


def choose_for(window, host, then=lambda: None):
    """A folder for what is downloaded from `host`."""
    settings = window.app.settings
    site = folders.site_for(settings, host)

    def chosen(path):
        folders.set_site(settings, host, path)
        window.toast(f"Downloads from {display(host)} go in {folders.short(path)}")
        then()

    choose(window, f"Save downloads from {display(host)} in", folders.rules(settings).get(site) or folders.general(settings), chosen)


def manage(window):
    """Every site with a folder of its own. -> the dialog."""
    plate.load_css()
    settings = window.app.settings
    page = plate.vbox("plate")
    box = plate.vbox("folders-card", 12)
    page.append(box)
    box.append(plate.label("Download Folders", "plate-title"))
    box.append(plate.label("What you download from these sites goes straight to its folder.", "plate-detail", wrap=True))
    rows = plate.vbox("plate-card")
    box.append(rows)
    d = Adw.Dialog(title="Download Folders", content_width=460, child=page)

    def fill():
        while (c := rows.get_first_child()) is not None:
            rows.remove(c)
        of = folders.rules(settings)
        rows.set_visible(bool(of))
        for host, folder in of.items():
            rows.append(plate.line(display(host), folders.short(folder), (
                plate.pill("Change…", lambda h=host: choose_for(window, h, fill)),
                plate.door("window-close-symbolic", f"Save downloads from {display(host)} as usual again", lambda h=host: forget(h)))))

    def forget(host):
        folders.set_site(settings, host, None)
        fill()

    def add():
        url = address.parse(d.site.get_text().strip()) or ""
        host = ascii_of(host_of(url if "://" in url else f"https://{url}"))
        if not host:
            window.toast("Type a site first, like github.com")
            return
        choose_for(window, host, lambda: (d.site.set_text(""), fill()))

    foot = Gtk.Box(spacing=8)
    d.site = Gtk.Entry(placeholder_text="A site, like github.com", hexpand=True)
    d.site.connect("activate", lambda _e: add())
    foot.append(d.site)
    foot.append(plate.pill("Choose Folder…", add, main=True))
    box.append(foot)
    d.fill = fill
    fill()
    d.present(window)
    return d
