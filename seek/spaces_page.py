"""seek://spaces: every space, in order, and the dialog that makes or changes
one. The buttons at the column's foot open the same dialog."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from . import plate  # noqa: E402
from .pages import Listed  # noqa: E402
from .spaces import COLOURS, ICONS  # noqa: E402


def edit(window, space=None):
    """The dialog: a new space, or `space` changed."""
    app, spaces = window.app, window.app.spaces
    plate.load_css()
    d = Adw.AlertDialog(heading="New Space" if space is None else "Edit Space",
                        body="" if space else "A row of tabs of its own")
    box = plate.vbox("space-edit", 14)
    name = Gtk.Entry(text=space.name if space else "", placeholder_text="Name", max_length=40, activates_default=True)
    box.append(name)

    def choices(buttons, chosen):
        """Toggles, one of them on."""
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=9, min_children_per_line=6,
                           homogeneous=True)
        first = None
        for value, b in buttons:
            b.value = value
            b.set_group(first)
            first = first or b
            b.set_active(value == chosen)
            flow.append(b)
            b.get_parent().set_focusable(False)
        flow.chosen = lambda: next(b.value for _v, b in buttons if b.get_active())
        return flow

    theme = Gtk.IconTheme.get_for_display(window.get_display())
    have = [i for i in ICONS if theme.has_icon(i + "-symbolic") or (space and i == space.icon)] or [ICONS[0]]
    icons = []
    for i in have:
        b = Gtk.ToggleButton(icon_name=i + "-symbolic", tooltip_text=i.replace("-", " "))
        b.add_css_class("flat")
        icons.append((i, b))
    used = {s.icon for s in spaces.list}
    icon = choices(icons, space.icon if space else next((i for i in have if i not in used), have[0]))
    box.append(icon)
    swatches = []
    for i, colour in enumerate(COLOURS):
        b = Gtk.ToggleButton(tooltip_text=colour, halign=Gtk.Align.CENTER)
        b.add_css_class("swatch")
        b.add_css_class(f"colour-{i}")
        swatches.append((i, b))
    colour = choices(swatches, space.colour if space else 0)
    box.append(colour)
    own = None
    if space is None:
        own = [True]
        said = plate.label("", "plate-detail", wrap=True)

        def choose(value):
            own[0] = value
            here = spaces.get(window.space) or spaces.list[0]
            said.set_label("Signed out everywhere, with its own history and bookmarks" if value else
                           f"The same sign-ins, history and bookmarks as {here.name}")

        choose(True)
        box.append(plate.segmented([(True, "Its own sign-ins"), (False, "Shared")], True, choose))
        box.append(said)
    d.set_extra_child(box)
    d.add_response("cancel", "Cancel")
    d.add_response("save", "Create" if space is None else "Save")
    d.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
    d.set_default_response("save")
    d.set_close_response("cancel")

    def answered(_d, response):
        if response != "save":
            return
        words = name.get_text().strip()
        if space is None:
            here = spaces.get(window.space) or spaces.list[0]
            made = spaces.add(words or f"Space {len(spaces.list) + 1}", icon.chosen(), colour.chosen(),
                              None if own[0] else here.profile)
            target = window if window.space is not None else app.main_window()
            target.go_space(made)
        elif space in spaces.list:
            space.name, space.icon, space.colour = words or space.name, icon.chosen(), colour.chosen()
            spaces.changed()

    d.connect("response", answered)
    d.parts = (name, icon, colour, own)
    d.present(window)
    name.grab_focus()
    return d


def delete(window, space):
    app = window.app
    if not app.spaces.several:
        return
    tabs = sum(len(w.row_of(space)) for w in app.windows)
    alone = app.spaces.using(space.profile) == [space]
    text = f"Its {tabs} tab{'' if tabs == 1 else 's'} close{'s' if tabs == 1 else ''}. " if tabs else ""
    text += ("Its sign-ins, history and bookmarks are erased, as no other space uses them. This can't be undone." if alone
             else "Its sign-ins, history and bookmarks stay.")
    plate.ask(window, f"Delete “{space.name}”?", text, "Delete", lambda: app.delete_space(space))


class SpacesPage(Listed):
    def __init__(self, tab):
        super().__init__(tab, "Spaces", "Search your spaces", plate.pill("New Space…", lambda: edit(self.window)))
        self.app.spaces.watchers.append(self._changed)

    def gone(self):
        if self._changed in self.app.spaces.watchers:
            self.app.spaces.watchers.remove(self._changed)
        super().gone()

    def _changed(self):
        if self.get_mapped():
            self.fill()

    def fill(self):
        spaces = self.app.spaces
        text = self.find.get_text().strip().lower()
        self.empty()
        found = [s for s in spaces.list if text in s.name.lower()]
        if not found:
            self.nothing("Nothing matches")
            return
        card = self.group("In the order of Ctrl+Alt+1 to 9")
        for s in found:
            others = [x.name for x in spaces.using(s.profile) if x is not s]
            detail = f"Shares its sign-ins with {', '.join(others)}" if others else "Its own sign-ins, history and bookmarks"
            image = Gtk.Image.new_from_icon_name(s.icon + "-symbolic")
            image.add_css_class(f"colour-{s.colour}")
            image.add_css_class("space-icon")
            ends = []
            if spaces.several:
                up = plate.door("go-up-symbolic", "Earlier", lambda s=s: spaces.move(s, -1))
                up.set_sensitive(s is not spaces.list[0])
                down = plate.door("go-down-symbolic", "Later", lambda s=s: spaces.move(s, 1))
                down.set_sensitive(s is not spaces.list[-1])
                ends = [up, down]
            ends.append(plate.door("document-edit-symbolic", "Edit", lambda s=s: edit(self.window, s)))
            if spaces.several:
                ends.append(plate.door("user-trash-symbolic", "Delete…", lambda s=s: delete(self.window, s)))
            row = plate.line(s.name, detail, ends, image)
            row.space = s
            card.append(row)
