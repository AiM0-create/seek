"""Bookmarks: a tree of folders in bookmarks.json, and the HTML file every
browser reads and writes. No GTK.

An item is {id, title, url} and a folder {id, title, children}. The folder
named "Home" at the top fills the new tab's grid."""

import html
import time
import uuid
from html.parser import HTMLParser

from . import storage
from .history import bare, page_key

FILE = storage.DATA / "bookmarks.json"
HOME = "Home"
HOME_MOST = 16
DEEPEST = 64


def item(title, url):
    return {"id": uuid.uuid4().hex, "title": title or "", "url": url}


def folder(title, children=()):
    return {"id": uuid.uuid4().hex, "title": title or "Folder", "children": list(children)}


def is_folder(node):
    return "children" in node


def _checked(nodes, depth=0):
    """A stored tree, read back without trusting it."""
    out = []
    for n in nodes if isinstance(nodes, list) and depth < DEEPEST else []:
        if not isinstance(n, dict):
            continue
        title = n.get("title") if isinstance(n.get("title"), str) else ""
        if isinstance(n.get("children"), list):
            new = folder(title, _checked(n["children"], depth + 1))
        elif isinstance(n.get("url"), str) and n["url"].startswith(("http://", "https://", "file://")):
            new = item(title, n["url"])
        else:
            continue
        if isinstance(n.get("id"), str) and n["id"]:
            new["id"] = n["id"]
        if isinstance(n.get("from"), str):
            new["from"] = n["from"]
        out.append(new)
    return out


