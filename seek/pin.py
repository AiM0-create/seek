"""Saving to a board from a page: the page itself, or a picture or link of it."""

import json

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import grab, plate  # noqa: E402
from .boards import WEB, kind_of, youtube  # noqa: E402
from .marks import _popover  # noqa: E402

# The picture the page gives for itself, else the largest it shows.
LOOK = """JSON.stringify((() => {
  const m = document.querySelector('meta[property="og:image"],meta[name="twitter:image"]');
  let at = m && m.content || "", most = 40000;
  if (!at) for (const i of document.images) {
    const size = i.naturalWidth * i.naturalHeight;
    if (size > most && i.currentSrc.startsWith("http")) { most = size; at = i.currentSrc; }
  }
  return at;
})())"""


def save_card(window, tab, picture="", link=""):
    """Which board: a card with all of them. -> the popover."""
    url = link or tab.url
    if not url.startswith(WEB):
        window.toast("Only pages from the web go on a board")
        return None
    plate.load_css()
    boards = window.app.boards
    # What is asked for is this page's, wherever the tab goes meanwhile.
    title = "" if link else tab.title or ""
    found = []
    if not picture and not link and not youtube(url):
        def looked(val):
            try:
                found.append(json.loads(val.to_string()))
            except (AttributeError, TypeError, ValueError):
                pass

        tab.run(LOOK, looked)

    pop = _popover(window, tab)
    page = plate.vbox("plate")
    box = plate.vbox("plate-edit", 8)
    box.append(plate.label(f"Save {'Picture' if picture else 'Link' if link else 'Page'} to a Board", "plate-title"))
    note = Gtk.Entry(placeholder_text="A note, if you like", width_chars=32)
    box.append(note)

    def save(board):
        pop.popdown()
        words = note.get_text().strip()
        if picture:
            window.toast(f"Saving to {board['title']}…")
            keep_picture(window, board, picture, url, title, words)
            return
        n = len(board["items"])
        item = boards.add(board, kind_of(url), url, title, words)
        new = len(board["items"]) > n
        window.toast(f"Saved to {board['title']}" if new else f"It's on {board['title']} already")
        if not new:
            return
        at = grab.picture_at(found[0], url) if found and isinstance(found[0], str) else ""
        if at:
            grab.with_picture(boards, item, at)
        elif link or youtube(url):
            grab.fetch(boards, item)

    rows = plate.vbox(spacing=2)
    offered = boards.offered()
    for b in offered:
        row = Gtk.Button(child=plate.label(b["title"], "plate-title"))
        row.add_css_class("board-choice")
        row.connect("clicked", lambda _b, b=b: save(b))
        rows.append(row)
    if offered:
        box.append(Gtk.ScrolledWindow(child=rows, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                      max_content_height=260))
    new = Gtk.Entry(placeholder_text="New board" if offered else "Name your first board")
    make = lambda: new.get_text().strip() and save(boards.new(new.get_text()))  # noqa: E731
    new.connect("activate", lambda _e: make())
    foot = Gtk.Box(spacing=8)
    new.set_hexpand(True)
    foot.append(new)
    foot.append(plate.pill("Make", make))
    box.append(foot)
    note.connect("activate", lambda _e: save(offered[0]) if offered else new.grab_focus())
    page.append(box)
    pop.set_child(page)
    pop.note, pop.new, pop.save = note, new, save
    pop.popup()
    (note if offered else new).grab_focus()
    return pop


def keep_picture(window, board, src, url, title, note):
    boards = window.app.boards

    def failed():
        window.toast("The site didn't give Seek that picture")

    def got(data, _kind):
        if data:
            grab.keep(boards.folder, data, kept)
        else:
            failed()

    def kept(pic, size):
        if pic and boards.get(board["id"]) is not None:
            boards.add(board, "picture", url, title, note, pic, size)
            window.toast(f"Saved to {board['title']}")
        else:
            failed()

    if src.startswith("data:"):
        try:
            data = GLib.base64_decode(src.split(";base64,", 1)[1])
        except (IndexError, GLib.Error):
            data = None
        got(data, "")
    else:
        grab.get(src, grab.PICTURE_MOST, got, page=url)
