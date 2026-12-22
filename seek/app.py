"""Seek: a small, quiet web browser for Linux.

A window, a column of tabs and the page. One field takes addresses and
searches. Everything else is a key away and otherwise out of sight.

Built on WebKitGTK -- the engine GNOME Web uses, and the Linux sibling of the
one inside Safari -- so there is no second copy of Chromium to carry around.
This module is the application: windows, the session, the floating video,
downloads and clearing what sites keep.
"""

import json
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from . import early, memory, session, storage  # noqa: E402
from .loadqueue import LoadQueue, turns  # noqa: E402
from .shield import Shield  # noqa: E402
from .web import Content, Profile, host_of, web_settings  # noqa: E402
from .window import BrowserWindow  # noqa: E402

HERE = Path(__file__).resolve().parent
STYLE = HERE / "style.css"
SAVE_DELAY_MS = 1500
SLEEP_CHECK_S = 60
LOW_MEMORY_WAIT_S = 5 * 60  # a tab's wait when the system runs short of memory
SLEEP_ANSWER_S = 3  # a page that doesn't answer holds up the next for this long
FLOAT_SIZE = (480, 270)
FLOAT_NOTE = "Playing in a floating window · Ctrl+Shift+P to bring it back"


class SeekApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.seek.Browser", flags=Gio.ApplicationFlags.HANDLES_OPEN)
        # Seek ships no GResources. Left set, GTK would add the resource path
        # to the icon theme at startup, throwing away the theme early.py has
        # loaded and loading it again in front of the first frame.
        self.set_resource_base_path(None)
        self.windows = []
        self.load_queue = LoadQueue(turns(), lambda s, fn: GLib.timeout_add_seconds(s, lambda: (fn(), False)[1]))
        self._sleeping = False  # going through the tabs, one at a time
        self.float_window = None
        self.floating_tab = None
        self.picking = None
        self.profile = None
        self.private_profile = None
        self._save_timer = None
        self._quitting = False
        self._restoring = False
        self._web_settings = None

    @property
    def web_settings(self):
        """The settings every view shares, made with the first view: making
        them starts WebKit's display side (~0.1 s on Wayland), which a window
        need not wait for to be shown."""
        if self._web_settings is None:
            self._web_settings = web_settings()
        return self._web_settings

    # -- startup --------------------------------------------------------------

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name("Seek")
        early.start()  # done already when started as `python3 -m seek`
        display = Gdk.Display.get_default()
        # Follows GNOME's light/dark setting; each window adds .dark itself.
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.DEFAULT)
        self.settings = storage.Settings()
        self.history = storage.History()
        self.hidden = storage.read_json(storage.HIDDEN_FILE, {})
        self.shield = Shield(self.settings)
        self.shield.on_status = lambda _t: None
        self.content = Content(self)
        self.content.apply_hidden(self.hidden)
        self.shield.start()
        self.profile = Profile(self)  # its network session comes when first used

        css = Gtk.CssProvider()
        css.load_from_path(str(STYLE))
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._css = css
        GLib.timeout_add_seconds(SLEEP_CHECK_S, self._sleep_tabs)
        self._memory_monitor = Gio.MemoryMonitor.dup_default()
        self._memory_monitor.connect("low-memory-warning", self._on_low_memory)

    def do_activate(self):
        if self.windows:
            self.windows[-1].present()
            return
        if not self._restore():
            w = self.new_window()
            w.field.open("new")

    def do_open(self, files, n, hint):
        if not self.windows and not self._restore():
            self.new_window()
        w = self.windows[-1]
        for f in files:
            w.open_tab(f.get_uri(), select=True)
        w.present()

    def new_window(self, private=False):
        w = self._window(private)
        w.present()
        if private:
            w.field.open("new")
        return w

    def _window(self, private=False):
        if private:
            if self.private_profile is None:
                self.private_profile = Profile(self, private=True)
            profile = self.private_profile
        else:
            profile = self.profile
            self._quitting = False  # an ordinary window again: keep saving
        if not self.windows:
            early.ready()
            GLib.timeout_add_seconds(3, lambda: (early.shown(), False)[1])
        w = BrowserWindow(self, profile)
        w.connect("notify::is-active", self._on_window_active)
        self.windows.append(w)
        return w

    def _front_window(self):
        return next((x for x in self.windows if x.is_active()), self.windows[-1] if self.windows else None)

    # -- session ---------------------------------------------------------------

    def _restore(self):
        if not self.settings["restore_session"]:
            return False
        windows = session.parse_session(storage.read_json(storage.SESSION_FILE, None))
        if not windows:
            return False
        self._restoring = True
        try:
            for wd in windows:
                if not wd["tabs"]:
                    continue  # nothing to open: no window, no IndexError below
                # Sized, folded and filled before it's shown: the first frame
                # is the window as it was left.
                w = self._window()
                w.set_default_size(*wd["size"])
                if wd["folded"]:
                    w.fold(True)
                # The column is filled once, after the last tab: refreshed
                # per tab, a big session cost the square of its size.
                for td in wd["tabs"]:
                    w.open_tab(td["url"], select=False, pinned=td["pinned"], title=td["title"],
                               state=td["state"], home=td["home"], lazy=True, refresh=False)
                front = w.tabs[min(wd["active"], len(w.tabs) - 1)]
                w.active = front  # so the column puts the highlight on it at once
                w.refresh_rows()
                w.select(front)
                w.present()
        finally:
            self._restoring = False
        return bool(self.windows)

    def save_soon(self):
        if self._save_timer is None and not self._quitting and not self._restoring:
            self._save_timer = GLib.timeout_add(SAVE_DELAY_MS, self.save_session)

    def save_session(self):
        if self._save_timer is not None:
            GLib.source_remove(self._save_timer)
        self._save_timer = None
        windows = []
        for w in self.windows:
            if w.profile.private or not w.tabs:
                continue
            # A page in full screen folds the column only for as long as it lasts.
            before = w._fold_before_page_fullscreen
            windows.append(session.window_record(
                [t.session_record() for t in w.tabs],
                w.tabs.index(w.active) if w.active in w.tabs else 0,
                w.folded if before is None else before,
                w.get_default_size(),
            ))
        if windows or self._quitting:
            storage.write_json(storage.SESSION_FILE, session.session_record(windows))
        return False

    def window_closing(self, w):
        # The last ordinary window closing is quitting: keep its tabs for next time.
        normal = [x for x in self.windows if not x.profile.private]
        if not w.profile.private and normal == [w]:
            self._quitting = True
            self.save_session()
        if self.floating_tab is not None and self.floating_tab.window is w:
            self.unfloat(bring_back=False)
        if w in self.windows:
            self.windows.remove(w)
        if w.profile.private and not any(x.profile.private for x in self.windows):
            self.private_profile = None  # everything private goes with it
        if not self._quitting and not w.profile.private:
            self.save_session()
        if not self.windows:
            # Unless a window has opened since (a link handed over just now).
            GLib.idle_add(lambda: (not self.windows and self.quit(), False)[1])

    def quit_all(self):
        self._quitting = True
        self.save_session()
        self.unfloat(bring_back=False)
        self.quit()

    # -- sleeping ----------------------------------------------------------------

    def _sleep_tabs(self, wait=None):
        """Put to sleep the tabs left alone for `wait` seconds (or as long as
        Settings says), the longest left first and one at a time: together,
        they would ask for the most memory just when there is least."""
        if wait is None:
            wait = self.settings["sleep_after_minutes"] * 60
            if wait <= 0:
                return True  # never
        if self._sleeping:
            return True
        cutoff = time.time() - wait
        idle = [t for w in self.windows for t in w.tabs
                if t.view is not None and t.last_active <= cutoff and not t.keeps_awake()]
        idle.sort(key=lambda t: t.last_active)
        if idle:
            self._sleeping = True
            self._sleep_next(idle)
        return True

    def _sleep_next(self, idle):
        if not idle:
            self._sleeping = False
            memory.trim_if_grown()
            return
        tab = idle.pop(0)
        went_on = False

        def go_on():
            nonlocal went_on
            if not went_on:
                went_on = True
                self._sleep_next(idle)
            return False

        if tab.alive and tab.view is not None and not tab.keeps_awake():
            GLib.timeout_add_seconds(SLEEP_ANSWER_S, go_on)
            tab.sleep(if_idle=True, done=go_on)
        else:
            go_on()

    def _on_low_memory(self, _monitor, level):
        if self.settings["sleep_after_minutes"] <= 0:
            return  # never means never
        critical = level >= Gio.MemoryMonitorWarningLevel.CRITICAL
        self._sleep_tabs(0 if critical else min(LOW_MEMORY_WAIT_S, self.settings["sleep_after_minutes"] * 60))

    def _on_window_active(self, window, _pspec):
        if not window.is_active():
            memory.trim_if_grown()

    # -- page script messages ------------------------------------------------------

    def on_script_message(self, ucm, value):
        try:
            msg = json.loads(value.to_string())
        except (ValueError, TypeError, AttributeError, GLib.Error):
            return
        if not isinstance(msg, dict):
            return
        if msg.get("type") == "hide":
            host = (msg.get("host") or "").removeprefix("www.")
            sel = msg.get("selector")
            if host and sel:
                lst = self.hidden.setdefault(host, [])
                if sel not in lst:
                    lst.append(sel)
                storage.write_json(storage.HIDDEN_FILE, self.hidden)
                self.content.apply_hidden(self.hidden)
        elif msg.get("type") == "picker-done":
            self.picking = None

    def unhide(self, host, selector=None):
        """Bring back what was hidden on `host`: one selector, or all of them.
        Open pages show it again at once, without a reload."""
        selectors = self.hidden.get(host, [])
        gone = [s for s in selectors if selector is None or s == selector]
        if not gone:
            return
        left = [s for s in selectors if s not in gone]
        if left:
            self.hidden[host] = left
        else:
            self.hidden.pop(host, None)
        storage.write_json(storage.HIDDEN_FILE, self.hidden)
        self.content.apply_hidden(self.hidden)
        script = ";".join(f"__seek.unhide({json.dumps(s)})" for s in gone)
        for t in self.tabs_on(host):
            t.run(script)

    def tabs_on(self, host):
        """Every open tab with a page on `host` or under it, Peeks included."""
        for w in self.windows:
            peek = w.peek_panel.tab
            for t in list(w.tabs) + ([peek] if peek is not None else []):
                h = host_of(t.url)
                if t.view is not None and host and (h == host or h.endswith("." + host)):
                    yield t

    # -- floating video ---------------------------------------------------------------

    def toggle_float(self, tab=None):
        if self.floating_tab:
            self.unfloat()
            return
        w = tab.window if tab is not None else self._front_window()
        tab = tab or (w and w.active)
        if not tab or not tab.view:
            return

        def done(val):
            if val is None or not val.to_boolean():
                w.toast("No video on this page")
                return
            if tab.view is not None and self.floating_tab is None and tab in w.tabs:
                self._float(tab)

        tab.run("__seek.float(true)", done)

    def _float(self, tab):
        """GTK 4 has no keep-above: the video gets a small plain window of its
        own (GNOME's Always on Top keeps it over everything else)."""
        if self.floating_tab is not None:
            self.unfloat(bring_back=False)  # one floating video at a time
        view = tab.view
        tab.floating = True
        self.floating_tab = tab
        tab.page.remove(view)
        tab._show_placeholder(FLOAT_NOTE)
        fw = Gtk.Window(title=tab.display_title)
        fw.set_default_size(*FLOAT_SIZE)
        fw.add_css_class("float")
        fw.set_child(view)
        fw.connect("close-request", lambda *_: (self.unfloat(), True)[1])
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_float_key)
        fw.add_controller(keys)
        self.float_window = fw
        fw.present()

    def _on_float_key(self, _ctrl, keyval, _code, state):
        mods = state & Gtk.accelerator_get_default_mod_mask()
        M = Gdk.ModifierType
        if keyval == Gdk.KEY_Escape and not mods:
            self.unfloat()
            return True
        if Gdk.keyval_to_lower(keyval) == Gdk.KEY_p and mods == M.CONTROL_MASK | M.SHIFT_MASK:
            self.unfloat()
            return True
        return False

    def unfloat(self, bring_back=True):
        tab, fw = self.floating_tab, self.float_window
        if not tab:
            return
        self.floating_tab = self.float_window = None
        view = tab.view
        if fw is not None:
            fw.set_child(None)
            fw.destroy()
        tab.floating = False
        if view is not None:
            if tab.placeholder:
                tab.placeholder.set_visible(False)
            tab.page.append(view)
            tab.run("__seek.float(false)")
        if bring_back and tab.window in self.windows and tab in tab.window.tabs:
            tab.window.select(tab)
            tab.window.present()

    # -- downloads -------------------------------------------------------------------

    def on_download(self, _session, download):
        where = {}

        def destination(dl, suggested):
            folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(Path.home() / "Downloads")
            Path(folder).mkdir(parents=True, exist_ok=True)
            path = storage.download_path(folder, suggested)
            dl.set_destination(str(path))
            where["path"] = path
            self._toast(f"Downloading {path.name}…")
            return True

        def failed(_dl, err):
            where["failed"] = True
            if not err.matches(WebKit.download_error_quark(), WebKit.DownloadError.CANCELLED_BY_USER):
                self._toast(f"Download failed: {err.message}")

        def finished(_dl):
            if not where.get("failed") and "path" in where:
                self._toast(f"Downloaded {where['path'].name} to {where['path'].parent.name}")

        download.connect("decide-destination", destination)
        download.connect("failed", failed)
        download.connect("finished", finished)

    def _toast(self, text):
        w = self._front_window()
        if w:
            w.toast(text)

    # -- clearing ------------------------------------------------------------------------

    def clear_history(self):
        self.history.clear()
        self._toast("History cleared")

    def clear_site_data(self):
        w = self._front_window()
        d = Adw.AlertDialog.new("Clear all cookies and site data?",
                                "You'll be signed out of every site. This can't be undone.")
        d.add_response("cancel", "Cancel")
        d.add_response("clear", "Clear")
        d.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("cancel")
        d.set_close_response("cancel")

        def cleared(manager, res):
            try:
                manager.clear_finish(res)
            except GLib.Error as e:
                self._toast(f"Couldn't clear site data: {e.message}")
                return
            self._toast("Cookies and site data cleared")

        def answered(dialog, res):
            if dialog.choose_finish(res) == "clear":
                self.profile.session.get_website_data_manager().clear(
                    WebKit.WebsiteDataTypes.ALL, 0, None, cleared)

        d.choose(w, None, answered)


def main():
    import sys
    app = SeekApp()
    return app.run(sys.argv)
