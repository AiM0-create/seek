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
a few milliseconds. The thread is joined before the interpreter shuts
down, so a process that exits early never leaves it mid-call.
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

_started = False


def start():
    global _started
    if _started:
        return
    _started = True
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
        threading.Thread(target=_warm_vulkan, name="seek-vulkan-warm", daemon=False).start()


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
