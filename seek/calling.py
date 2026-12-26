"""Video calls: WebKitGTK as distributions build it can't make them. rtc.js
gives pages what's missing, and this stands between it and the call helper
(call-helper), which knows the network. The helper starts with the first call
and stops with the last."""

import json
import subprocess
import time
from pathlib import Path

import gi

gi.require_version("JavaScriptCore", "6.0")
from gi.repository import Gio, GLib, JavaScriptCore  # noqa: E402

HELPER = Path(__file__).resolve().parent.parent / "call-helper" / "target" / "release" / "seek-calls"
SILENT_S = 30      # a page that hasn't listened for so long is gone
LOOK_MS = 10000
MOST_WAITING = 600  # frames a page hasn't fetched: it's behind, and old ones are no use


class Calling:
    def __init__(self):
        self._pages = {}  # its own name -> [its calls, what waits for it, its question, when it last asked]
        self._of = {}     # a call -> its page
        self._helper = self._lines = None
        self._timer = 0

    def attach(self, ucm, world):
        """Listen to the pages this manager is for."""
        ucm.register_script_message_handler_with_reply("calling", world)
        ucm.connect("script-message-with-reply-received::calling", self._asked)

    def _asked(self, _ucm, value, reply):
        def answer(text):
            reply.return_value(JavaScriptCore.Value.new_string(value.get_context(), text))

        try:
            msg = json.loads(value.to_string())
            page = str(msg["page"])
        except (ValueError, TypeError, KeyError, GLib.Error):
            answer("null")
            return True
        if msg.get("hear"):
            self._hear(page, answer)
            return True
        if msg.get("bye"):
            self._forget(page)
        elif isinstance(msg.get("tell"), dict):
            self._tell(page, msg["tell"])
        answer("null")
        return True

    def _hear(self, page, answer):
        its = self._pages.get(page)
        if its is None:
            answer("null")
            return
        its[3] = time.monotonic()
        if its[1]:
            news, its[1] = its[1], []
            answer(f"[{','.join(news)}]")
        else:
            its[2] = answer

    def _tell(self, page, what):
        call = str(what.get("pc", ""))
        if what.get("do") == "new" and call and call not in self._of:
            its = self._pages.setdefault(page, [set(), [], None, time.monotonic()])
            its[0].add(call)
            self._of[call] = page
            if not self._start():
                self._news(json.dumps({"pc": call, "is": "fault", "why": "no call helper"}), call)
                return
        if self._of.get(call) != page:  # another page's call is none of its business
            return
        self._write(what)
        if what.get("do") == "close":
            self._end(call)

    def _write(self, what):
        if self._helper is not None:
            try:
                self._helper.stdin.write(json.dumps(what).encode() + b"\n")
                self._helper.stdin.flush()
            except OSError:
                self._stopped()

    def _news(self, line, call):
        its = self._pages.get(self._of.get(call))
        if its is None:
            return
        its[1].append(line)
        if len(its[1]) > MOST_WAITING:
            its[1] = [x for x in its[1] if '"is":"frame"' not in x]
        if its[2] is not None:
            answer, its[2], news, its[1] = its[2], None, its[1], []
            answer(f"[{','.join(news)}]")

    def _end(self, call):
        page = self._of.pop(call, None)
        its = self._pages.get(page)
        if its is not None:
            its[0].discard(call)
            if not its[0]:
                self._forget(page)
        if not self._of:
            self._stop()

    def _forget(self, page):
        its = self._pages.pop(page, None)
        if its is None:
            return
        for call in its[0]:
            self._write({"pc": call, "do": "close"})
            self._of.pop(call, None)
        if its[2] is not None:
            its[2]("null")
        if not self._of:
            self._stop()

    # -- the helper ------------------------------------------------------------

    def _start(self):
        if self._helper is not None:
            return True
        try:
            self._helper = subprocess.Popen([str(HELPER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={})
        except OSError:
            return False
        self._lines = Gio.DataInputStream.new(Gio.UnixInputStream.new(self._helper.stdout.fileno(), False)) if hasattr(Gio, "UnixInputStream") else None
        if self._lines is None:
            gi.require_version("GioUnix", "2.0")
            from gi.repository import GioUnix
            self._lines = Gio.DataInputStream.new(GioUnix.InputStream.new(self._helper.stdout.fileno(), False))
        self._lines.set_buffer_size(1 << 16)
        self._next(self._helper)
        self._timer = self._timer or GLib.timeout_add(LOOK_MS, self._look)
        return True

    def _next(self, helper):
        def read(stream, result):
            try:
                line, _n = stream.read_line_finish_utf8(result)
            except GLib.Error:
                line = None
            if helper is not self._helper:
                return
            if line is None:
                self._stopped()
                return
            try:
                call = json.loads(line)["pc"]
            except (ValueError, KeyError, TypeError):
                call = None
            if call is not None:
                self._news(line, call)
            self._next(helper)

        self._lines.read_line_async(GLib.PRIORITY_DEFAULT, None, read)

    def _look(self):
        for page in [p for p, its in self._pages.items() if its[2] is None and time.monotonic() - its[3] > SILENT_S]:
            self._forget(page)
        self._timer = self._timer if self._pages else 0
        return bool(self._pages)

    def _stopped(self):
        """It went by itself: the calls are over, and their pages are told."""
        self._helper = None
        for call in list(self._of):
            self._news(json.dumps({"pc": call, "is": "closed"}), call)
        self._of.clear()

    def _stop(self):
        helper, self._helper = self._helper, None
        if helper is not None:
            try:
                helper.stdin.close()
            except OSError:
                pass
            GLib.timeout_add(1000, lambda: helper.poll() is None and helper.kill() and False)
