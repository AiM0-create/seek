import faulthandler
import re
import sys

faulthandler.enable()  # a crash says where, in the journal

# The libraries Seek is built on, and the Debian/Ubuntu package that installs
# each one's GObject introspection data.
PACKAGES = {
    "WebKit": "gir1.2-webkit-6.0",
    "JavaScriptCore": "gir1.2-javascriptcoregtk-6.0",
    "Adw": "gir1.2-adw-1",
    "Gtk": "gir1.2-gtk-4.0",
    "Gdk": "gir1.2-gtk-4.0",
    "Gsk": "gir1.2-gtk-4.0",
}


def missing(error):
    """One line for a library gi couldn't find: what to install."""
    m = re.search(r"Namespace (\w+)(?: not available for version ([\w.]+)| not available)", str(error))
    name, version = (m.group(1), m.group(2)) if m else ("", None)
    package = PACKAGES.get(name)
    what = f"{name} {version}" if version else (name or "a library it needs")
    if package:
        return f"Seek can't start: {what} isn't installed. Install it with: sudo apt install {package}"
    return f"Seek can't start: {what} isn't installed ({error})"


try:
    from . import early

    early.start()  # before the rest of Seek is imported: see early.py

    from .app import main  # noqa: E402
except ValueError as e:  # gi.require_version: that version isn't installed
    print(missing(e), file=sys.stderr)
    sys.exit(1)

sys.exit(main())
