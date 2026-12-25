"""seek://memory: what each tab holds, the heaviest first. A bar of shares over
a list with a figure at each row's end, after 21st.dev's Dashboard (storage)."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk  # noqa: E402

from . import memory, plate, weigh  # noqa: E402
from .timer import Timer  # noqa: E402

AGAIN_MS = 3000
SHADES = (1, 0.72, 0.5, 0.34, 0.22)  # of the ink, the heaviest darkest; the rest like the last


class Shares(Gtk.Widget):
    """A bar in parts."""

    __gtype_name__ = "SeekShares"

    def __init__(self):
        super().__init__(height_request=8)
        self.add_css_class("memory-shares")
        self.parts = []

    def show(self, parts):
        self.parts = parts
        self.queue_draw()

    def do_snapshot(self, snapshot):
        w, h, total = self.get_width(), self.get_height(), sum(self.parts)
        if not total:
            return
        round_ = Gsk.RoundedRect()
        round_.init_from_rect(Graphene.Rect().init(0, 0, w, h), h / 2)
        snapshot.push_rounded_clip(round_)
        x, ink = 0, self.get_color()
        for i, part in enumerate(self.parts):
            wide = part / total * w
            c = Gdk.RGBA(ink.red, ink.green, ink.blue, SHADES[min(i, len(SHADES) - 1)])
            snapshot.append_color(c, Graphene.Rect().init(x, 0, max(0.5, wide - 1.5), h))
            x += wide
        snapshot.pop()


class MemoryPage(plate.Listed):
    def __init__(self, tab):
        self._timer = Timer()
        self._rows, self._shown, self._asking = {}, None, False
        super().__init__(tab, "Tab Memory", "Find a tab")
        self.bar, self.sums = Shares(), plate.label("", "plate-detail", wrap=True)
        top = plate.vbox(spacing=8)
        top.append(self.bar)
        top.append(self.sums)
        self.body.insert_child_after(top, self.body.get_first_child())
        self._pointer = Gtk.EventControllerMotion()
        self.groups.add_controller(self._pointer)
        self.connect("unmap", lambda *_: self._timer.stop())

    def gone(self):
        self._timer.stop()
        super().gone()

    # -- weighing ------------------------------------------------------------------

    def fill(self):
        if self._asking:
            return
        self._asking = True
        self._timer.stop()
        weigh.ask([t for w in self.app.windows for t in w.all_tabs()], self._weighed)

    def _weighed(self, got):
        self._asking = False
        if not self.get_mapped():
            return
        each = {}  # a process, and the tabs in it
        for tab, (process, mb) in got.items():
            if tab.alive and tab.view is not None:
                each.setdefault(process, (mb, []))[1].append(tab)
        found = sorted(each.values(), key=lambda x: -x[0])
        self.bar.show([mb for mb, _t in found])
        tabs = [t for w in self.app.windows for t in w.all_tabs() if t.view is None and t.native is None]
        asleep = f" · {len(tabs)} tab{'' if len(tabs) == 1 else 's'} asleep, using none" if tabs else ""
        self.sums.set_label(f"Pages {weigh.text(sum(mb for mb, _t in found))} · Seek itself {weigh.text(memory.own_mb())}{asleep}")
        shown = (tuple(self.words()), frozenset((t, t.url, t.display_title, t.window.on_screen(t)) for t in got))
        moved = [t for _mb, inside in found for t in inside if t in self._rows] != list(self._rows)
        # Rows don't move under the pointer: with it there, only the figures change.
        if shown != self._shown or moved and not self._pointer.contains_pointer():
            self._shown = shown
            self.refill(lambda: self._list(found))
        for mb, inside in found:
            for i, t in enumerate(inside):
                if t in self._rows:
                    self._rows[t].set_label(weigh.text(mb) if i == 0 else "shared")
        self._timer.start(AGAIN_MS, self.fill)

    # -- the list ------------------------------------------------------------------

    def _list(self, found):
        self._rows, words, card = {}, self.words(), None
        for _mb, inside in found:
            for t in inside:
                hidden = t.profile.private and not self.tab.profile.private
                title, url = ("A private tab", "") if hidden else (t.display_title, t.url)
                if not all(w in f"{title} {url}".lower() for w in words):
                    continue
                card = card or self.group("Heaviest first")
                card.append(self._row(t, title, url))
        if card is None:
            self.nothing("Nothing matches" if words else "No page is open" if weigh.there() else
                         "The part that weighs pages isn't built. Run install.sh again, then restart Seek.")

    def _row(self, tab, title, url):
        figure = self._rows[tab] = plate.label("", "memory-figure")
        icon = Gtk.Image(paintable=tab.favicon, pixel_size=18) if tab.favicon is not None and url else plate.letter(url, title)
        row = Gtk.Box()
        row.append(self.link(url, title, (figure,), icon, fn=lambda: self._go(tab), tooltip_text="Go to this tab"))
        moon = plate.door("weather-clear-night-symbolic", "Put to sleep: it gives its memory back, and opens where you left it",
                          lambda: self._sleep(tab))
        if tab.window.on_screen(tab):  # one being looked at can't; its room stays, so the figures line up
            moon.set_opacity(0)
            moon.set_sensitive(False)
        row.append(moon)
        x = plate.door("window-close-symbolic", "Close this tab", lambda: self._close(tab))
        x.set_margin_end(8)
        row.append(x)
        return row

    def _go(self, tab):
        if tab.alive:
            tab.window.present()
            tab.window.show_tab(tab)

    def _sleep(self, tab):
        if tab.alive and not tab.window.on_screen(tab):
            tab.sleep(done=self._soon)

    def _close(self, tab):
        if tab.alive:
            tab.window.close_tab(tab)
        self._soon()

    def _soon(self):
        if self.get_mapped():
            self._timer.start(200, self.fill)
