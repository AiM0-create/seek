"""The panel at the page's side: questions about the page, answered by the
model somebody connected (llm.py). What was said lives as long as the panel's
chat does and is never written down."""

import re

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import plate  # noqa: E402
from .llm import PAGE_MOST, PAGE_MOST_ELSE, SERVICES, SITES, Trouble, page_block  # noqa: E402
from .scalebin import cut  # noqa: E402
from .timer import Timer  # noqa: E402
from .web import bare  # noqa: E402

WIDTH = 340
SHOW_MS = 80  # an answer is drawn again this often while it comes
QUICK = (("Summarise", "Summarise this page in a few short points."),
         ("Explain simply", "Explain what this page says in simple words."))
READ = """(() => {
  const one = (what) => { const all = document.querySelectorAll(what); return all.length === 1 ? all[0].innerText : ""; };
  let text = one("#seek-reader") || one("article");
  if (text.length < 800) text = one("main, [role=main]");
  if (text.length < 800) text = document.body ? document.body.innerText : "";
  return text.replace(/[ \\t]+/g, " ").replace(/\\n\\s*\\n\\s*/g, "\\n\\n").trim().slice(0, %d);
})()"""


def _inline(text):
    """`code` and **bold** of one line that is escaped already."""
    parts = text.split("`")
    if len(parts) % 2 == 0:
        parts[-2:] = ["`".join(parts[-2:])]
    return "".join(f"<tt>{p}</tt>" if i % 2 else re.sub(r"\*\*(\S(?:.*?\S)?)\*\*", r"<b>\1</b>", p)
                   for i, p in enumerate(parts))


def markup(text):
    """The marks models write with, as Pango's. Everything else, an address
    too, stays the plain text it is: an answer has nothing to press."""
    out, code = [], False
    for line in GLib.markup_escape_text(text.replace("\0", "")).split("\n"):
        if line.lstrip().startswith("```"):
            code = not code
        elif code:
            out.append(f"<tt>{line}</tt>")
        elif m := re.match(r"#{1,6}\s+(.*)", line):
            out.append(f"<b>{m[1].replace('**', '')}</b>")
        elif m := re.match(r"(\s*)[-*]\s+(.*)", line):
            out.append(f"{m[1]}• {_inline(m[2])}")
        else:
            out.append(_inline(line))
    return "\n".join(out)


def words(css, text=""):
    w = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True)
    w.add_css_class(css)
    return w


