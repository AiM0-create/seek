"""The list of keyboard shortcuts (Ctrl+?). What each does is in keys.py."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

# (group, [(what it does, "keys / other keys")]), in two columns.
SHORTCUTS = (
    (
        ("Tabs", [
            ("New tab", "Ctrl T"), ("Close tab", "Ctrl W"), ("Reopen closed tab", "Ctrl Shift T"),
            ("Find an open tab", "Ctrl K"), ("Back to the last used tab, or hold for all", "Ctrl Tab"),
            ("Next / previous tab", "Ctrl PgDn / Ctrl PgUp"), ("Open a page beside this one", "Ctrl Alt N"),
            ("Go to tab 1–8, last", "Ctrl 1–8 / Ctrl 9"), ("Move tab", "Ctrl Shift PgUp / PgDn"),
            ("Pin or unpin", "Ctrl D"), ("Put in a new group", "Ctrl Alt G"), ("Group tabs by site", "Ctrl Alt S"), ("Collapse or show the tabs", "Ctrl S")]),
        ("Links", [
            ("Peek at it", "Shift click"), ("Open in the background", "Ctrl click / Middle click"),
            ("Open in front", "Ctrl Shift click"), ("Open beside this page", "Alt click"), ("From the address field", "Alt Enter / Ctrl Enter")]),
        ("Windows", [
            ("New window", "Ctrl N"), ("New private window", "Ctrl Shift N"), ("Full screen", "F11"),
            ("Quit", "Ctrl Q")]),
    ),
    (
        ("Getting around", [
            ("Address field", "Ctrl L"), ("Back / forward", "Alt ← / Alt →"), ("Reload", "Ctrl R / F5"),
            ("Copy the address", "Ctrl Shift C"), ("Copy it without trackers", "Ctrl Alt C"), ("Bookmark this page", "Ctrl Shift D"), ("Save it to a board", "Ctrl Shift S")]),
        ("On the page", [
            ("Find", "Ctrl F"), ("Next / previous match", "Ctrl G / Ctrl Shift G"),
            ("Ask a model about it", "Ctrl Shift A"),
            ("Zoom in / out / 100%", "Ctrl + / Ctrl − / Ctrl 0"), ("Reading mode", "Ctrl Shift R"),
            ("Hide elements", "Ctrl Shift H"), ("Darken this site, or not", "Ctrl Shift L"), ("Float the video", "Ctrl Shift P"),
            ("Site information", "Ctrl I"), ("Print", "Ctrl P"), ("Web inspector", "F12")]),
        ("Spaces", [("Go to space 1 … 9", "Ctrl Alt 1…9"), ("Next / previous", "Ctrl Alt K / Ctrl Alt J")]),
        ("Seek", [
            ("History", "Ctrl H"), ("Downloads", "Ctrl J"), ("Bookmarks", "Ctrl Shift O"), ("Bookmarks bar", "Ctrl Shift B"), ("Boards", "Ctrl Shift E"),
            ("Settings", "Ctrl ,"), ("This list", "Ctrl ?")]),
    ),
)


def caps(keys):
    """"Ctrl G / Ctrl Shift G" as keycaps, with a slash between the two."""
    box = Gtk.Box(spacing=3, valign=Gtk.Align.CENTER)
    for key in keys.split():
        cap = Gtk.Label(label=key)
        cap.add_css_class("shortcuts-or" if key == "/" else "keycap")
        box.append(cap)
    return box


def show(window):
    page = Gtk.Box(spacing=16, homogeneous=True)
    page.add_css_class("shortcuts")
    for groups in SHORTCUTS:
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        for title, rows in groups:
            group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            name = Gtk.Label(label=title, xalign=0)
            name.add_css_class("shortcuts-title")
            group.append(name)
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            card.add_css_class("shortcuts-card")
            for what, keys in rows:
                row = Gtk.Box(spacing=12)
                row.append(Gtk.Label(label=what, xalign=0, hexpand=True))
                row.append(caps(keys))
                card.append(row)
            group.append(card)
            column.append(group)
        page.append(column)
    scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
    scroller.set_child(page)
    view = Adw.ToolbarView(content=scroller)
    view.add_top_bar(Adw.HeaderBar())
    d = Adw.Dialog(title="Keyboard Shortcuts", child=view, content_width=780)
    if window.has_css_class("dark"):
        d.add_css_class("dark")
    d.present(window)
    return d
