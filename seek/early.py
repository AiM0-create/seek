"""What Seek does first, before the rest of it is even imported.

GTK and libadwaita are set up straight away, and the icon theme starts
loading on a thread. A big theme (Papirus takes a quarter of a second) would
otherwise load in front of the first frame, at the window's first icon;
this way it loads while Python imports Seek and WebKit and the application
starts up. GtkIconTheme is thread-safe, and the window's own lookups wait
for this load rather than repeat it.

libadwaita is initialised before the theme is asked for because its
initialisation adds icons to the theme, which would throw away a theme
loaded before it.

On Wayland GTK draws with Vulkan, and the first Vulkan instance in a
process is slow to make: the loader opens every installed driver (0.1-0.15 s
here, with NVIDIA, AMD and software drivers installed). A throwaway instance
made on a thread now, while Python imports the rest of Seek, does that once
and early; GTK's own instance, made when the window is realized, then takes
a few milliseconds. The loader isn't safe to call from two threads while it
opens drivers (GTK's first call then jumps to nowhere), so ready() waits for
the thread before the first window is made. It is joined, too, before the
interpreter shuts down, so a process that exits early never leaves it mid-call.

Only the driver for the GPU the desktop is on is opened. The others are never
drawn with, and cost memory for as long as Seek runs: 45 MB here. The same
goes for EGL, which WebKit uses, where Mesa draws (11 MB). And malloc keeps to
two arenas instead of eight a core, since each keeps what it once held (9 MB).
"""

import ctypes
import os
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk  # noqa: E402

ICONS = Path(__file__).resolve().parent.parent / "data" / "icons"

SELECT = "VK_LOADER_DRIVERS_SELECT"
NVIDIA = "0x10de"
DRIVERS = {"0x1002": "*radeon*", "0x8086": "*intel*", NVIDIA: "*nvidia*,*nouveau*"}  # by PCI vendor
MESA_EGL = "/usr/share/glvnd/egl_vendor.d/50_mesa.json"
M_ARENA_MAX = -8  # malloc.h

_started = False
_warming = None  # the thread making the throwaway Vulkan instance
_chosen = {}  # what _one_driver put in the environment


def start():
    global _started
    if _started:
        return
    _started = True
    try:
        ctypes.CDLL("libc.so.6").mallopt(M_ARENA_MAX, 2)
    except (OSError, AttributeError):
        pass  # not glibc
    if not Gtk.init_check():
        return  # no display: Gtk.Application reports it
    Adw.init()
    display = Gdk.Display.get_default()
    if display is None:
        return
    theme = Gtk.IconTheme.get_for_display(display)
    # Seek's own icon, for a Seek run from its folder without install.sh.
    # Before the load below: adding a path throws away a theme already loaded.
    theme.add_search_path(str(ICONS))
    Gtk.Window.set_default_icon_name("io.github.seek.Browser")
    threading.Thread(target=theme.has_icon, args=("open-menu-symbolic",), daemon=True).start()
    if type(display).__name__ == "GdkWaylandDisplay" and os.environ.get("GSK_RENDERER", "vulkan") == "vulkan":
        # Not a daemon: Python waits for it (a tenth of a second at most)
        # before shutting down. A process that exits while the thread is
        # inside vkCreateInstance -- a second Seek that only hands its link
        # to the first, a quit straight after start -- would otherwise tear
        # the drivers down under it, and crash or hang.
        _one_driver()
        global _warming
        _warming = threading.Thread(target=_warm_vulkan, name="seek-vulkan-warm", daemon=False)
        _warming.start()


def ready():
    """Before the first window: the warm-up is over."""
    if _warming is not None:
        _warming.join()


def shown():
    """After it: GTK has its driver, and what Seek starts chooses its own."""
    for name in _chosen:
        os.environ.pop(name, None)
    _chosen.clear()


def _one_driver(gpus="/sys/class/drm"):
    """Have the Vulkan loader open only the driver of the GPU the desktop
    started on. Without that driver GTK draws with OpenGL, as it would have
    rather than with the software one. Left alone when somebody chose."""
    if any(k.startswith(("VK_LOADER_", "VK_DRIVER_", "VK_ICD_", "DRI_PRIME", "MESA_VK_", "__NV_", "__EGL_"))
           for k in os.environ):
        return
    for card in sorted(Path(gpus).glob("card[0-9]*/device")):
        try:
            if (card / "boot_vga").read_text().strip() == "1":
                vendor = (card / "vendor").read_text().strip()
                if vendor in DRIVERS:
                    _chosen[SELECT] = DRIVERS[vendor]
                    if vendor != NVIDIA and os.path.exists(MESA_EGL):
                        _chosen["__EGL_VENDOR_LIBRARY_FILENAMES"] = MESA_EGL
                    os.environ.update(_chosen)
                return
        except OSError:
            continue


class _AppInfo(ctypes.Structure):
    _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("pApplicationName", ctypes.c_char_p),
                ("applicationVersion", ctypes.c_uint32), ("pEngineName", ctypes.c_char_p),
                ("engineVersion", ctypes.c_uint32), ("apiVersion", ctypes.c_uint32)]


class _InstanceInfo(ctypes.Structure):
    _fields_ = [("sType", ctypes.c_int), ("pNext", ctypes.c_void_p), ("flags", ctypes.c_uint32),
                ("pApplicationInfo", ctypes.POINTER(_AppInfo)), ("enabledLayerCount", ctypes.c_uint32),
                ("ppEnabledLayerNames", ctypes.c_void_p), ("enabledExtensionCount", ctypes.c_uint32),
                ("ppEnabledExtensionNames", ctypes.c_void_p)]


_vulkan = []  # the warm instance, kept: destroying it would unload the drivers again


def _warm_vulkan():
    try:
        vk = ctypes.CDLL("libvulkan.so.1")
        app = _AppInfo(0, None, b"Seek", 0, None, 0, (1 << 22) | (3 << 12))  # Vulkan 1.3
        info = _InstanceInfo(1, None, 0, ctypes.pointer(app), 0, None, 0, None)
        instance = ctypes.c_void_p()
        if vk.vkCreateInstance(ctypes.byref(info), None, ctypes.byref(instance)) == 0:
            _vulkan.append((vk, instance))
    except (OSError, AttributeError):
        pass  # no Vulkan loader: GTK will use GL, and there is nothing to warm