class Aside(Gtk.Box):
    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        plate.load_css()
        self.add_css_class("plate")
        self.add_css_class("aside")
        self.set_size_request(WIDTH, -1)
        self.set_hexpand(False)
        self.window = window
        self.models = window.app.models
        self.turns = []     # [(role, text)], as the model is sent them
        self._given = None  # the page text it has already
        self._halt = None   # stops the answer that is coming
        self._answer, self._label = "", None
        self._draw = Timer()

        head = Gtk.Box(spacing=2)
        head.add_css_class("aside-head")
        self.name = plate.label("", "plate-title", hexpand=True)
        head.append(self.name)
        self.fresh = plate.door("document-new-symbolic", "Start again", self.clear)
        for door in (self.fresh,
                     plate.door("preferences-system-symbolic", "Models", lambda: self.window.open_page("models")),
                     plate.door("window-close-symbolic", "Close (Ctrl+Shift+A)", lambda: self.window.show_aside(False))):
            head.append(door)
        self.append(head)

        self.talk = plate.vbox("aside-talk", 12)
        self.scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=self.talk)
        self.append(self.scroller)
        self._low = True  # at the end: it stays there as an answer grows
        across = self.scroller.get_vadjustment()
        self._across = [across.connect("value-changed", self._scrolled),
                        across.connect("changed", lambda a: self._low and a.set_value(a.get_upper()))]

        self.foot = plate.vbox("aside-foot", 8)
        self.quick = Gtk.Box(spacing=6)
        for text, question in QUICK:
            self.quick.append(plate.pill(text, lambda q=question: self.ask(q, page=True)))
        self.foot.append(self.quick)
        self.entry = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        self.entry.update_property([Gtk.AccessibleProperty.LABEL], ["Your question"])
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._key)
        self.entry.add_controller(keys)
        field = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                   max_content_height=140, min_content_height=44, child=self.entry)
        field.add_css_class("aside-entry")
        self.foot.append(field)
        row = Gtk.Box(spacing=8)
        self.with_page = Gtk.CheckButton(label="With this page", active=not window.profile.private, hexpand=True)
        self.with_page.set_tooltip_text("The text of the page in front goes with your question")
        row.append(self.with_page)
        self.send = plate.pill("Ask", self._send, main=True)
        row.append(self.send)
        self.foot.append(row)
        self.where = plate.label("", "plate-detail", wrap=True, max_width_chars=40)
        self.foot.append(self.where)
        self.append(self.foot)
        self.models.watchers.append(self.fill)
        self.fill()

    # -- what it shows ---------------------------------------------------------------

    def fill(self):
        """Which model answers, or how to get one."""
        which = self.models.use
        model = self.models.model(which) if which else ""
        ready = bool(model)
        at = bare(self.models.base(which)).split("/")[0].split(":")[0] if which else ""
        self.name.set_label(f"{SERVICES[which].name} · {model}" if ready else "Ask")
        self.name.set_tooltip_text(model or None)
        self.foot.set_visible(ready)
        self.fresh.set_visible(ready)
        self.where.set_label("" if not ready else "It stays on this computer." if at in ("127.0.0.1", "localhost", "[")
                             else f"Your question goes to {at}, with the page's text if ticked.")
        if not self.turns and self._halt is None:
            self._welcome(ready, which)

    def _empty(self):
        while (child := self.talk.get_first_child()) is not None:
            self.talk.remove(child)

    def _welcome(self, ready, which):
        self._empty()
        if ready:
            self.talk.append(plate.label("Ask about the page you're on, or anything else.", "plate-detail", wrap=True))
        else:
            self.talk.append(plate.label("Choose a model" if which else "Connect a model", "plate-title"))
            self.talk.append(plate.label(
                f"{SERVICES[which].name} is connected. Choose which of its models answers." if which else
                "One on your own computer with Ollama, or a service you have a key for. Nothing is sent until you ask.",
                "plate-detail", wrap=True))
            b = plate.pill("Open Models", lambda: self.window.open_page("models"), main=True)
            b.set_halign(Gtk.Align.START)
            self.talk.append(b)
        self.talk.append(plate.label("Or use a subscription", "plate-group", margin_top=10))
        self.talk.append(plate.label("ChatGPT Plus, Claude Pro and the like work on their own site only. Seek opens it "
                                     "beside your page, signed in as you.", "plate-detail", wrap=True))
        sites = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=6, max_children_per_line=3)
        for name, url in SITES:
            sites.append(plate.pill(name, lambda u=url: self.open_site(u)))
        self.talk.append(sites)
        copy = plate.pill("Copy This Page's Text", self.copy_page)
        copy.set_halign(Gtk.Align.START)
        self.talk.append(copy)

    def open_site(self, url):
        w = self.window
        if w.active is None:
            w.open_tab(url)
        else:
            w.open_beside(url, w.active)
        w.show_aside(False)

    def copy_page(self):
        def got(text, *_):
            if text:
                self.get_clipboard().set(text)
            self.window.toast("Page text copied" if text else "There is no page to copy")

        self._read(PAGE_MOST_ELSE, got)

    def _scrolled(self, a):
        self._low = a.get_value() + a.get_page_size() >= a.get_upper() - 24

    def clear(self):
        self.stop()
        self.turns, self._given = [], None
        self.fill()
        self.entry.grab_focus()

    def focus(self):
        if self.foot.get_visible():
            self.entry.grab_focus()

    # -- asking ------------------------------------------------------------------------

    def _key(self, _c, keyval, _code, state):
        if keyval == Gdk.KEY_Escape:
            self.window.show_aside(False)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            if self._halt is None:
                self._send()
            return True
        return False

    def _send(self):
        if self._halt is not None:
            self.stop()
            return
        b = self.entry.get_buffer()
        text = b.get_text(b.get_start_iter(), b.get_end_iter(), False).strip()
        if text:
            b.set_text("")
            self.ask(text, self.with_page.get_active())

    def _read(self, most, then):
        """then(the text of the page in front, whether it was cut, its title, its address)."""
        tab = self.window.page_tab()
        if tab is None or tab.view is None or not tab.url.startswith(("http://", "https://", "file://")):
            then("", False, "", "")
            return
        # Now: another tab may be in front by the time its text is here.
        title, url = tab.title or "", bare(tab.url)

        def done(val):
            text = val.to_string() if val is not None and val.is_string() else ""
            then(text[:most], len(text) > most, title, url)

        tab.run(READ % (2 * most + 2), done)

    def ask(self, question, page):
        if self._halt is not None:
            return
        if not self.turns:
            self._empty()
        asked = words("aside-asked", question)
        about = plate.label("", "plate-detail", visible=False)
        self._label = words("aside-answer", "…")
        for w in (asked, about, self._label):
            self.talk.append(w)
        self._low = True
        self._busy(True)
        live = [True]
        halt = [lambda: None]

        def stop():
            live[0] = False
            halt[0]()

        self._halt = stop
        self._answer = ""

        def go(text, cut, title, url):
            if not live[0]:
                return
            sent = question
            if text:
                about.set_label((title or url) + (" · only its first part, it is long" if cut else ""))
                about.set_visible(True)
                if text != self._given:
                    self._given = text
                    # Where it is, without what follows a ?: that can be a way in.
                    sent = page_block(title, url.split("?")[0].split("#")[0], text + ("\n\n[The page goes on.]" if cut else "")) + question
            elif page:
                about.set_label("There was no page text to send")
                about.set_visible(True)
            self.turns.append(("user", sent))
            halt[0] = self.models.ask(list(self.turns), self._more, lambda what: live[0] and self._over(what, question))

        if page:
            self._read(PAGE_MOST.get(self.models.use, PAGE_MOST_ELSE), go)
        else:
            go("", False, "", "")

    def _busy(self, on):
        self.send.set_label("Stop" if on else "Ask")
        self.quick.set_sensitive(not on)

    def _more(self, text):
        self._answer += text
        if not self._draw.running:
            self._draw.start(SHOW_MS, self._show)

    def _show(self):
        self._label.set_markup(markup(self._answer.strip()) or "…")

    def _over(self, what, question):
        """The answer is there, or as much of it as there will be. what: a note, or the Trouble."""
        self._draw.stop()
        self._halt = None
        self._busy(False)
        if self._answer.strip():
            self._show()
            self.turns.append(("assistant", self._answer))
        else:
            self._label.set_label("")
            self._label.set_visible(False)
            what = what or "No answer came"
            if self.turns and self.turns[-1][0] == "user":
                if self.turns.pop()[1] != question:
                    self._given = None  # the page went with it
                b = self.entry.get_buffer()
                if not b.get_char_count() and isinstance(what, Trouble):
                    b.set_text(question)  # to be asked again
        if what:
            self.talk.append(words("aside-note", str(what)))

    def stop(self):
        if self._halt is not None:
            halt = self._halt
            halt()
            self._over("Stopped", "")

    def gone(self):
        """The window is closing."""
        if self.window is None:
            return
        if self._halt is not None:
            self._halt()
        self._draw.stop()
        if self.fill in self.models.watchers:
            self.models.watchers.remove(self.fill)
        for handler in self._across:  # an adjustment is no widget: cut() doesn't reach it
            self.scroller.get_vadjustment().disconnect(handler)
        cut(self)
        self.window = None
