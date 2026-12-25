"""The one question dialog: something to agree to, and a way to leave it."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib  # noqa: E402


def ask(window, title, text, no, yes, answered, danger=True, tab=None):
    """Ask, then answered(True) for `yes`, (False) for `no`, or (None) when it
    was put away unanswered: Escape, or the tab that asked going. Always
    exactly once. Return means `no`. With `tab`, the question goes with it
    (Tab.close_dialogs). Returns the dialog."""
    d = Adw.AlertDialog.new(title, text)
    d.add_response("no", no)
    d.add_response("yes", yes)
    d.set_default_response("no")
    d.set_close_response("dismiss")
    if danger:
        d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)

    def done(dialog, res):
        try:
            response = dialog.choose_finish(res)
        except GLib.Error:
            response = "dismiss"
        if tab is not None and dialog in tab.dialogs:
            tab.dialogs.remove(dialog)
        answered({"yes": True, "no": False}.get(response))

    if tab is not None:
        tab.dialogs.append(d)
    d.choose(window, None, done)
    return d
