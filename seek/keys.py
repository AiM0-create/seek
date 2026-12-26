"""What the keys do in a window. The list people see is in shortcuts.py."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk  # noqa: E402

_M = Gdk.ModifierType
CTRL = int(_M.CONTROL_MASK)
SHIFT = int(_M.CONTROL_MASK | _M.SHIFT_MASK)
CTRL_ALT = int(_M.CONTROL_MASK | _M.ALT_MASK)
ALT = int(_M.ALT_MASK)


def _with_page(fn):
    """fn(view) of the page in front: the Peek's while one is open."""
    def act(w):
        tab = w.page_tab()
        if tab is not None and tab.view is not None:
            fn(tab.view)
    return act


def _back(w):
    tab = w.page_tab()
    if tab is not None:
        tab.back()


def _forward(w):
    tab = w.page_tab()
    if tab is not None:
        tab.forward()


_reload = _with_page(lambda v: v.reload())
_inspect = _with_page(lambda v: v.get_inspector().show())


def _zoom(step):
    return lambda w: w.zoom(step)


# held keys -> {key: what it does to the window}
KEYS = {
    0: {
        Gdk.KEY_F5: _reload,
        Gdk.KEY_F6: lambda w: w.field.open("go"),
        Gdk.KEY_F11: lambda w: w.unfullscreen() if w.is_fullscreen() else w.fullscreen(),
        Gdk.KEY_F12: _inspect,
    },
    CTRL: {
        Gdk.KEY_t: lambda w: w.field.open("new"),
        Gdk.KEY_l: lambda w: w.field.open("go"),
        Gdk.KEY_k: lambda w: w.field.open("tabs"),
        Gdk.KEY_w: lambda w: w.active and w.close_tab(w.active),
        Gdk.KEY_n: lambda w: w.app.new_window(),
        Gdk.KEY_r: _reload,
        Gdk.KEY_f: lambda w: w.open_find(),
        Gdk.KEY_i: lambda w: w.open_site_card(),
        Gdk.KEY_h: lambda w: w.open_page("history"),
        Gdk.KEY_j: lambda w: w.open_page("downloads"),
        Gdk.KEY_comma: lambda w: w.open_page("settings"),
        Gdk.KEY_p: lambda w: w.print_page(),
        Gdk.KEY_g: lambda w: w.find_bar.step(1),
        Gdk.KEY_d: lambda w: w.active and w.toggle_pin(w.active),
        Gdk.KEY_s: lambda w: w.fold(not w.folded),
        Gdk.KEY_q: lambda w: w.app.quit_all(),
        Gdk.KEY_Tab: lambda w: w.switcher.step(1),
        Gdk.KEY_Page_Down: lambda w: w.cycle(1),
        Gdk.KEY_Page_Up: lambda w: w.cycle(-1),
        Gdk.KEY_plus: _zoom(0.1),
        Gdk.KEY_equal: _zoom(0.1),
        Gdk.KEY_KP_Add: _zoom(0.1),
        Gdk.KEY_minus: _zoom(-0.1),
        Gdk.KEY_KP_Subtract: _zoom(-0.1),
        Gdk.KEY_0: _zoom(0),
        Gdk.KEY_bracketleft: _back,
        Gdk.KEY_bracketright: _forward,
        Gdk.KEY_question: lambda w: w.show_shortcuts(),
        Gdk.KEY_slash: lambda w: w.show_shortcuts(),
    },
    SHIFT: {
        Gdk.KEY_t: lambda w: w.reopen_closed(),
        Gdk.KEY_n: lambda w: w.app.new_window(private=True),
        Gdk.KEY_r: lambda w: w.toggle_reader(),
        Gdk.KEY_h: lambda w: w.start_hiding(),
        Gdk.KEY_l: lambda w: w.toggle_dusk(),
        Gdk.KEY_p: lambda w: w.app.toggle_float(),
        Gdk.KEY_a: lambda w: w.show_aside(),
        Gdk.KEY_s: lambda w: w.save_to_board(),
        Gdk.KEY_e: lambda w: w.open_page("boards"),
        Gdk.KEY_c: lambda w: w.copy_url(),
        Gdk.KEY_d: lambda w: w.bookmark(),
        Gdk.KEY_o: lambda w: w.open_page("bookmarks"),
        Gdk.KEY_b: lambda w: w.app.set_marks_bar(not w.app.settings["bookmarks_bar"]),
        Gdk.KEY_g: lambda w: w.find_bar.step(-1),
        Gdk.KEY_i: _inspect,
        Gdk.KEY_ISO_Left_Tab: lambda w: w.switcher.step(-1),
        Gdk.KEY_Tab: lambda w: w.switcher.step(-1),
        Gdk.KEY_Page_Down: lambda w: w.move_active(1),
        Gdk.KEY_Page_Up: lambda w: w.move_active(-1),
        Gdk.KEY_question: lambda w: w.show_shortcuts(),
    },
    CTRL_ALT: {
        Gdk.KEY_n: lambda w: w.field.open("beside" if w.active else "new"),
        Gdk.KEY_c: lambda w: w.copy_clean(),
        Gdk.KEY_k: lambda w: w.step_space(1),
        Gdk.KEY_j: lambda w: w.step_space(-1),
        Gdk.KEY_g: lambda w: w.new_group(),
        Gdk.KEY_s: lambda w: w.group_by_site(),
    },
    ALT: {
        Gdk.KEY_Left: _back,
        Gdk.KEY_Right: _forward,
    },
}


def _number(w, held, n):
    """Ctrl or Alt with 1 to 9: that tab, 9 the last. With both: that space."""
    if held in (CTRL, ALT) and w.tabs:
        w.select(w.tabs[-1] if n == 9 else w.tabs[min(n, len(w.tabs)) - 1])
        return True
    if held == CTRL_ALT and w.space is not None:
        spaces = w.app.spaces.list
        if n <= len(spaces):
            w.go_space(spaces[n - 1])
        return True
    return False


def pressed(w, keyval, state):
    """A key in the window `w`. True: it was for Seek, not the page."""
    if w.get_visible_dialog() is not None:
        return False  # the dialog has the keys; nothing acts behind it
    state = state & Gtk.accelerator_get_default_mod_mask()
    held = int(state)
    if w.switcher.active and w.switcher.key(keyval, bool(state & _M.SHIFT_MASK)):
        return True
    w.preview.hide()
    key = Gdk.keyval_to_lower(keyval)
    escape = keyval == Gdk.KEY_Escape and not held
    if escape and w.site_card_open():
        w.close_site_card()  # first, wherever the caret is
        return True
    if w.signin.is_open() and w.signin.key(keyval, state):
        return True
    if w.peek_panel.is_open():
        if escape:
            # The field and the find bar stack above a Peek: Escape is theirs first.
            focus = w.get_focus()
            if w.field.get_visible() or (focus is not None and focus.is_ancestor(w.find_bar)):
                return False
            w.peek_panel.close()
            return True
        if key == Gdk.KEY_w and held == CTRL:
            w.peek_panel.close()  # Ctrl+W puts the Peek away, not the tab under it
            return True
    if Gdk.KEY_1 <= key <= Gdk.KEY_9 and _number(w, held, key - Gdk.KEY_1 + 1):
        return True
    if escape:
        tab = w.page_tab()
        if tab is not None and tab.view is not None and tab.loading:
            tab.view.stop_loading()
    actions = KEYS.get(held, {})
    act = actions.get(key) or actions.get(keyval)
    if act is None:
        return False
    act(w)
    return True
