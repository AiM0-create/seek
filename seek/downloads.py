"""What was downloaded and what is on its way. The page showing it is in
pages.py; no widgets here.

WebKitGTK can stop a download but not pause one, so there is no pause: a
stopped or failed one can be started again from the beginning."""

import time
import weakref
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gio, GLib, Gtk, WebKit  # noqa: E402

from . import folders, storage  # noqa: E402
from .web import host_of  # noqa: E402

FILE = storage.DATA / "downloads.json"
KEEP = 50
STALLED_S = 10  # with no bytes for this long
UNDERWAY = "underway"
DONE, FAILED, STOPPED = "done", "failed", "stopped"


def size_text(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") or n >= 100 else f"{n:.1f} {unit}"
        n /= 1000


def launch(window, item, folder=False):
    """The file of `item` in the app for it, or the folder it is in."""
    def done(l, res):
        try:
            (l.open_containing_folder_finish if folder else l.launch_finish)(res)
        except GLib.Error:
            window.toast("Couldn't open the folder" if folder else f"No app opens {item.name}")

    launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(item.path))
    (launcher.open_containing_folder if folder else launcher.launch)(window, None, done)


class Item:
    def __init__(self, url, name="", path="", state=UNDERWAY, size=0, when=None, private=False, profile="", site=""):
        self.url, self.name, self.path = url, name, path
        self.state, self.size, self.when = state, size, when or time.time()
        self.private = private  # never written down
        self.profile = profile  # whose sign-ins it was fetched with (spaces.py)
        self.site = site  # the page's it was started from: files often come from elsewhere
        self.why = ""
        self.total = 0  # 0 while the server hasn't said
        self.last_bytes = time.monotonic()
        self.download = None

    @property
    def stalled(self):
        return self.state == UNDERWAY and time.monotonic() - self.last_bytes >= STALLED_S

    @property
    def fraction(self):
        return min(1.0, self.size / self.total) if self.total else None

    def status(self):
        if self.state == UNDERWAY:
            amount = f"{size_text(self.size)} of {size_text(self.total)}" if self.total else size_text(self.size)
            return f"Stalled · {amount}" if self.stalled else amount
        if self.state == FAILED:
            return f"Failed: {self.why}" if self.why else "Failed"
        if self.state == STOPPED:
            return "Stopped"
        if not Path(self.path).exists():
            return "Moved or deleted"
        return size_text(self.size)

    def record(self):
        return {k: getattr(self, k) for k in ("url", "name", "path", "state", "size", "when", "profile", "site")}


def parse(stored):
    """The remembered downloads, read back without trusting the file."""
    out = []
    for r in stored if isinstance(stored, list) else []:
        if not isinstance(r, dict) or not all(isinstance(r.get(k), str) for k in ("url", "name", "path")):
            continue
        size, when = r.get("size"), r.get("when")
        state = r.get("state")
        out.append(Item(r["url"], r["name"], r["path"],
                        # Under way when Seek went: it went with it.
                        state if state in (DONE, FAILED, STOPPED) else STOPPED,
                        size if isinstance(size, (int, float)) else 0,
                        when if isinstance(when, (int, float)) else 1,
                        profile=r["profile"] if isinstance(r.get("profile"), str) else "",
                        site=r["site"] if isinstance(r.get("site"), str) else ""))
    return out[:KEEP]


class Downloads:
    def __init__(self, app, path=FILE):
        self.app = app
        self.path = path
        self.items = parse(storage.read_json(path, []))  # latest first
        self.watchers = []  # called after any change
        self._again = {}  # address: the site it was first started from

    def changed(self, save=True):
        if save:
            storage.write_json(self.path, [i.record() for i in self.items if not i.private][:KEEP])
        for fn in list(self.watchers):
            fn()

    def folder(self):
        return folders.general(self.app.settings)

    def start(self, download, profile):
        """A download WebKit has just begun."""
        request = download.get_request()
        item = Item(request.get_uri() if request else "", private=profile.private, profile=profile.key)
        item.download = download
        view = download.get_web_view()
        headers = request.get_http_headers() if request else None
        # A link that opened a tab of its own only says where it was in its Referer.
        hosts = [self._again.pop(item.url, ""), host_of(view.get_uri() or "") if view else "",
                 host_of(headers.get_one("Referer") or "") if headers else "", host_of(item.url)]
        hosts = [h for h in hosts if h]
        item.site = hosts[0] if hosts else ""

        def destination(dl, suggested):
            response = dl.get_response()
            folder, missing = folders.place(self.app.settings, hosts, suggested or "", (response.get_mime_type() or "") if response else "")
            if missing:
                self.app._toast(f"The folder for {missing} isn't there: saving in {folder.name}")
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                item.why = e.strerror or str(e)
                item.state = FAILED
                self.app._toast(f"Couldn't save the download: {item.why}")
                dl.cancel()
                self.changed()
                return True
            path = storage.download_path(folder, suggested)
            dl.set_destination(str(path))
            item.path, item.name = str(path), path.name
            item.total = response.get_content_length() if response else 0
            self.items.insert(0, item)
            self.app._toast(f"Downloading {path.name}…")
            self.changed()
            return True

        def received(_dl, length):
            item.size += length
            item.last_bytes = time.monotonic()

        def failed(_dl, err):
            if item.state != UNDERWAY:
                return
            if err.matches(WebKit.download_error_quark(), WebKit.DownloadError.CANCELLED_BY_USER):
                item.state = STOPPED
            else:
                item.state, item.why = FAILED, err.message
                self.app._toast(f"Download failed: {err.message}", ("Try Again", lambda: item in self.items and self.retry(item)))

        def finished(_dl):
            if item.state == UNDERWAY:
                item.state = DONE
                if item.path:
                    try:
                        item.size = Path(item.path).stat().st_size
                    except OSError:
                        pass
                    w = self.app._front_window()
                    if w:
                        w.toast(f"Downloaded {item.name} to {Path(item.path).parent.name}",
                                ("Open", lambda: launch(w, item)), ("Show in Folder", lambda: launch(w, item, True)))
            item.download = None
            self.changed()

        of = weakref.ref(view) if view is not None else lambda: None  # its page shouldn't stay for the download

        def written(_dl, _path):
            tab = next((t for w in self.app.windows for t in w.tabs if t.view is not None and t.view is of()), None)
            if tab is not None:
                GLib.idle_add(tab.only_a_download)

        download.connect("decide-destination", destination)
        download.connect("created-destination", written)
        download.connect("received-data", received)
        download.connect("failed", failed)
        download.connect("finished", finished)

    def underway(self):
        return [i for i in self.items if i.state == UNDERWAY]

    def stop(self, item):
        if item.download is not None:
            item.download.cancel()

    def retry(self, item):
        """From the beginning, in its place in the list."""
        profile = self.app.private_profile if item.private else self.app.profile_named(item.profile)
        if profile is None or not item.url:
            return
        self.items.remove(item)
        self._again[item.url] = item.site
        profile.session.download_uri(item.url)
        self.changed()

    def forget(self, item):
        """Out of the list; the file stays where it is."""
        if item in self.items and item.state != UNDERWAY:
            self.items.remove(item)
            self.changed()

    def forget_all(self):
        self.items = self.underway()
        self.changed()

    def forget_private(self):
        self.items = [i for i in self.items if not i.private]
        self.changed()
