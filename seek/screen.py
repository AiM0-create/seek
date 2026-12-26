"""Keeps the screen from dimming while a video plays with sound. WebKit asks
for this itself, but from inside its sandbox, where the desktop refuses it."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from .timer import Timer  # noqa: E402

FIRST_MS = 2000    # after a sound begins: its video has a size by then
AGAIN_MS = 20000   # while one plays; shorter than any screen's patience


class Screen:
    def __init__(self, app):
        self.app = app
        self.held = 0  # what the desktop gave for it
        self._timer = Timer()

    def heard(self, tab):
        """A page began or stopped making a sound."""
        if tab.view is not None and tab.view.is_playing_audio():
            self._timer.start(FIRST_MS, self.look)
        elif self.held:
            self._timer.start(FIRST_MS, self.look)  # between two videos it's no more than a moment

    def look(self):
        playing = [t for t in self.app.every_tab() if t.view is not None and t.view.is_playing_audio()
                   and (t.floating or t.window.on_screen(t) and not t.window.is_suspended())]
        if not playing:
            self._let_go()
            return
        self._timer.start(AGAIN_MS, self.look)
        left, films = [len(playing)], []

        def said(val):
            left[0] -= 1
            if val is not None and val.to_boolean():
                films.append(1)
            if not left[0]:
                self._hold() if films else self._let_go()

        for t in playing:
            t.run("__seek.film()", said)

    def _hold(self):
        if not self.held:
            self.held = self.app.inhibit(None, Gtk.ApplicationInhibitFlags.IDLE, "A video is playing")

    def _let_go(self):
        if self.held:
            self.app.uninhibit(self.held)
            self.held = 0
