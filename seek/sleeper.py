"""What becomes of tabs left alone. A sleeping one gives its page's memory
back and loads again, where it was, when it's shown.

Every half minute, in this order: tabs left for days are closed (off at
first), those left past Settings' minutes sleep, and then the longest left
sleep for as long as the pages together hold too much. One at a time:
together they would ask for the most memory just when there is least."""

import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import memory  # noqa: E402

CHECK_S = 30
LOW_MEMORY_WAIT_S = 5 * 60  # a tab's wait when the system runs short of memory, or the pages pass their limit
RECENT_WAIT_S = 2 * 60  # and when only the pages not used lately hold more than Settings keeps ready
HEARD_WAIT_S = 2 * 60 * 60  # since a page last played: woken, it would start from the beginning
FEW = 4  # of the pages asked for at about the same time, those that load whatever they hold
TOGETHER_S = 60  # what counts as the same time
COMING_MB = 100  # what a page on its way will come to
GONE_S = 3  # for a sleeping tab's process to end, before the rest are weighed
ANSWER_S = 3  # a page that doesn't answer holds up the next for this long


class Sleeper:
    def __init__(self, app):
        self.app = app
        self.busy = False  # going through the tabs
        GLib.timeout_add_seconds(CHECK_S, self._look)
        self._monitor = Gio.MemoryMonitor.dup_default()
        self._monitor.connect("low-memory-warning", self.on_low_memory)

    def _look(self):
        self.close_old()
        self.by_clock()
        self.fit_pages()
        self.fit_recent()
        return True

    @property
    def minutes(self):
        """Settings' wait; 0 is never, and never means never."""
        return self.app.settings["sleep_after_minutes"]

    def idle(self, wait, heard=0):
        """The tabs that may sleep, left alone for `wait` seconds, longest first;
        one that played something, silent for `heard` too."""
        cutoff, silent = time.time() - wait, time.time() - heard
        idle = [t for w in self.app.windows for t in w.all_tabs()
                if t.view is not None and t.last_active <= cutoff and t.heard <= silent and not t.keeps_awake()]
        return sorted(idle, key=lambda t: t.last_active)

    def room(self, asked):
        """Which of the pages waiting to load out of sight may now, given when
        each was asked for, or None. Fifteen links opened at once held 3.2 GB
        until they slept, most of them not looked at yet. Past the first few,
        no more load than would be let stay (fit_recent): they would load
        only to be put to sleep. The few still count once asleep."""
        limit = self.app.settings["pages_recent_mb"]
        if limit <= 0 or self.minutes <= 0:
            return 0
        begun = [t.ahead for w in self.app.windows for t in w.all_tabs() if t.ahead]
        for i, when in enumerate(asked):
            if sum(1 for b in begun if b >= when - TOGETHER_S) < FEW:
                return i
        coming = COMING_MB * (len(self.app.load_queue.running) + 1)
        return 0 if memory.pages_mb() + coming <= limit else None

    # -- when -----------------------------------------------------------------------

    def by_clock(self):
        if self.minutes > 0:
            self._each(self.idle(self.minutes * 60, HEARD_WAIT_S))

    def on_low_memory(self, _monitor, level):
        if self.minutes > 0:
            critical = level >= Gio.MemoryMonitorWarningLevel.CRITICAL
            self._each(self.idle(0 if critical else min(LOW_MEMORY_WAIT_S, self.minutes * 60)))

    def fit_pages(self, wait=LOW_MEMORY_WAIT_S):
        """While the open pages hold more than Settings allows, put the tab
        unused longest to sleep and weigh the rest again (from Search, MIT).
        The clock alone bounds nothing: a morning of heavy pages adds up."""
        percent = self.app.settings["pages_memory_percent"]
        if percent > 0:
            self._until(memory.allowed_mb(percent), lambda: self.idle(wait))

    def fit_recent(self):
        """The pages in front and the last ones used stay ready; the others,
        while the pages hold more than Settings keeps for that, sleep within
        minutes. Looking at one thing with ten open then costs about what one
        thing does. Only pages at rest go this early (Tab.busy), and never the
        last one left: going back and forth between two waits for neither."""
        def idle():
            behind = [t for w in self.app.windows for t in w.all_tabs() if t.view is not None and not w.on_screen(t)]
            last = max(behind, key=lambda t: t.last_active, default=None)
            return [t for t in self.idle(RECENT_WAIT_S, HEARD_WAIT_S) if t is not last and not t.busy()]

        limit = self.app.settings["pages_recent_mb"]
        if limit > 0:
            self._until(limit, idle, early=True)

    # -- how ------------------------------------------------------------------------

    def _each(self, tabs):
        self._run(lambda: tabs.pop(0) if tabs else None)

    def _until(self, limit, idle, early=False):
        """The first of idle() sleeps, again and again, until the pages hold
        no more than `limit` MB."""
        tried = set()  # each is asked once: what stays awake may be over by itself

        def following():
            tab = next((t for t in idle() if t not in tried), None)
            if tab is None or memory.pages_mb() <= limit:
                return None
            tried.add(tab)
            return tab

        if self.minutes > 0:
            self._run(following, GONE_S, early)

    def _run(self, following, pause=0, early=False):
        """Put the tabs following() gives to sleep, each once the one before
        has, until it gives None."""
        if self.busy:
            return
        self.busy, some = True, False

        def step():
            nonlocal some
            tab = following()
            if tab is None:
                self.busy = False
                if some:
                    memory.trim_if_grown()
                return False
            some, went_on = True, False

            def go_on():
                nonlocal went_on
                if not went_on:
                    went_on = True
                    if pause:
                        GLib.timeout_add_seconds(pause, step)
                    else:
                        step()
                return False

            if tab.alive and tab.view is not None and not tab.keeps_awake():
                GLib.timeout_add_seconds(ANSWER_S, go_on)
                tab.sleep(if_idle=True, done=go_on, early=early)
            else:
                go_on()
            return False

        step()

    # -- and much later ---------------------------------------------------------------

    def close_old(self):
        """Close the tabs left alone for as long as Settings says (off at
        first) and keep their addresses (archive.py). One that's awake is put
        to sleep first and closes the next time round: that way whatever
        keeps a tab awake, such as words typed in it, also keeps it open."""
        wait = self.app.settings["close_after_hours"] * 3600
        if wait <= 0:
            return
        cutoff = time.time() - wait
        for w in self.app.main_windows():
            old = set()
            for t in w.tabs:
                # A split closes whole or not at all.
                if any(w.on_screen(x) or x.pinned or x.kept_awake or x.last_active > cutoff or (x.view is not None and x.keeps_awake())
                       for x in t.both):
                    continue
                awake = [x for x in t.both if x.view is not None]
                for x in awake:
                    x.sleep(if_idle=True)
                if not awake:
                    old.update(t.both)
            for t in [t for t in w.tabs if t in old]:
                if t.url.startswith(("http://", "https://", "file://")):
                    self.app.archive.add(t.url, t.title)
                w.close_tab(t, really=True, remember=False)
            if old:
                w.toast(f"{len(old)} old tab{'s' if len(old) > 1 else ''} closed",
                        ("See Them", lambda w=w: w.open_page("closed")))
