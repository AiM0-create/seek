"""The window's buttons grow as the pointer comes near, the nearest one most,
like the icons in a Mac's dock."""
import math

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Graphene, Gtk  # noqa: E402

REACH = 64   # px from a button's centre, where it starts to grow
STEPS = 6    # sizes between small and full: near-1 ... near-6 in style.css


def step(distance):
    """How grown a button is with the pointer this far away: 0 (small) to STEPS."""
    if distance >= REACH:
        return 0
    return round(STEPS * math.cos(distance / REACH * math.pi / 2) ** 2)


def _set(button, n):
    if getattr(button, "near", 0) == n:
        return
    if getattr(button, "near", 0):
        button.remove_css_class(f"near-{button.near}")
    if n:
        button.add_css_class(f"near-{n}")
    button.near = n


def _buttons(controls):
    b = controls.get_first_child()
    while b is not None:
        yield b
        b = b.get_next_sibling()


def watch(controls, area):
    """Follow the pointer anywhere over `area`, which the buttons are in."""
    def moved(ctrl, x, y):
        here = ctrl.get_widget()
        for b in _buttons(controls):
            ok, at = b.compute_point(here, Graphene.Point().init(b.get_width() / 2, b.get_height() / 2))
            _set(b, step(math.hypot(at.x - x, at.y - y)) if ok else 0)

    pointer = Gtk.EventControllerMotion()
    pointer.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    pointer.connect("enter", moved)
    pointer.connect("motion", moved)
    pointer.connect("leave", lambda _c: [_set(b, 0) for b in _buttons(controls)])
    area.add_controller(pointer)
