"""The first run: what Seek is, bringing things over, how it looks, and
opening links from other apps. Any of it can be skipped, and all of it is in
Settings too."""

from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk  # noqa: E402

from . import motion, plate  # noqa: E402
from .import_page import ImportPanel  # noqa: E402
from .settings_page import SECTIONS  # noqa: E402

LOGO = Path(__file__).resolve().parent.parent / "data/icons/hicolor/scalable/apps/io.github.seek.Browser.svg"
KEYS = (("Go anywhere, or search", "Ctrl L"), ("New tab", "Ctrl T"), ("Find an open tab", "Ctrl K"),
        ("Fold the tabs away", "Ctrl S"), ("Every shortcut", "Ctrl ?"))


def _setting(title):
    return next(r for _n, _i, groups in SECTIONS for _g, rows in groups for r in rows if r.title == title)


class WelcomePage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        self.settings = self.app.settings
        self.live = []
        self.at = 0
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
                               transition_duration=0 if motion.reduced() else 260)
        self.steps = (self._what(), self._bring(), self._look(), self._links())
        for i, step in enumerate(self.steps):
            step.set_valign(Gtk.Align.CENTER)
            self.stack.add_named(self.column(step, 520), str(i))
        self.append(self.stack)
        foot = Gtk.CenterBox()
        foot.add_css_class("welcome-foot")
        self.back = plate.pill("Back", lambda: self.go(self.at - 1))
        self.dots = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for _step in self.steps:
            dot = Gtk.Box(valign=Gtk.Align.CENTER)
            dot.add_css_class("dot")
            self.dots.append(dot)
        self.next = plate.pill("Continue", lambda: self.go(self.at + 1), main=True)
        ends = Gtk.Box(spacing=8)
        self.skip = plate.pill("Skip", self.finish)
        ends.append(self.skip)
        ends.append(self.next)
        foot.set_start_widget(self.back)
        foot.set_center_widget(self.dots)
        foot.set_end_widget(ends)
        self.append(Adw.Clamp(maximum_size=520, child=foot))
        self.go(0)
        self.refresh()

    def go(self, i):
        if i >= len(self.steps):
            self.finish()
            return
        self.at = max(0, i)
        self.stack.set_visible_child_name(str(self.at))
        self.back.set_sensitive(self.at > 0)
        last = self.at == len(self.steps) - 1
        self.next.set_label("Start Browsing" if last else "Continue")
        self.next.add_css_class("main")
        self.skip.set_visible(not last)
        if self.steps[self.at] is self.panel.get_parent() and self.panel.profiles and not self.panel.brought():
            # One button in front: going on brings nothing over, and says so.
            self.next.set_label("Not Now")
            self.next.remove_css_class("main")
            self.skip.set_visible(False)
        dot = self.dots.get_first_child()
        for n in range(len(self.steps)):
            (dot.add_css_class if n == self.at else dot.remove_css_class)("on")
            dot = dot.get_next_sibling()

    def finish(self):
        w, tab = self.window, self.tab
        w.close_tab(tab, really=True)
        if w.tabs and w.active is not None:
            return
        w.field.open("new")

    def refresh(self):
        for row, line, control in self.live:
            line.detail.set_label(row.detail(self) if callable(row.detail) else row.detail)

    def _step(self, title, text):
        box = plate.vbox("plate-column", 18)
        words = plate.vbox(spacing=6)
        words.append(plate.label(title, "plate-heading"))
        words.append(plate.label(text, "welcome-text", wrap=True))
        box.append(words)
        return box

    def _rows(self, box, *titles):
        card = plate.vbox("plate-card")
        for t in titles:
            row = _setting(t)
            control = row.control(self)
            line = plate.line(row.title, " ", (control,))
            self.live.append((row, line, control))
            card.append(line)
        box.append(card)

    def _what(self):
        box = self._step("Seek", "A small, quiet browser. Your tabs are in a column at the side, ads and trackers are "
                         "blocked with the lists Brave uses, and your history stays on this computer.\n\nTo search or go to a site, type in the bar at the top, or press Ctrl+L.")
        logo = Gtk.Image(gicon=Gio.FileIcon.new(Gio.File.new_for_path(str(LOGO))), pixel_size=88, halign=Gtk.Align.START)
        box.prepend(logo)
        return box

    def _bring(self):
        box = self._step("Bring things over", "Your bookmarks, history and passwords, from the browser you use now.")
        self.panel = ImportPanel(self)
        self.panel.when_brought = lambda: self.go(self.at)
        box.append(self.panel)
        return box

    def _look(self):
        box = self._step("How it looks", "All of this is in Settings, whenever you change your mind.")
        self._rows(box, "Theme", "Tab position")
        return box

    def _links(self):
        box = self._step("Links from other apps", "And a few keys worth knowing.")
        self._rows(box, "Default browser")
        from .shortcuts import caps
        card = plate.vbox("plate-card")
        for what, keys in KEYS:
            row = Gtk.Box(spacing=12)
            row.add_css_class("plate-line")
            row.add_css_class("shortcuts")
            row.append(plate.label(what, "plate-title", hexpand=True))
            row.append(caps(keys))
            card.append(row)
        box.append(card)
        return box
