"""Drives a real Rust Seek through its features and checks each one, as drive.py does Python's.

usage: rust_drive.py [PHASE...]     every phase, without words
"""
import http.server
import functools
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
from rust_seek import A, Bag, C, S, Seek  # noqa: E402, F401

results, phases = [], {}


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


SITE = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=os.path.join(HERE, "site")))
threading.Thread(target=SITE.serve_forever, daemon=True).start()
PORT = SITE.server_port
BASE = f"http://127.0.0.1:{PORT}"


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{str(detail)[:500]}]" if detail != "" and not ok else ""), flush=True)


def phase(**how):
    def add(run):
        phases[run.__name__] = (run, how)
        return run
    return add


BAD = ("CRITICAL", "panicked", "RefCell", "already borrowed", "-WARNING", "Segmentation", "core dumped")


def go(name):
    run, how = phases[name]
    print(f"== {name}", flush=True)
    s = Seek(**{k: v() if callable(v) else v for k, v in how.items()})
    try:
        run(s)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        check(f"{name} ran to its end", False)
    code, said = s.end()
    bad = [line for line in said.splitlines() if any(b in line for b in BAD) and "Sandboxed.WebProcess" not in line and "irreversible action" not in line
           and not ("(WebKitWebProcess" in line and ("element_factory" in line or "<invalid>" in line or "gst_object_unref" in line))]  # GTK's own word on an ending filled in; Python's too
    check(f"{name}: quits well, with nothing wrong said", code == 0 and not bad, f"{code} {bad[:6]}")
    shutil.rmtree(s.profile, ignore_errors=True)


def main(words):
    import rust_phases  # noqa: F401
    for name in words or phases:
        go(name)
    bad = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(bad)}/{len(results)} passed", *("  " + b for b in bad), sep="\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.modules["rust_drive"] = sys.modules["__main__"]
    sys.exit(main(sys.argv[1:]))
