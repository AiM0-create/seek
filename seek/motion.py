"""Springs and timed animations that move like the macOS browser Search."""
import math
import os
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk

# kind -> (response, damping ratio)
SPRINGS = {
    "glide": (0.34, 0.82),
    "settle": (0.30, 0.86),
    "press": (0.22, 0.9),
    "out": (0.14, 0.86),
    "in": (0.13, 1.0),
}

QUICK_MS = 140
LIGHT_MS = 160

# Work that holds up the main loop (handing new filter rules to WebKit)
# waits for a quiet moment instead of dropping frames: busy() is true while
# a Seek animation runs and for QUIET_S after the last one ends.
QUIET_S = 1.5
_ends = 0.0  # time.monotonic() when the last animation started is due to end


def idle_for():
    """Seconds since the last animation ended; 0 while one runs."""
    return max(0.0, time.monotonic() - _ends)


def busy():
    """Whether an animation is running, or one ended less than QUIET_S ago."""
    return idle_for() < QUIET_S


def _note(ms):
    global _ends
    _ends = max(_ends, time.monotonic() + min(ms, 5000) / 1000.0)


def stiffness(response):
    return (2 * math.pi / response) ** 2


def reduced():
    if os.environ.get("SEEK_REDUCE_MOTION") == "1":
        return True
    settings = Gtk.Settings.get_default()
    return settings is not None and not settings.props.gtk_enable_animations


def light():
    if os.environ.get("SEEK_LIGHT_MOTION") == "1":
        return True
    monitor = Gio.PowerProfileMonitor.dup_default()
    return bool(monitor is not None and monitor.props.power_saver_enabled)


def prop(widget, name):
    return Adw.PropertyAnimationTarget.new(widget, name)


def _current(widget, name):
    return float(widget.get_property(name))


def cancel(widget, name):
    """Stop the animation running on widget's property `name`, leaving the
    value where it is and not firing its done. True if one was running."""
    running = widget.__dict__.get("_seek_animations")
    anim = running.pop(name, None) if running else None
    if anim is None:
        return False
    anim.pause()
    return True


def animate(widget, target, to, kind, start=None, done=None):
    name = target.get_pspec().get_name()
    cancel(widget, name)  # leave the value where it is; do not fire its done
    if reduced():
        widget.set_property(name, to)
        if done:
            done()
        return None
    running = widget.__dict__.setdefault("_seek_animations", {})
    if start is None:
        start = _current(widget, name)

    if kind == "quick" or light():
        anim = Adw.TimedAnimation.new(
            widget, start, to, QUICK_MS if kind == "quick" else LIGHT_MS, target)
        anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
    else:
        response, damping = SPRINGS[kind]
        params = Adw.SpringParams.new(damping, 1.0, stiffness(response))
        anim = Adw.SpringAnimation.new(widget, start, to, params, target)

    running[name] = anim
    _note(anim.get_estimated_duration() if isinstance(anim, Adw.SpringAnimation) else anim.get_duration())

    def finished(_a):
        if running.get(name) is anim:
            del running[name]
        if done:
            done()

    anim.connect("done", finished)
    anim.play()
    return anim
