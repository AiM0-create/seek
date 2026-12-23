"""Seek: a small, quiet web browser for Linux.

A window, a column of tabs and the page. One field takes addresses and
searches. Everything else is a key away and otherwise out of sight.

Built on WebKitGTK -- the engine GNOME Web uses, and the Linux sibling of the
one inside Safari -- so there is no second copy of Chromium to carry around.
This module is the application: windows, the session, the floating video,
downloads and clearing what sites keep.
"""

import json
import os
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, WebKit  # noqa: E402

from . import covers, dusk, early, memory, news, passwords, session, storage  # noqa: E402
from .archive import Archive  # noqa: E402
from .bookmarks import Bookmarks  # noqa: E402
from .downloads import Downloads  # noqa: E402
from .history import History  # noqa: E402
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
        self._had_main = False  # an ordinary window has opened: the session is ours to write
        self._web_settings = None

    @property
    def web_settings(self):
        """The settings every view shares, made with the first view: making
        them starts WebKit's display side (~0.1 s on Wayland), which a window
        need not wait for to be shown."""
        if self._web_settings is None:
            self._web_settings = web_settings(self.settings["smooth_scrolling"])
        return self._web_settings

    # -- startup --------------------------------------------------------------

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name("Seek")
        early.start()  # done already when started as `python3 -m seek`
        display = Gdk.Display.get_default()
        self.settings = storage.Settings()
        covers.start()
        self.apply_theme()  # each window adds .dark itself
        self.history = History()
        self.downloads = Downloads(self)
        self.bookmarks = Bookmarks()
        self.archive = Archive()
        self.hidden = storage.read_json(storage.HIDDEN_FILE, {})
        self.shield = Shield(self.settings)
        self.shield.on_status = lambda _t: None
        self.content = Content(self)
        self.dusk = dusk.Dusk(self)
        self.passwords = passwords.Passwords(self)
        self.content.apply_hidden(self.hidden)
        self.shield.start()
        self.profile = Profile(self)  # its network session comes when first used

        css = Gtk.CssProvider()
        css.load_from_path(str(STYLE))
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._css = css
        GLib.timeout_add_seconds(SLEEP_CHECK_S, self._look_over_tabs)
        self._memory_monitor = Gio.MemoryMonitor.dup_default()
        self._memory_monitor.connect("low-memory-warning", self._on_low_memory)

    def apply_theme(self):
        S = Adw.ColorScheme
        Adw.StyleManager.get_default().set_color_scheme(
            {"light": S.FORCE_LIGHT, "dark": S.FORCE_DARK}.get(self.settings["theme"], S.DEFAULT))

    def apply_cookies(self):
        for profile in (self.profile, self.private_profile):
            if profile is not None:
                profile.apply_cookies()

    def _tell_news(self):
        mains = self.main_windows()
        if mains and news.due(self.settings):
            news.show(mains[-1])
        return False

    def do_activate(self):
        mains = self.main_windows()
        if mains:
            mains[-1].present()
            return
        if not self._restore():
            w = self.new_window()
            if self.settings.first_run and not os.environ.get("SEEK_NO_WELCOME"):
                w.open_page("welcome")
            else:
                w.field.open("new")
        GLib.timeout_add(1500, self._tell_news)

    def do_open(self, files, n, hint):
        for f in files:
            url = f.get_uri()
            if self.settings["little_window"] and url.startswith(("http://", "https://")):
                from .little import LittleWindow
                self._add_window(lambda: LittleWindow(self, url)).present()
            else:
                w = self.main_window()
                w.open_tab(url, select=True)
                w.present()

    def main_windows(self, private=False):
        return [w for w in self.windows if not w.little and w.profile.private == private]

    def main_window(self, profile=None):
        """The window for something kept or opened from a little one: the
        last ordinary one, last time's, or a new one."""
        private = profile is not None and profile.private
        if not self.main_windows(private) and (private or not self._restore()):
            self._window(private)
        return self.main_windows(private)[-1]

    def empty_window(self, private=False):
        """A window not shown yet, for a tab from another one."""
        return self._window(private)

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
            self._had_main = True
        return self._add_window(lambda: BrowserWindow(self, profile))

    def _add_window(self, make):
        if not self.windows:
            early.ready()
            GLib.timeout_add_seconds(3, lambda: (early.shown(), False)[1])
        w = make()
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
                               state=td["state"], home=td["home"], lazy=True, refresh=False, left=td["left"])
                opened = list(w.tabs)
                for a, b, ratio in wd["splits"]:
                    if not (opened[a].pinned or opened[b].pinned):
                        w.join(opened[a], opened[b], ratio, select=False)
                front = opened[min(wd["active"], len(opened) - 1)]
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
        if not self._had_main:
            return False  # only links from other apps so far: last time's session stands
        windows = []
        for w in self.main_windows():
            if not w.tabs:
                continue
            # A page in full screen folds the column only for as long as it lasts.
            before = w._fold_before_page_fullscreen
            windows.append(session.window_record(
                [t.session_record() for t in w.tabs],
                w.tabs.index(w.active) if w.active in w.tabs else 0,
                w.folded if before is None else before,
                w.get_default_size(),
                [(w.tabs.index(t), w.tabs.index(t.pair.tabs[1]), round(t.pair.ratio, 4))
                 for t in w.tabs if t.pair is not None and t is t.pair.tabs[0]],
            ))
        if windows or self._quitting:
            storage.write_json(storage.SESSION_FILE, session.session_record(windows))
        return False

    def window_closing(self, w):
        # The last ordinary window closing is quitting: keep its tabs for next time.
        normal = self.main_windows()
        if normal == [w]:
            self._quitting = True
            self.save_session()
        if self.floating_tab is not None and self.floating_tab.window is w:
            self.unfloat(bring_back=False)
        if w in self.windows:
            self.windows.remove(w)
        if w.profile.private and not any(x.profile.private for x in self.windows):
            self.private_profile = None  # everything private goes with it
            self.downloads.forget_private()
        if not self._quitting and not w.profile.private and not w.little:
            self.save_session()
        if not self.windows:
            # Unless a window has opened since (a link handed over just now).
            GLib.idle_add(lambda: (not self.windows and self.quit(), False)[1])

    def quit_all(self):
        self._quitting = True
        self.save_session()
        self.unfloat(bring_back=False)
        self.quit()

    # -- tabs left alone ----------------------------------------------------------------

    def _look_over_tabs(self):
        self._close_old()
        self._sleep_tabs()
        return True

    def _close_old(self):
        """Close the tabs left alone for as long as Settings says (off at
        first) and keep their addresses (archive.py). One that's awake is put
        to sleep first and closes the next time round: that way whatever
        keeps a tab awake, such as words typed in it, also keeps it open."""
        wait = self.settings["close_after_hours"] * 3600
        if wait <= 0:
            return
        cutoff = time.time() - wait
        for w in self.main_windows():
            old = set()
            for t in w.tabs:
                item = t.pair.tabs if t.pair is not None else (t,)  # a split closes whole or not at all
                if any(w.on_screen(x) or x.pinned or x.last_active > cutoff or (x.view is not None and x.keeps_awake())
                       for x in item):
                    continue
                awake = [x for x in item if x.view is not None]
                for x in awake:
                    x.sleep(if_idle=True)
                if not awake:
                    old.update(item)
            for t in [t for t in w.tabs if t in old]:
                if t.url.startswith(("http://", "https://", "file://")):
                    self.archive.add(t.url, t.title)
                w.close_tab(t, really=True, remember=False)
            if old:
                w.toast(f"{len(old)} old tab{'s' if len(old) > 1 else ''} closed · seek://closed")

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

    def every_tab(self):
        for w in self.windows:
            peek = w.peek_panel.tab
            yield from list(w.tabs) + ([peek] if peek is not None else [])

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
        elif msg.get("type") == "dusk":
            self.dusk.heard(msg)
        elif msg.get("type") == "forms":
            self.passwords.heard(msg)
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

    def _toast(self, text):
        w = self._front_window()
        if w:
            w.toast(text)

    # -- clearing ------------------------------------------------------------------------

    def clear_history(self):
        self.history.clear()
        self.dusk.seen.clear()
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
