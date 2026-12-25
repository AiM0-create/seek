"""seek://models: which language models are connected, and which one answers."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from . import plate  # noqa: E402
from .llm import SERVICES, SITES, Trouble  # noqa: E402
from .web import bare  # noqa: E402


class ModelsPage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        self.models = tab.window.app.models
        self.names = {}    # {service: [its models]}, asked for once a page
        self.adding = None  # the service whose key is being asked for
        self.said = ""
        self.busy = False
        self.body = plate.vbox("plate-column", 18)
        self.append(self.column(self.body))
        self.watch(self.models)
        self.connect("map", lambda *_: self.fill())

    def fill(self):
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)
        head = Gtk.Box(spacing=8)
        head.append(plate.label("Models", "plate-heading", hexpand=True))
        head.append(plate.pill("Ask About a Page", lambda: self.window.show_aside(True)))
        self.body.append(head)
        self.body.append(plate.label(
            "Connect a language model of your own, then choose Ask About This Page in a page's ⋮ menu (Ctrl+Shift+A). Nothing is sent "
            "until you ask. Then your question and the page's text go to the model in use, and nowhere else.",
            "plate-detail", wrap=True))
        on = self.models.services
        if on:
            self._card("Connected", *(self._connected(which) for which in on))
        if self.adding:
            self._card(f"Connect {SERVICES[self.adding].name}", *self._form(self.adding))
        if self.said:
            self.body.append(plate.label(self.said, "plate-detail", wrap=True))
        self._card("Connect", *(self._offer(k) for k in SERVICES if k not in on and k != self.adding))
        self._card("Use a subscription", *(plate.line(
            name, bare(url), (plate.pill("Open", lambda u=url: self.window.open_tab(u, after=self.tab)),)) for name, url in SITES))
        self.body.append(plate.label(
            "ChatGPT Plus, Claude Pro and other subscriptions work on the service's own site only, and not through a key. "
            "Seek can open the site beside the page you're reading.", "plate-detail", wrap=True))

    def _card(self, name, *rows):
        if rows:
            self.body.append(plate.label(name, "plate-group"))
            card = plate.vbox("plate-card")
            for r in rows:
                card.append(r)
            self.body.append(card)

    # -- connected ----------------------------------------------------------------------

    def _connected(self, which):
        m, now = self.models, self.models.model(which)
        names = self.names.get(which)
        if names is None:
            self._list(which)
        options = list(names or ())
        if now and now not in options:
            options.insert(0, now)
        if not now:
            options.insert(0, "")
        pick = plate.dropdown([(n, n or "Choose a model") for n in options], now, lambda n: n and m.set_model(which, n))
        pick.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        pick.set_enable_search(len(options) > 12)
        pick.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
        pick.set_size_request(210, -1)
        use = Gtk.CheckButton(active=m.use == which, valign=Gtk.Align.CENTER, tooltip_text="This one answers")
        use.update_property([Gtk.AccessibleProperty.LABEL], [f"{SERVICES[which].name} answers"])
        use.connect("toggled", lambda b: m.choose(which) if b.get_active() or m.use == which else None)
        if len(m.services) == 1:
            use.set_visible(False)
        detail = "On this computer" if which == "ollama" else bare(m.base(which)).split("/")[0]
        return plate.line(SERVICES[which].name, detail,
                          (pick, plate.door("user-trash-symbolic", "Disconnect, and forget the key", lambda: self._forget(which))), use)

    def _list(self, which):
        self.names[which] = []  # asked

        def got(names):
            if self.tab is None or self.tab.native is not self or which not in self.models.services:
                return
            if isinstance(names, Trouble):
                self.said = f"{SERVICES[which].name}: {names}"
            else:
                self.names[which] = names
            self.fill()

        self.models.names(which, got)

    def _forget(self, which):
        self.names.pop(which, None)
        self.said = ""
        self.models.forget(which)

    # -- connecting ------------------------------------------------------------------------

    def _offer(self, which):
        detail = {"ollama": "Free and private: the model runs on this computer",
                  "other": "Any address that speaks OpenAI's language: LM Studio, llama.cpp, vLLM and others"
                  }.get(which, "With a key from your account. The service charges for what you use")
        return plate.line(SERVICES[which].name, detail, (plate.pill("Connect", lambda: self.add(which)),))

    def add(self, which):
        self.said = ""
        if which == "ollama":
            self.adding = None
            self._connect(which, "", "")
            return
        self.adding = which
        self.fill()
        (self.at or self.key).grab_focus()

    def _form(self, which):
        s = SERVICES[which]
        self.key = Gtk.PasswordEntry(show_peek_icon=True, width_chars=30, valign=Gtk.Align.CENTER, sensitive=not self.busy)
        self.key.connect("activate", lambda _e: self.join())
        self.at = None
        if which == "other":
            self.at = Gtk.Entry(placeholder_text="http://localhost:1234/v1", width_chars=30, valign=Gtk.Align.CENTER)
            yield plate.line("Its address", "Up to /v1", (self.at,))
        yield plate.line("Key", "Only if it asks for one" if which == "other" else "Kept in this computer's keyring", (self.key,))
        ends = [plate.pill("Cancel", self._cancel), plate.pill("Connect", self.join, main=True)]
        if s.keys:
            ends.insert(0, plate.pill("Get a Key", lambda: self.window.open_tab(s.keys, after=self.tab)))
        yield plate.line("", "", ends)

    def _cancel(self):
        self.adding, self.said = None, ""
        self.fill()

    def join(self):
        if not self.busy:
            self._connect(self.adding, self.key.get_text(), self.at.get_text() if self.at else "")

    def _connect(self, which, key, at):
        self.busy = True

        def done(trouble):
            self.busy = False
            if self.tab is None or self.tab.native is not self:
                return
            if trouble is None:
                self.adding, self.said = None, ""
                self.names.pop(which, None)
                self.fill()
            else:  # what was typed stays
                self.said = str(trouble)
                self.window.toast(self.said)
                if which == "ollama":
                    self.said += ". It is free, from ollama.com" if "running" in self.said else ""
                    self.fill()

        self.models.connect(which, key, at, done)
