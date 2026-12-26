"""What a window does with its tabs as a row: the spaces each with a row of its
own, the groups and folders in one, and two tabs side by side. A part of
BrowserWindow (window.py), which keeps `tabs`, `active` and `parked`."""

from contextlib import contextmanager

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import covers, groups  # noqa: E402
from .column import AFTER_DRAG_MS  # noqa: E402
from .spaces import COLOURS  # noqa: E402
from .menu import Menu  # noqa: E402
from .split import Pair  # noqa: E402
from .web import base_domain, host_of  # noqa: E402

DROP_EDGE = 120   # a tab dropped this close to the page's side opens beside it


class Rows:
    # -- spaces -------------------------------------------------------------------------

    def all_tabs(self):
        """Every tab of the window, its other spaces' too."""
        return [*self.tabs, *(t for row in self.parked.values() for t in row[0])]

    def space_of(self, tab):
        """The id of the space `tab` is parked in; None for one on screen."""
        return next((id for id, row in self.parked.items() if tab in row[0]), None)

    def row_of(self, space):
        return self.tabs if space.id == self.space else self.parked.get(space.id, ([], None))[0]

    def _swap(self, space):
        """Another space's row and sign-ins in place of these, with nothing drawn."""
        self.parked[self.space] = (self.tabs, self.active)
        self.tabs, self.active = self.parked.pop(space.id, ([], None))
        self.space, self.profile = space.id, self.app.profile_named(space.profile)

    @contextmanager
    def in_space(self, space):
        """For filling a row that stays out of sight."""
        back = self.app.spaces.get(self.space)
        self._swap(space)
        try:
            yield
        finally:
            self._swap(back)

    def go_space(self, space, side=None):
        """Show a space. Its tabs are as they were left: awake, playing.
        `side`: where its row comes in from, 1 the right."""
        if space is None or self.closing or self.space in (None, space.id):
            return
        order = [s.id for s in self.app.spaces.list]
        if side is None:
            side = 1 if order.index(space.id) > order.index(self.space) else -1
        self.peek_panel.close(animate=False)
        self.field.close()
        self._left()
        self.find_bar.close()
        self._leave(self.active)
        self._swap(space)
        self._spaces_changed()
        self.refresh_rows()
        self.column.slide_in(side)
        for t in self.tabs:
            if t.asleep and t.favicon is None:
                GLib.idle_add(self._favicon_for_sleeping, t)
        if self.active is not None:
            self.select(self.active)
        else:
            self.cover.lift()
            self._show_nothing()
            self.field.open("new")
        self._show_players()

    def step_space(self, step):
        """The next space, or the one before; False past the ends."""
        spaces = self.app.spaces.list
        i = next((n for n, s in enumerate(spaces) if s.id == self.space), None)
        if i is None or not 0 <= i + step < len(spaces):
            return False
        self.go_space(spaces[i + step], step)
        return True

    def show_tab(self, tab):
        """The tab in front, in whichever space it is."""
        away = self.space_of(tab)
        if away is not None:
            tabs, _active = self.parked[away]
            self.parked[away] = (tabs, tab)
            self.go_space(self.app.spaces.get(away))
        else:
            self.select(tab)

    def new_space(self):
        from .spaces_page import edit
        edit(self)

    def _space_menu(self, space, button):
        from . import spaces_page
        pop = Menu()
        pop.item("Edit…", lambda: spaces_page.edit(self, space))
        if self.app.spaces.several:
            pop.item("Delete…", lambda: spaces_page.delete(self, space))
        pop.item("New Space…", self.new_space)
        pop.item("All Spaces", lambda: self.open_page("spaces"))
        pop.set_parent(button)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        pop.popup()

    def _spaces_changed(self):
        """The buttons at the column's foot, and the colour of the chrome."""
        spaces = self.app.spaces
        self.column.set_spaces(spaces.list, self.space)
        if self.marks_bar is not None and self.marks_bar.get_visible():
            self.marks_bar.follow(self.profile.bookmarks)
        here = spaces.get(self.space)
        for i in range(1, len(COLOURS)):
            (self.add_css_class if here is not None and here.colour == i else self.remove_css_class)(f"wash-{i}")

    def move_to_space(self, tab, space):
        """A tab, with its page where the sign-ins are the same; else its
        address is opened there anew."""
        if tab not in self.tabs or space.id == self.space:
            return
        same = tab.profile is self.app.profile_named(space.profile)
        self.separate(tab, refresh=False)
        if same:
            pinned = tab.pinned
            self.take_out(tab)
        else:
            record = tab.session_record()
            pinned = tab.pinned
            self._remove(tab, close=True)
        with self.in_space(space):
            if same:
                self._insert_tab(tab, None, pinned)
            else:
                tab = self.open_tab(record["url"], select=False, pinned=pinned, title=record["title"], home=record["home"],
                                    lazy=True, refresh=False)
            if self.active is None:
                self.active = tab
        self.app.save_soon()
        self.toast(f"Moved to {space.name}")

    def _insert_away(self, tab, after):
        """A tab opened by one in another space stays there, out of sight."""
        away = self.app.spaces.get(self.space_of(after))
        with self.in_space(away):
            self._insert_tab(tab, after)
        self.app.save_soon()

    def _close_away(self, tab):
        """A page in another space closed itself."""
        away = self.space_of(tab)
        if away is None:
            return
        if tab.floating:
            self.app.unfloat(bring_back=False)
        self.separate(tab, refresh=False)
        covers.forget(tab)
        tabs, active = self.parked[away]
        i = tabs.index(tab)
        tabs.remove(tab)
        if active is tab:
            active = tabs[min(i, len(tabs) - 1)] if tabs else None
        self.parked[away] = (tabs, active)
        tab.release()
        tab.let_go()
        self.stack.remove(tab.page)
        self.app.save_soon()

    def drop_space(self, space):
        """The space is being deleted: its tabs close."""
        if self.space is None:
            return
        if self.space == space.id:
            if not self.step_space(-1):
                self.step_space(1)
        for t in list(self.row_of(space)):
            self._close_away(t)
        self.parked.pop(space.id, None)
        self.closed = [c for c in self.closed if c[2] != space.id]

    # -- groups and folders --------------------------------------------------------------

    def new_group(self, tab=None):
        """Ask for a name, then put the tab in a group (a pin: in a folder)."""
        tab = tab or self.active
        if tab not in self.tabs:
            return None
        from .group_edit import edit
        pinned = tab.pinned
        colour = self._free_colour()

        def done(name, colour):
            if tab in self.tabs and tab.pinned == pinned:
                self.put_in(tab, groups.Group(name, colour, pinned))

        return edit(self, "Folder" if pinned else "Group", None, done, colour)

    def _free_colour(self):
        used = [g.colour for g in groups.of(self.tabs)]
        return min(range(1, len(COLOURS)), key=used.count)

    @staticmethod
    def _site(tab):
        host = host_of(tab.url) if tab.url.startswith(("http://", "https://")) else ""
        return base_domain(host)[:groups.MOST] if host else None

    def group_by_site(self):
        """The loose tabs of each site with two or more, in a group of its own."""
        found = groups.by_site(self.tabs, self._site)
        for name, group, tabs in found:
            group = group or groups.Group(name, self._free_colour())
            for t in tabs:
                for x in t.both:  # the two of a split stay together
                    x.group = group
        if found:
            self.refresh_rows(animate=True)
            n = sum(len(tabs) for *_, tabs in found)
            self.toast(f"{n} tab{'' if n == 1 else 's'} in {len(found)} group{'' if len(found) == 1 else 's'}")
        else:
            self.toast("No two loose tabs are on the same site")

    def ungroup_all(self):
        for t in self.tabs:
            if not t.pinned:
                t.group = None
        self.refresh_rows(animate=True)

    def open_from(self, url, tab, select=False):
        """A link of `tab`'s page in a new tab, in a group with it if that is wanted."""
        if self.app.settings["group_links"] and tab in self.tabs and not tab.pinned and tab.group is None:
            name = self._site(tab)
            if name:
                group = groups.Group(name, self._free_colour())
                for t in tab.both:
                    t.group = group
        return self.open_tab(url, after=tab, select=select)

    def put_in(self, tab, group):
        """The tab goes last in the group."""
        if tab not in self.tabs or tab.group is group:
            return
        rest = [t for t in self.tabs if t is not tab]
        last = next((i for i in range(len(rest) - 1, -1, -1) if rest[i].group is group), None)
        if last is None:  # a new group: where the tab is
            self._move_tab(tab, self.tabs.index(tab), group)
        else:
            self._move_tab(tab, last + 1, group)

    def take_from_group(self, tab):
        """Out of its group, to just after it."""
        if tab in self.tabs and tab.group is not None:
            self.tabs = groups.put_out(self.tabs, tab)
            self.refresh_rows(animate=True)

    def move_group(self, group, before):
        """The whole group, to where the tab `before` is, or its group; None: last."""
        if before is not None and (before.group is group or before.pinned != group.pinned):
            return
        if group not in groups.of(self.tabs) or (before is None and group.pinned):
            return
        self.tabs = groups.moved(self.tabs, group, before)
        self.refresh_rows(animate=True)

    def _group_action(self, group, action):
        members = [t for t in self.tabs if t.group is group]
        if not members:
            return
        if action == "fold":
            group.collapsed = not group.collapsed
            self.refresh_rows(animate=True)
        elif action == "edit":
            from .group_edit import edit

            def done(name, colour):
                group.name, group.colour = name, colour
                self.refresh_rows()

            edit(self, group.word, group, done)
        elif action == "ungroup":
            for t in members:
                t.group = None
            self.refresh_rows(animate=True)
        elif action == "close":
            if self.active in members:
                # Go elsewhere first, or each one closed would wake the next.
                i = self.tabs.index(members[-1]) + 1
                other = next((t for t in [*self.tabs[i:], *reversed(self.tabs[:i])] if t.group is not group), None)
                if other is not None:
                    self.select(other)
            for t in sorted(members, key=lambda t: t is self.active):
                self.close_tab(t, really=True)

    # -- side by side ------------------------------------------------------------------

    def on_screen(self, tab):
        return self.active is not None and tab in self.active.both

    def join(self, first, second, ratio=0.5, select=True):
        """Show two tabs side by side. False if they can't be."""
        if first is second or any(t not in self.tabs for t in (first, second)):
            return False
        if first.pinned or second.pinned:
            self.toast("A pinned tab can't be shown beside another")
            return False
        for t in (first, second):
            self.separate(t, refresh=False)
        for t in (first, second):
            self.stack.remove(t.page)
        first.pair = second.pair = pair = Pair(self, (first, second), ratio)
        self.stack.add_named(pair, f"pair-{id(pair)}")
        # Lined up after the tab in front, whichever of them that is.
        lead = second if second is self.active else first
        other = pair.other(lead)
        other.group = lead.group
        self.tabs.remove(other)
        self.tabs.insert(self.tabs.index(lead) + 1, other)
        if select:
            self.refresh_rows(animate=self.get_mapped())
            self.select(lead if lead is self.active else second)
        return True

    def separate(self, tab, refresh=True):
        """Take a split apart: two tabs again."""
        pair = tab.pair
        if pair is None:
            return
        pair.take_apart()
        for t in pair.tabs:
            t.pair = None
            self.stack.add_named(t.page, str(id(t)))
        if self.active in pair.tabs:
            self.stack.set_visible_child(self.active.page)
        self.stack.remove(pair)
        if refresh:
            self.refresh_rows(animate=True)
            self.update_row(pair.other(tab))

    def open_beside(self, url, tab):
        """A new tab beside `tab`, or just a new one where it can't be."""
        if tab not in self.tabs or tab.pinned:
            return self.open_tab(url, after=tab)
        new = self.open_tab(url, after=tab, select=False)
        self.join(tab, new)
        self.select(new)
        return new

    def _dragged(self):
        """The tab under way over this window: one of its own, or another
        window's that can live here. None for any other."""
        for w in self.app.windows:
            tab = w.column.dragging
            if tab is not None and (w is self or not self.little and not tab.pinned
                                    and w.profile.private == self.profile.private):
                return tab
        return None

    def _tab_in(self, tab_id, onto=None):
        """Take the tab dragged here from another window, to where `onto` (a
        tab, a group, or None: the end) is."""
        tab = self._dragged()
        if tab is None or str(id(tab)) != tab_id or tab.window is self:
            return False
        GLib.timeout_add(AFTER_DRAG_MS, lambda: self.bring(tab, onto) and False)  # the row the drag began in goes
        return True

    def bring(self, tab, onto=None):
        """A tab of another window into this one, its page as it is. The
        window it leaves closes if that was its last."""
        old = tab.window
        if old is self or self.closing or old.closing or tab not in old.tabs:
            return
        old.take_out(tab)
        self.adopt_tab(tab)
        if isinstance(onto, groups.Group):
            if onto in groups.of(self.tabs):
                self.put_in(tab, onto)
        elif onto in self.tabs:
            into = onto.group
            rest = [t for t in self.tabs if t is not tab]
            self._move_tab(tab, max(rest.index(onto), groups.pins(rest)) if into is None else rest.index(onto), into)
        self.present()
        if not old.all_tabs():
            old.close()

    def _drop_place(self, x):
        """What letting the dragged tab go at x over the page does: (its side,
        the tab it opens beside), ("window", None), or None for nothing."""
        tab, width = self._dragged(), self.card.get_width()
        a, away = self.active, tab is not None and tab not in self.tabs
        if tab is None or tab.pinned:
            return None
        if a is None:
            return ("window", None) if away else None
        band = min(DROP_EDGE, width * 0.4)
        side = "left" if x < band else "right" if x > width - band else None
        if side is None:
            return ("window", None) if away or len(self.tabs) > 1 else None
        if tab is a:  # the tab in front goes beside the one before it
            others = [t for t in self.tabs if t is not a and not t.pinned and t.pair is None]
            a = max(others, key=lambda t: t.last_active, default=None)
        if a is None or a.pinned or a.pair is not None or tab.pair is not None:
            return ("window", None) if away else None
        return side, a

    def _on_card_drag(self, _target, x, _y):
        place = self._drop_place(x)
        self.drop_hint.set_visible(place is not None)
        if place is not None:
            apart = place[0] == "window"
            self.drop_hint.set_halign({"left": Gtk.Align.START, "right": Gtk.Align.END, "window": Gtk.Align.CENTER}[place[0]])
            self.drop_hint.set_valign(Gtk.Align.CENTER if apart else Gtk.Align.FILL)
            self.drop_hint.set_size_request(self.card.get_width() // 2, self.card.get_height() // 2 if apart else -1)
            self.card.queue_allocate()
        return Gdk.DragAction.MOVE

    def _on_card_drop(self, _target, _value, x, _y):
        place, tab = self._drop_place(x), self._dragged()
        self.drop_hint.set_visible(False)
        if place is not None:
            side, by = place

            def put():
                away = tab.window is not self
                if away:
                    self.bring(tab)
                if tab in self.tabs and not self.closing:
                    if side == "window" and not away:
                        self.tear_off(tab)
                    elif by in self.tabs:
                        self.join(*((tab, by) if side == "left" else (by, tab)))
                return False

            GLib.timeout_add(AFTER_DRAG_MS, put)  # the row the drag began in may go
        return True