class Bookmarks:
    def __init__(self, path=FILE):
        self.path = path
        self.tree = _checked(storage.read_json(path, []))
        self.watchers = []
        self.last = None  # the id of the folder last chosen in a page's card: the next goes there too

    def changed(self):
        storage.write_json(self.path, self.tree, keep=True)
        for fn in list(self.watchers):
            fn()

    # -- reading ---------------------------------------------------------------

    def walk(self, nodes=None, path=()):
        """(node, the titles of the folders it's in, the list it's in)."""
        nodes = self.tree if nodes is None else nodes
        for n in list(nodes):
            yield n, path, nodes
            if is_folder(n):
                yield from self.walk(n["children"], path + (n["title"],))

    def items(self):
        return [n for n, _p, _l in self.walk() if not is_folder(n)]

    def folders(self):
        return [(n, path) for n, path, _l in self.walk() if is_folder(n)]

    def by_id(self, id_):
        return next((n for n, _p, _l in self.walk() if n["id"] == id_), None) if id_ else None

    def parent(self, node):
        """The folder it is in; None at the top."""
        return next((f for f, _p in self.folders() if any(n["id"] == node["id"] for n in f["children"])), None)

    def find(self, url):
        key = page_key(url)
        return next((n for n in self.items() if page_key(n["url"]) == key), None) if key else None

    def home(self):
        f = next((n for n in self.tree if is_folder(n) and n["title"] == HOME), None)
        return [n for n in f["children"] if not is_folder(n)][:HOME_MOST] if f else []

    def search(self, text, limit=3):
        """[(url, title)], best first: the address starts with it, then a
        word of the title does, then every word is somewhere."""
        typed = bare(text.strip().lower())
        words = typed.split()
        if len(typed) < 2 or not words:
            return []
        found = []
        for n in self.items():
            address, title = bare(n["url"]).lower(), n["title"].lower()
            if address.startswith(typed):
                score = 3
            elif any(w.startswith(typed) for w in [title, *title.split()]):
                score = 2
            elif all(w in f"{title} {address}" for w in words):
                score = 1
            else:
                continue
            found.append((-score, len(address), n["url"], n["title"]))
        found.sort()
        out, seen = [], set()
        for *_, url, title in found:
            if url not in seen:
                seen.add(url)
                out.append((url, title))
        return out[:limit]

    # -- changing --------------------------------------------------------------

    def add(self, title, url, into=None):
        n = item(title, url)
        (into["children"] if into is not None else self.tree).append(n)
        self.changed()
        return n

    def add_folder(self, title, into=None, items=()):
        """`items`: [(title, url)] it begins with."""
        n = folder(title, [item(t, u) for t, u in items])
        (into["children"] if into is not None else self.tree).append(n)
        self.changed()
        return n

    def remove(self, node):
        """-> what puts it back where it was."""
        for n, _path, where in self.walk():
            if n is node:
                into, at = self.parent(n), where.index(n)
                where.remove(n)
                self.changed()
                return lambda: self._put_back(n, into and into["id"], at)
        return lambda: None

    def _put_back(self, node, into, at):
        if self.by_id(node["id"]) is None:
            f = self.by_id(into)
            (f["children"] if f is not None else self.tree).insert(at, node)
            self.changed()

    def rename(self, node, title, url=None):
        node["title"] = title
        if url:
            node["url"] = url
        self.changed()

    def move(self, node, into, before=None):
        """Into a folder, or the top for None, in front of `before` or last;
        never into itself."""
        if node is before:
            return False
        if node is into or is_folder(node) and any(n is into for n, _p, _l in self.walk(node["children"])):
            return False
        for n, _path, where in self.walk():
            if n is node:
                where.remove(n)
                there = into["children"] if into is not None else self.tree
                there.insert(next((i for i, x in enumerate(there) if x is before), len(there)), n)
                self.changed()
                return True
        return False

    def merge(self, nodes, source=None):
        """Bring in another tree, folder by folder by title. An address
        already in the same folder is left alone. -> (new, already here)."""
        counts = [0, 0]

        def into(mine, theirs):
            here = {page_key(n["url"]) for n in mine if not is_folder(n)}
            for n in theirs:
                if is_folder(n):
                    same = next((m for m in mine if is_folder(m) and m["title"] == n["title"]), None)
                    if same is None:
                        same = folder(n["title"])
                        if source:
                            same["from"] = source
                    into(same["children"], n["children"])
                    if same["children"] and not any(m is same for m in mine):
                        mine.append(same)
                elif page_key(n["url"]) in here:
                    counts[1] += 1
                else:
                    here.add(page_key(n["url"]))
                    new = item(n["title"], n["url"])
                    if source:
                        new["from"] = source
                    mine.append(new)
                    counts[0] += 1

        into(self.tree, _checked(nodes))
        self.changed()
        return tuple(counts)

    def drop_from(self, source):
        """Take out what an import brought (Replace), and its emptied folders."""
        def sift(nodes):
            for n in list(nodes):
                if is_folder(n):
                    sift(n["children"])
                    if n.get("from") == source and not n["children"]:
                        nodes.remove(n)
                elif n.get("from") == source:
                    nodes.remove(n)

        sift(self.tree)

    # -- the file every browser knows ------------------------------------------------

    def to_html(self):
        now = int(time.time())
        out = ["<!DOCTYPE NETSCAPE-Bookmark-file-1>",
               '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
               "<TITLE>Bookmarks</TITLE>", "<H1>Bookmarks</H1>", "<DL><p>"]

        def write(nodes, pad):
            for n in nodes:
                if is_folder(n):
                    out.append(f'{pad}<DT><H3 ADD_DATE="{now}">{html.escape(n["title"])}</H3>')
                    out.append(f"{pad}<DL><p>")
                    write(n["children"], pad + "    ")
                    out.append(f"{pad}</DL><p>")
                else:
                    out.append(f'{pad}<DT><A HREF="{html.escape(n["url"])}" ADD_DATE="{now}">{html.escape(n["title"])}</A>')

        write(self.tree, "    ")
        out.append("</DL><p>")
        return "\n".join(out) + "\n"


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.top = []
        self.stack = [self.top]
        self.name = None  # a folder named, its list yet to open
        self.text = None
        self.href = None

    def handle_starttag(self, tag, attrs):
        if tag == "h3":
            self.text = ""
        elif tag == "a":
            self.href, self.text = dict(attrs).get("href") or "", ""
        elif tag == "dl":
            if self.name is not None and len(self.stack) < DEEPEST:
                f = folder(self.name)
                self.stack[-1].append(f)
                self.stack.append(f["children"])
            else:
                self.stack.append(self.stack[-1])
            self.name = None

    def handle_endtag(self, tag):
        if tag == "h3" and self.text is not None:
            self.name, self.text = self.text.strip(), None
        elif tag == "a" and self.href is not None:
            if self.href.startswith(("http://", "https://")):
                self.stack[-1].append(item((self.text or "").strip(), self.href))
            self.href = self.text = None
        elif tag == "dl" and len(self.stack) > 1:
            self.stack.pop()

    def handle_data(self, data):
        if self.text is not None:
            self.text += data


def from_html(text):
    r = _Reader()
    r.feed(text)
    r.close()
    return r.top
