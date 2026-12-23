"""What was downloaded and what is on its way. The page showing it is in
pages.py; no widgets here.

WebKitGTK can stop a download but not pause one, so there is no pause: a
stopped or failed one can be started again from the beginning."""

import time
from pathlib import Path

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import GLib, WebKit  # noqa: E402

from . import storage  # noqa: E402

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


class Item:
    def __init__(self, url, name="", path="", state=UNDERWAY, size=0, when=None, private=False, profile=""):
        self.url, self.name, self.path = url, name, path
        self.state, self.size, self.when = state, size, when or time.time()
        self.private = private  # never written down
        self.profile = profile  # whose sign-ins it was fetched with (spaces.py)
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
        return {k: getattr(self, k) for k in ("url", "name", "path", "state", "size", "when", "profile")}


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
                        profile=r["profile"] if isinstance(r.get("profile"), str) else ""))
    return out[:KEEP]


class Downloads:
    def __init__(self, app, path=FILE):
        self.app = app
        self.path = path
        self.items = parse(storage.read_json(path, []))  # latest first
        self.watchers = []  # called after any change

    def changed(self, save=True):
        if save:
            storage.write_json(self.path, [i.record() for i in self.items if not i.private][:KEEP])
        for fn in list(self.watchers):
            fn()

    def folder(self):
        chosen = self.app.settings["downloads_folder"]
        if chosen and Path(chosen).is_dir():
            return Path(chosen)
        return Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or Path.home() / "Downloads")

    def start(self, download, profile):
        """A download WebKit has just begun."""
        request = download.get_request()
        item = Item(request.get_uri() if request else "", private=profile.private, profile=profile.key)
        item.download = download

        def destination(dl, suggested):
            folder = self.folder()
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
            response = dl.get_response()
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
                self.app._toast(f"Download failed: {err.message}")

        def finished(_dl):
            if item.state == UNDERWAY:
                item.state = DONE
                if item.path:
                    try:
                        item.size = Path(item.path).stat().st_size
                    except OSError:
                        pass
                    self.app._toast(f"Downloaded {item.name} to {Path(item.path).parent.name}")
            item.download = None
            self.changed()

        download.connect("decide-destination", destination)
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
