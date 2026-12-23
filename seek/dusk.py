"""Dark pages for sites that have none (dusk.js, from Search).

Only while the setting is on and Seek itself is dark. Each page is given the
script as it is committed, before it has anything to show; the script measures
the page, darkens it if it is light, and says what it found. What a site
measured is remembered until Seek quits, so its next page can be darkened from
the first frame. That is never written down: kept, it would be a list of every
site visited. What is kept is where you switched a site against its measure.
"""

import json
from pathlib import Path

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from .web import host_of  # noqa: E402

AGAIN = "window.__seekDusk && window.__seekDusk.again()"
# Google's editors draw the document in a canvas, which the filter leaves as
# it is: only the bars around it would be turned over.
NO_FILTER = {"docs.google.com"}


def site(url):
    """The host a page is darkened by, or "" if it isn't a web page."""
    return host_of(url) if (url or "").startswith(("http://", "https://")) else ""


class Dusk:
    def __init__(self, app):
        self.app = app
        self.seen = {}  # host -> True for dark by itself
        self._script = None
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.refresh())

    @property
    def active(self):
        return bool(self.app.settings["darken_pages"]) and Adw.StyleManager.get_default().get_dark()

    def choice(self, tab):
        """What was chosen for the tab's site by hand, or None."""
        if tab.dusk_choice is not None:
            return tab.dusk_choice  # a private tab's, for this page only
        return self.app.settings["darken_sites"].get(site(tab.url))

    def script(self, tab):
        """What the tab's page is to run, or None for nothing."""
        host = site(tab.url)
        choice = self.choice(tab)
        if not self.active or not host or choice is False:
            return None
        if self._script is None:
            self._script = (Path(__file__).parent / "dusk.js").read_text(encoding="utf-8")
        config = {"on": True, "host": host, "tab": str(id(tab)), "choice": choice, "known": self.seen.get(host),
                  "filter": host not in NO_FILTER, "mode": "colours"}
        # A page just committed may have no root element yet.
        return ("(() => { const go = () => (" + self._script + ")(" + json.dumps(config) + ");"
                "if (document.documentElement) return go();"
                "new MutationObserver((_, o) => { if (document.documentElement) { o.disconnect(); go(); } })"
                ".observe(document, { childList: true }); })()")

    def page_came(self, tab):
        """A new page is in the tab, with nothing drawn yet."""
        tab.darkened, tab.dark_itself, tab.dusk_choice = False, None, None
        script = self.script(tab)
        if script:
            tab.run(script)

    def moved(self, tab):
        """The page went to another address of its own."""
        if tab.darkened:
            tab.run(AGAIN)

    def let_go(self, tab):
        left = {"on": False, "host": site(tab.url), "tab": str(id(tab))}
        tab.run(f"window.__seekDusk && window.__seekDusk.update({json.dumps(left)})")

    def heard(self, msg):
        tab = next((t for t in self._tabs() if str(id(t)) == msg.get("tab")), None)
        host = msg.get("host")
        if tab is None or not host or host != site(tab.url):
            return
        tab.darkened = msg.get("on") is True
        if msg.get("known") is True:
            tab.dark_itself = msg.get("dark") is True
            if not tab.window.profile.private:
                self.seen[host] = tab.dark_itself

    def choose(self, tab, darkened):
        """Switch the tab's site by hand. Kept only if it isn't what the page
        would get anyway, and never for a private window."""
        host = site(tab.url)
        if not host:
            return
        if tab.window.profile.private:
            tab.dusk_choice = darkened
            self._apply(tab)
            return
        sites = dict(self.app.settings["darken_sites"])
        if darkened == (not tab.dark_itself):
            sites.pop(host, None)
        else:
            sites[host] = darkened
        self.app.settings["darken_sites"] = sites
        for t in self._tabs():
            if site(t.url) == host:
                self._apply(t)

    def refresh(self):
        """The setting or the theme changed: every open page follows."""
        for t in self._tabs():
            self._apply(t)

    def _apply(self, tab):
        if tab.view is None or tab.reading:
            return
        script = self.script(tab)
        if script:
            tab.run(script)
        else:
            self.let_go(tab)

    def _tabs(self):
        for w in self.app.windows:
            peek = w.peek_panel.tab
            yield from list(w.tabs) + ([peek] if peek is not None else [])
