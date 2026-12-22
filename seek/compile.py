"""Compiles WebKit content rules in a process of its own.

    python3 compile.py STORE_DIR ID=RULES.json [ID=RULES.json ...]

WebKit needs hundreds of megabytes for this, and the C library keeps much of
it afterwards. Done here, it all goes back when the process ends, and the
window's own process never reads the rules at all.
"""

import os
import sys

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import GLib, WebKit  # noqa: E402


def main(store_dir, pairs):
    os.nice(10)  # pages come first
    store = WebKit.UserContentFilterStore.new(store_dir)
    loop, failed = GLib.MainLoop(), []

    def next_one():
        if not pairs:
            loop.quit()
            return
        name, path = pairs.pop(0).split("=", 1)

        def saved(store, result):
            try:
                store.save_finish(result)
            except GLib.Error as e:
                failed.append(f"{name}: {e.message}")
            next_one()

        with open(path, "rb") as f:
            store.save(name, GLib.Bytes.new(f.read()), None, saved)

    next_one()
    loop.run()
    for line in failed:
        print(line, file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
