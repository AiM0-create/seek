"""Saving to a board from a page: the page itself, or a picture or link of it.
The card is after 21st.dev's Save Button (kokonutui, MIT), in Seek's colours."""

import json

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import grab, plate  # noqa: E402
from .board_looks import thumb  # noqa: E402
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
    box = plate.vbox("save-to", 2)
    box.append(plate.label(f"Save {'picture' if picture else 'link' if link else 'page'} to", "plate-detail"))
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
        window.toast(f"Saved to {board['title']}" if new else f"It's on {board['title']} already", _see(window, board))
        if not new:
            return
        at = grab.picture_at(found[0], url) if found and isinstance(found[0], str) else ""
        if at:
            grab.with_picture(boards, item, at)
        elif link or youtube(url):
            grab.fetch(boards, item)

    rows = plate.vbox(spacing=1)
    offered = boards.offered()
    for b in offered:
        n = len(b["items"])
        pic = next((i for i in b["items"] if i["pic"]), None)
        row = Gtk.Box(spacing=10)
        row.append(thumb(b["title"], path=boards.small(pic) if pic else None))
        words = plate.vbox()
        words.set_hexpand(True)
        words.append(plate.label(b["title"], "plate-title"))
        words.append(plate.label(f"{n} saved" if n else "Empty", "plate-detail"))
        row.append(words)
        if not picture and any(i["url"] == url and i["kind"] != "picture" for i in b["items"]):
            row.append(Gtk.Image(icon_name="object-select-symbolic", tooltip_text="It's on this board"))
        b_ = Gtk.Button(child=row)
        b_.add_css_class("save-row")
        b_.connect("clicked", lambda _b, b=b: save(b))
        rows.append(b_)
    if offered:
        box.append(Gtk.ScrolledWindow(child=rows, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                      max_content_height=258))
    last = Gtk.Box(spacing=10)
    last.add_css_class("save-new")
    plus = Gtk.Image(icon_name="list-add-symbolic", width_request=32, height_request=32)
    plus.add_css_class("board-plus")
    last.append(plus)
    new = Gtk.Entry(placeholder_text="New board" if offered else "Name your first board", hexpand=True)
    last.append(new)

    def make():
        if new.get_text().strip():
            save(boards.new(new.get_text()))

    create = plate.pill("Create", make, main=True)
    create.set_visible(False)
    new.connect("changed", lambda e: create.set_visible(bool(e.get_text().strip())))
    new.connect("activate", lambda _e: make())
    last.append(create)
    box.append(last)
    note = Gtk.Entry(placeholder_text="Add a note", width_chars=30)
    note.add_css_class("save-note")
    note.connect("activate", lambda _e: save(offered[0]) if offered else make() if new.get_text().strip() else new.grab_focus())
    box.append(note)
    page.append(box)
    pop.set_child(page)
    pop.note, pop.new, pop.save = note, new, save
    pop.popup()
    # The board used last is one Enter away; a note is there to be clicked.
    (rows.get_first_child() or new).grab_focus()
    return pop


def _see(window, board):
    def go():
        url = f"seek://boards/{board['id']}"
        tab = window.open_page(url)
        if tab.url != url:  # another board was open there
            tab.load(url)

    return "Open Board", go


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
            window.toast(f"Saved to {board['title']}", _see(window, board))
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
