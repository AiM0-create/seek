"""The dialog that names a group or a folder, and gives it a colour."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from . import plate  # noqa: E402
from .groups import MOST  # noqa: E402
from .spaces_page import swatches  # noqa: E402


def edit(window, word, group, done, colour=0):
    """done(name, colour) once it is agreed to. `group` None: a new one."""
    plate.load_css()
    d = Adw.AlertDialog(heading=f"Edit {word}" if group else f"New {word}")
    box = plate.vbox("space-edit", 14)
    name = Gtk.Entry(text=group.name if group else "", placeholder_text="Name", max_length=MOST, activates_default=True)
    box.append(name)
    colours = swatches(group.colour if group else colour)
    box.append(colours)
    d.set_extra_child(box)
    d.add_response("cancel", "Cancel")
    d.add_response("save", "Save" if group else "Create")
    d.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
    d.set_default_response("save")
    d.set_close_response("cancel")
    d.connect("response", lambda _d, r: r == "save" and done(
        name.get_text().strip() or (group.name if group else word), colours.chosen()))
    d.parts = (name, colours)
    d.present(window)
    name.grab_focus()
    return d
