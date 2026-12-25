"""A one-child container that draws its child scaled about its centre."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import GObject, Graphene, Gsk, Gtk  # noqa: E402

from . import motion  # noqa: E402


class ScaleBin(Gtk.Widget):
    """Lays out its child at full size and renders it at `scale`.

    The scale goes through the child's allocation transform, so it costs
    no layout change for the neighbours and can be animated with
    motion.animate(bin, motion.prop(bin, "scale"), 0.97, "press")."""

    __gtype_name__ = "SeekScaleBin"
    frees_its_own = True  # see cut()

    scale = GObject.Property(type=float, default=1.0, minimum=0.5, maximum=1.5)

    # The settle spring overshoots 1.0, which opacity refuses: it's clamped.
    @GObject.Property(type=float, default=1.0)
    def fade(self):
        return self._fade

    @fade.setter
    def fade(self, value):
        self._fade = value
        (self.get_parent() if self._backdrop else self).set_opacity(max(0.0, min(1.0, value)))

    def __init__(self, child=None, backdrop=False, **kwargs):
        super().__init__(**kwargs)
        self._child = None
        self._fade = 1.0
        self._backdrop = backdrop  # what it stands in fades with it
        self.connect("notify::scale", lambda *_: self.queue_allocate())
        # PyGObject does not reliably call do_dispose; "destroy" runs in dispose.
        self.connect("destroy", ScaleBin._release)
        if child is not None:
            self.set_child(child)

    def get_child(self):
        return self._child

    def set_child(self, child):
        if self._child is not None:
            self._child.unparent()
        self._child = child
        if child is not None:
            child.set_parent(self)

    def come_in(self):
        """Fade and scale in, for a panel just shown."""
        self.settle()
        if not motion.reduced():
            for name, start in (("fade", 0.0), ("scale", 0.96)):
                self.set_property(name, start)
                motion.animate(self, motion.prop(self, name), 1.0, "settle", start=start)

    def settle(self):
        """Fully there at once, whatever was moving."""
        for name in ("fade", "scale"):
            motion.cancel(self, name)
            self.set_property(name, 1.0)

    @staticmethod
    def _release(widget):
        child = widget.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            child.unparent()
            child = following
        widget._child = None

    def do_get_request_mode(self):
        if self._child is not None:
            return self._child.get_request_mode()
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, orientation, for_size):
        if self._child is None or not self._child.get_visible():
            return 0, 0, -1, -1
        return self._child.measure(orientation, for_size)

    def do_size_allocate(self, width, height, baseline):
        child = self._child
        if child is None or not child.get_visible():
            return
        s = self.scale
        transform = None
        if abs(s - 1.0) > 1e-4:
            transform = Gsk.Transform.new()
            transform = transform.translate(Graphene.Point().init(width / 2, height / 2))
            transform = transform.scale(s, s)
            transform = transform.translate(Graphene.Point().init(-width / 2, -height / 2))
        child.allocate(width, height, baseline, transform)


def cut(root):
    """Take every signal handler and controller off a widget and all in it.

    For a tree that is going: its handlers hold what made it through C, where
    the garbage collector can't see, and neither would ever be freed."""
    todo = [root]
    while todo:
        widget = todo.pop()
        if widget is None:
            continue
        child = widget.get_first_child()
        while child is not None:
            todo.append(child)
            child = child.get_next_sibling()
        if isinstance(widget, Gtk.Window):  # a popover's or dialog's own window
            todo.append(widget.get_child())
        controllers = list(widget.observe_controllers())
        for c in controllers:
            GObject.signal_handlers_destroy(c)
            if not isinstance(widget, Gtk.TextView):  # it asks its own one more thing as it goes
                widget.remove_controller(c)
        if not getattr(widget, "frees_its_own", False):  # its handlers let go of its children; none point at the window
            GObject.signal_handlers_destroy(widget)
