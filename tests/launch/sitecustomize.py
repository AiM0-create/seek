"""The launch probe for tests/drive.py's launch phase.

On PYTHONPATH with SEEK_LAUNCH_PROBE=1, it waits for seek.app to be
imported, then has the app's first window print the monotonic time of its
"map" signal and quit the app 1.5 s later. Nothing else changes: the app
starts exactly as ./seek-browser starts it.
"""
import os
import sys

if os.environ.get("SEEK_LAUNCH_PROBE") == "1":
    import importlib.machinery
    import time

    def _patch(module):
        from gi.repository import GLib

        cls = module.SeekApp
        orig = cls._window

        def _window(self, private=False):
            w = orig(self, private)
            if not getattr(self, "_probe_on", False):
                self._probe_on = True

                def mapped(*_):
                    print(f"SEEK_MAPPED {time.monotonic():.6f}", flush=True)
                    GLib.timeout_add(1500, lambda: (self.quit_all(), False)[1])

                w.connect("map", mapped)
            return w

        cls._window = _window

    class _Finder:
        def find_spec(self, name, path, target=None):
            if name != "seek.app":
                return None
            spec = importlib.machinery.PathFinder.find_spec(name, path)
            if spec is None or spec.loader is None:
                return spec
            run = spec.loader.exec_module

            def exec_module(module):
                run(module)
                _patch(module)

            spec.loader.exec_module = exec_module
            return spec

    sys.meta_path.insert(0, _Finder())
