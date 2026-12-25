"""What a board keeps of an address: its title and a picture, fetched once
with no cookies, and the files its pictures are kept in."""

import json
import re
import threading
import uuid
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Soup", "3.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GdkPixbuf, GLib, Soup, WebKit  # noqa: E402

from .address import is_local  # noqa: E402
from .boards import SMALL, WEB, youtube  # noqa: E402

WAIT_S = 20
PAGE_MOST = 2 << 20       # of a page: what is looked for is near its top
PICTURE_MOST = 30 << 20
DOTS_MOST = 80_000_000    # a small file can unpack to more than the memory there is
WIDE = 480                # the small one
_session = None


class _Head(HTMLParser):
    """og:title, og:image and <title> of a page."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found, self.title, self._in = {}, "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            name = (a.get("property") or a.get("name") or "").lower()
            if name in ("og:title", "og:image", "og:image:secure_url", "twitter:image") and a.get("content"):
                self.found.setdefault(name, a["content"])
        elif tag == "title" and not self.title:
            self._in = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in = False

    def handle_data(self, data):
        if self._in:
            self.title += data


def about(text, url):
    """(title, the address of its picture or "") of a page's HTML."""
    p = _Head()
    try:
        p.feed(text)
    except Exception:  # noqa: BLE001 -- whatever a page holds, it is only not described
        pass
    f = p.found
    title = " ".join((f.get("og:title") or p.title).split())[:300]
    return title, picture_at(f.get("og:image:secure_url") or f.get("og:image") or f.get("twitter:image") or "", url)


def picture_at(src, page):
    """The address of a picture a page names, or "": a page on the web can't
    have Seek ask this computer or the network at home for anything."""
    try:
        url = urljoin(page, src.strip()) if src else ""
        if not url.startswith(WEB) or is_local(urlsplit(url).hostname) and not is_local(urlsplit(page).hostname):
            return ""
    except ValueError:
        return ""
    return url


def get(url, most, then, page=None):
    """then(bytes, content type), or then(None, "") for what can't be had."""
    global _session
    if _session is None:
        _session = Soup.Session(timeout=WAIT_S, user_agent=WebKit.Settings().get_user_agent())
    msg = Soup.Message.new("GET", url)
    if msg is None:
        then(None, "")
        return
    if page and page.startswith("https://"):  # some sites give their pictures to their own pages only
        parts = urlsplit(page)
        msg.get_request_headers().append("Referer", f"{parts.scheme}://{parts.netloc}/")
    got = []

    def sent(session, res):
        try:
            stream = session.send_finish(res)
        except GLib.Error:
            then(None, "")
            return
        if int(msg.get_status()) != 200:
            stream.close_async(GLib.PRIORITY_DEFAULT, None, None)
            then(None, "")
            return
        kind = (msg.get_response_headers().get_content_type() or ("",))[0] or ""

        def came(s, res):
            try:
                piece = s.read_bytes_finish(res).get_data()
            except GLib.Error:
                then(None, "")
                return
            got.append(piece or b"")
            if piece and sum(map(len, got)) < most:
                s.read_bytes_async(1 << 17, GLib.PRIORITY_DEFAULT, None, came)
                return
            s.close_async(GLib.PRIORITY_DEFAULT, None, None)
            whole = b"".join(got)
            if piece and kind.startswith("image/"):
                then(None, "")  # half a picture is none
            else:
                then(whole[:most], kind)

        stream.read_bytes_async(1 << 17, GLib.PRIORITY_DEFAULT, None, came)

    _session.send_async(msg, GLib.PRIORITY_DEFAULT, None, sent)


def keep(folder, data, then):
    """Keep a picture's bytes, and small: then(name, (w, h)), or then("", (0, 0)).
    The desktop's own decoder opens it, on another thread (in a sandbox where
    gdk-pixbuf uses glycin)."""
    def work():
        name = uuid.uuid4().hex
        path = folder / name
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o600)
            kind, w, h = GdkPixbuf.Pixbuf.get_file_info(str(path))
            if kind is None or w * h > DOTS_MOST:
                raise ValueError
            end = "." + (kind.get_extensions() or ["img"])[0].lower()[:5]
            small = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), min(WIDE, w), -1, True) if w else None
            if small is None:
                raise ValueError
            small = small.apply_embedded_orientation() or small
            size = small.get_width(), small.get_height()
            path = path.rename(folder / (name + end))
            alpha = small.get_has_alpha()
            small.savev(str(path) + SMALL, "png" if alpha else "jpeg", [] if alpha else ["quality"], [] if alpha else ["85"])
            out = path.name, size
        except (GLib.Error, OSError, ValueError, TypeError):
            path.unlink(missing_ok=True)
            out = "", (0, 0)
        GLib.idle_add(lambda: (then(*out), False)[1])

    threading.Thread(target=work, name="seek-board", daemon=True).start()


def fetch(boards, item):
    """Fill in the title and the picture of a link that was only pasted. An
    address that is a picture becomes one."""
    url, item_id = item["url"], item["id"]

    def still():
        return boards.find(item_id)[1]

    def picture(at, title=""):
        now = still()
        if now is None:
            return
        if title and not now["title"]:
            boards.edit(now, title=title)
        if at:
            get(at, PICTURE_MOST, lambda data, kind: data and add(data), page=url)

    def add(data, **more):
        keep(boards.folder, data, lambda pic, size: kept(pic, size, more))

    def kept(pic, size, more):
        now = still()
        if now is None:  # taken off the board meanwhile
            if pic:
                (boards.folder / pic).unlink(missing_ok=True)
                (boards.folder / (pic + SMALL)).unlink(missing_ok=True)
        elif pic:
            boards.edit(now, pic=pic, w=size[0], h=size[1], **more)

    def page(data, kind):
        if data is None:
            return
        if kind.startswith("image/"):
            add(data, kind="picture")
            return
        charset = re.search(rb"charset=[\"']?([\w-]+)", data[:4096])
        try:
            text = data.decode(charset[1].decode() if charset else "utf-8", "replace")
        except LookupError:
            text = data.decode("utf-8", "replace")
        title, at = about(text, url)
        picture(at, title)

    if vid := youtube(url):
        def told(data, _kind):
            try:
                title = json.loads(data)["title"][:300]
            except (TypeError, ValueError, KeyError):
                title = ""
            picture(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", title)

        get(f"https://www.youtube.com/oembed?format=json&url={quote(f'https://www.youtube.com/watch?v={vid}', safe='')}", PAGE_MOST, told)
    elif url.startswith(WEB):
        get(url, PAGE_MOST, page)


def with_picture(boards, item, src):
    """The picture at `src`, for an item that has none yet."""
    def got(data, _kind):
        if data:
            keep(boards.folder, data, lambda pic, size: pic and boards.find(item["id"])[1] is not None
                 and boards.edit(boards.find(item["id"])[1], pic=pic, w=size[0], h=size[1]))

    get(src, PICTURE_MOST, got, page=item["url"])
