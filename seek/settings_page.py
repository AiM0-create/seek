"""seek://settings: a rail of sections with one pill that glides between
them, a field that finds a setting by any word, and rows made from SECTIONS."""


import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import __version__, ease, folders, folders_card, memory, motion, news, plate, storage  # noqa: E402
from .names import display  # noqa: E402
from .settings_index import find, text_of  # noqa: E402

ROW = 30       # a section in the rail
SLEEP = [0, 5, 10, 15, 30, 60, 120, 240]
RECENT = [0, 200, 300, 500, 1000, 2000, 4000]
SHARE = [0, 10, 15, 25, 50]
REFRESH = [1, 2, 4, 7, 14]
CLOSE = [0, 12, 24, 168, 720]
SMALLEST = [0, 10, 12, 14, 16, 18, 20, 24]  # px
DESKTOP_ID = "seek.desktop"  # install.sh


class Row:
    """One setting. control(page) makes its widget; detail may be a function
    of the page; needs is (function of the settings, the reason shown when
    it says no)."""

    def __init__(self, title, detail, control, also="", needs=None, advanced=False):
        self.title, self.detail, self.control = title, detail, control
        self.also, self.needs, self.advanced = also, needs, advanced

    def name(self):
        """What it is called, and what else people call it."""
        return text_of(self.title, self.also)

    def words(self, section, group):
        return text_of(self.title, self.detail if isinstance(self.detail, str) else "", self.also, section, group)


def _restart_for_camera(page, on):
    from . import web
    if on != web.camera:
        page.app.ask_restart(f"The camera is switched {'on' if on else 'off'}")


def toggle(key, then=None):
    def control(page):
        def changed(on):
            page.settings[key] = on
            if then:
                then(page, on)
            page.refresh()

        return plate.switch(page.settings[key], changed)

    return control


def _calls(page):
    def changed(on):
        page.settings["calls"] = "ask" if on else "here"  # and "away" once the first was agreed to (calls.py)

    return plate.switch(page.settings["calls"] != "here", changed)


def choice(kind, key, options, then=None):
    def control(page):
        def changed(value):
            page.settings[key] = value
            if then:
                then(page, value)
            page.refresh()

        now = page.settings[key]
        extra = [] if now in [v for v, _t in options] else [(now, "Custom")]
        return kind(list(options) + extra, now, changed)

    return control


def stepper(key, values, text, then=None):
    def control(page):
        def changed(value):
            page.settings[key] = value
            if then:
                then(page, value)
            page.refresh()

        return plate.steps(values, page.settings[key], storage.DEFAULT_SETTINGS[key], text, changed)

    return control


def button(text, fn, main=False):
    return lambda page: plate.pill(text, lambda: fn(page), main)


def minutes(n):
    if n == 0:
        return "Never"
    if n < 60 or n % 60:
        return f"{n} min"
    return f"{n // 60} hour" + ("s" if n > 60 else "")


def recent(n):
    return (f"{n} MB" if n < 1000 else f"{n // 1000} GB") if n else "All of them"


def smallest(n):
    return f"{n} px" if n else "As the page has it"


def share(n):
    return f"{n}% · {memory.allowed_mb(n) / 1024:.1f} GB" if n else "No limit"


def hours(n):
    return {0: "Never", 12: "12 hours", 24: "A day", 168: "A week", 720: "A month"}.get(n) or f"{n} hours"


def days(n):
    return "Every day" if n == 1 else f"{n} days"


def _set_side(page, side):
    for w in page.app.windows:
        w.set_column_side(side)


def _default_app():
    return next((a for a in Gio.AppInfo.get_all() if a.get_id() == DESKTOP_ID), None)


def _is_default():
    now = Gio.AppInfo.get_default_for_uri_scheme("https")
    return now is not None and now.get_id() == DESKTOP_ID


def _default_detail(_page):
    if _is_default():
        return "Seek opens links from other apps"
    return "Links from other apps open in Seek" if _default_app() else "Install Seek first, with ./install.sh"


def _make_default(page):
    app = _default_app()
    if app is None:
        page.window.toast("Seek isn't installed yet: run ./install.sh")
        return
    try:
        for kind in ("x-scheme-handler/http", "x-scheme-handler/https", "text/html"):
            app.set_as_default_for_type(kind)
    except GLib.Error as e:
        page.window.toast(f"Couldn't make Seek the default: {e.message}")
    page.refresh()


def _choose_folder(page):
    def chosen(path):
        page.settings["downloads_folder"] = path
        page.refresh()

    folders_card.choose(page.window, "Save downloads in", page.app.downloads.folder(), chosen)


def _site_folders(page):
    of = folders.rules(page.settings)
    if not of:
        return "Always save what comes from a site in a folder you choose"
    shown = [f"{display(host)} in {folders.short(folder)}" for host, folder in list(of.items())[:2]]
    return ", ".join(shown) + (f", and {len(of) - 2} more" if len(of) > 2 else "")


def _ease(key):
    return lambda page, _v: ease.apply(page.app, key)


def _clear_history(page):
    plate.sure(page.window, "Clear all history?", "Every page you've visited is forgotten. This can't be undone.",
              "Clear", lambda: page.app.clear_history(page.tab.profile))


def _update_lists(page):
    page.app.shield.refresh()
    page.window.toast("Updating filter lists…")


BLOCKING = (lambda s: s["block_ads"], "Only while ads are blocked")

SECTIONS = [
    ("General", "preferences-system-symbolic", [
        ("Search", [
            Row("Search with", "Where words typed in the address field go", choice(
                plate.dropdown, "search_engine",
                [(k, {"duckduckgo": "DuckDuckGo"}.get(k, k.title())) for k in storage.SEARCH_ENGINES]),
                "search engine default google brave duckduckgo startpage kagi"),
        ]),
        ("Starting", [
            Row("Open the tabs from last time", "And stay signed in to their sites. Off, Seek starts with an empty window",
                toggle("restore_session"), "restore session startup start reopen windows homepage home page"),
            Row("Open video calls in your other browser", "Seek can't make calls yet, so a Meet, Zoom or Teams link goes there. It asks the first time",
                _calls,
                "google meet zoom teams webex camera microphone webrtc"),
            Row("Default browser", _default_detail, button("Make Default", _make_default), "links other apps open system"),
        ]),
        ("Coming from another browser", [
            Row("Bring things over", "Bookmarks, history and open tabs from Brave, Chrome, Edge or Chromium",
                button("Open", lambda page: page.away("import")), "import bookmarks migrate transfer chrome brave edge"),
        ]),
        ("Your other computers", [
            Row("Sync", "Bookmarks, history and settings, through a folder you share between them already. Encrypted, with no "
                "account", button("Open", lambda page: page.away("sync")),
                "synchronise account google drive dropbox nextcloud syncthing devices profile cloud"),
        ]),
        ("Language models", [
            Row("Ask about a page", "Connect Ollama, Claude, OpenAI, Gemini or another model of your own. A page's ⋮ menu asks it (Ctrl+Shift+A)",
                button("Open", lambda page: page.away("models")),
                "ai llm chatgpt gpt claude gemini ollama assistant summarise api key subscription"),
        ]),
        ("Files", [
            Row("Save downloads in", lambda page: folders.short(page.app.downloads.folder()), button("Choose…", _choose_folder),
                "downloads download folder location directory"),
            Row("Sort them by type", "Into Pictures, Videos, Music, Documents, Archives and Apps, inside that folder",
                toggle("downloads_by_kind"), "group kind smart organise images files downloads"),
            Row("Folders for sites", _site_folders, button("Manage…", lambda page: folders_card.manage(page.window)),
                "downloads per site website default folder smart group organise"),
        ]),
    ]),
    ("Appearance", "applications-graphics-symbolic", [
        ("Look", [
            Row("Theme", "Light or dark, or whichever the desktop uses", choice(
                plate.segmented, "theme", [("system", "Auto"), ("light", "Light"), ("dark", "Dark")],
                lambda page, _v: page.app.apply_theme()), "colour color light dark night mode system"),
            Row("Glass", "The frame round the page is frosted glass, with your wallpaper soft behind it",
                toggle("glass", lambda page, _on: page.app.show_glass()), "liquid frosted transparent translucent blur mica"),
            Row("Glass strength", "How much of the wallpaper comes through", stepper(
                "glass_strength", list(range(10, 101, 10)), "{}%".format), "liquid frosted transparent translucent blur opacity",
                needs=(lambda s: s["glass"], "Turn on Glass first")),
            Row("Darken light pages", "While Seek is dark, sites with no dark look of their own get one. "
                "Ctrl+Shift+L switches the site you're on", toggle("darken_pages", lambda page, _on: page.app.dusk.refresh()),
                "dark mode night dusk black websites"),
            Row("Tab position", "Ctrl+S hides the tabs", choice(plate.segmented, "sidebar_side", [("left", "Left"), ("right", "Right"), ("top", "Top"),
                                                                        ("bottom", "Bottom")], _set_side),
                "where the tabs are bar sidebar column move side left right top bottom strip vertical horizontal fold hide collapse"),
            Row("Address bar above the page", "Back, forward, reload, the address and the page's menu. Off, Ctrl+L or Ctrl+T "
                "brings the address, and the main menu brings the bar back", toggle("show_address", lambda page, on: page.app.set_address_bar(on)),
                "search bar toolbar url navigation back forward reload refresh buttons top"),
            Row("Bookmarks bar above the page", "The bookmarks in no folder, and the folders. Ctrl+Shift+B",
                toggle("bookmarks_bar", lambda page, on: page.app.set_marks_bar(on)), "favourites favorites toolbar"),
        ]),
        ("Advanced", [
            Row("Smooth wheel scrolling", "Each notch of a mouse wheel glides. Uses more of the processor",
                toggle("smooth_scrolling", lambda page, on: page.app.web_settings.set_enable_smooth_scrolling(on)),
                "mouse animation cpu", advanced=True),
        ]),
    ]),
    ("Tabs", "view-paged-symbolic", [
        ("Memory", [
            Row("Put unused tabs to sleep after", "A sleeping tab gives its memory back and opens where you left it. "
                "Tabs playing sound, in a call or with something typed in them stay awake",
                stepper("sleep_after_minutes", SLEEP, minutes), "suspend discard ram idle background minutes"),
            Row("Keep recent pages ready, up to", "While open pages hold more than this, the ones you left over 2 minutes ago sleep "
                "early. The page you were on before this one stays, and so does any still doing something",
                stepper("pages_recent_mb", RECENT, recent), "memory saver ram working set light"),
            Row("Memory open pages may use", "Past it, the tabs unused longest sleep early, until the rest fit. A tab used in "
                "the last 5 minutes stays, and so does any the row above keeps awake",
                stepper("pages_memory_percent", SHARE, share), "limit ram cap gigabytes"),
            Row("Show a tab's memory", "Rest the pointer on a tab, and its name gives way to what its page holds",
                toggle("tab_memory"), "ram usage hover megabytes"),
            Row("What each tab uses", "Every open page, the heaviest first, to put to sleep or close",
                button("Open", lambda page: page.away("memory")), "ram usage task manager heavy"),
        ]),
        ("Spaces", [
            Row("Spaces", "Rows of tabs that take turns in the column, each with its own sign-ins if you like. Swipe sideways "
                "over the tabs, or Ctrl+Alt+1 to 9", button("Open", lambda page: page.away("spaces")),
                "profiles workspaces accounts containers work personal"),
        ]),
        ("Groups", [
            Row("Group links with their page", "A link opened behind the page you're on goes in a group with it, named after "
                "the site", toggle("group_links"), "ctrl click middle tab groups automatic"),
            Row("Group tabs by site", "Once, for the tabs open now. Also in the menu, or Ctrl+Alt+S",
                button("Group", lambda page: page.window.group_by_site()), "sort organise organize tidy smart automatic"),
        ]),
        ("Tidying up", [
            Row("Close tabs left alone for", "Pinned tabs, tabs playing sound and tabs with something typed in them stay",
                stepper("close_after_hours", CLOSE, hours), "archive auto close old unused"),
            Row("Closed tabs", "The ones Seek closed, kept for 30 days",
                button("Open", lambda page: page.away("closed")), "archive reopen"),
        ]),
    ]),
    ("Browsing", "web-browser-symbolic", [
        ("Links", [
            Row("Links from other apps in a small window", "Keep moves the page to the main window. Off, they open as tabs",
                toggle("little_window"), "little external mail popup"),
            Row("Show where a link goes", "At the foot of the page, while the pointer is on it", toggle("status_line"),
                "status bar hover url preview"),
            Row("Peek with Shift-click", "Opens a link in a panel over the page. Off, it opens in a new tab in front",
                toggle("peek"), "preview panel"),
        ]),
    ]),
    ("Privacy", "security-high-symbolic", [
        ("Blocking", [
            Row("Block ads, trackers and cookie notices", "With the lists Brave uses. Pages already open change when "
                "they're reloaded. For one site only, use its site card (Ctrl+I)",
                toggle("block_ads"), "adblock shield ublock easylist adverts banners"),
            Row("Filter lists", lambda page: page.app.shield.status, button("Update Now", _update_lists),
                "adblock refresh easylist", BLOCKING),
        ]),
        ("Connections", [
            Row("Ask for https first", "The plain http page opens only when a site has no secure one",
                toggle("https_first"), "encrypted secure tls ssl http"),
            Row("Let sites ask for the camera", "Each site asks first, and nothing opens before you say yes. Off, no page can reach "
                "it at all. Counts once Seek has started again", toggle("camera", _restart_for_camera), "webcam video permission microphone photo"),
            Row("Block third-party cookies", "Cookies from sites other than the one you're on",
                toggle("block_third_party_cookies", lambda page, _on: page.app.apply_cookies()), "tracking"),
        ]),
        ("Passwords", [
            Row("Offer your accounts in sign-in forms", "Nothing is filled until you pick one",
                toggle("fill_passwords"), "autofill login username"),
            Row("Offer to save passwords", "Kept in the desktop's keyring. Never asked in a private window",
                toggle("save_passwords"), "remember login keyring"),
            Row("Suggest strong passwords", "On sign-up forms. A password Seek makes is kept as you send the form, so it needs "
                "the offer to save, above", toggle("suggest_passwords"), "generate random new sign up"),
            Row("Your passwords", "Every account Seek keeps", button("Open", lambda page: page.away("passwords")),
                "logins accounts manager"),
        ]),
        ("What Seek remembers", [
            Row("History", "Kept on this computer only", button("Clear…", _clear_history), "clear delete erase forget browsing visited"),
            Row("Cookies and site data", "Clearing them signs you out of every site",
                button("Clear…", lambda page: page.app.clear_site_data()), "clear delete log sign out storage cache"),
        ]),
        ("Advanced", [
            Row("Update filter lists every", "They're downloaded in the background",
                stepper("adblock_refresh_days", REFRESH, days), "adblock refresh days", BLOCKING, advanced=True),
        ]),
    ]),
    ("Accessibility", "preferences-desktop-accessibility-symbolic", [
        ("Seeing", [
            Row("Colour blindness", "Moves the colours that look alike apart, in Seek and in every page. Menus keep theirs",
                choice(plate.dropdown, "colour_help", [
                    ("off", "Off"), ("red", "Red looks dark (protan)"), ("green", "Red and green look alike (deutan)"),
                    ("blue", "Blue and yellow (tritan)"), ("grey", "No colour at all")], _ease("colour_help")),
                "color blind colorblind daltonism protanopia deuteranopia tritanopia greyscale grayscale filter"),
            Row("Smallest text on pages", "Smaller letters are drawn at this size. To make one site bigger, Ctrl++",
                stepper("smallest_text", SMALLEST, smallest, _ease("smallest_text")), "font size larger bigger letters zoom"),
            Row("Underline links", "On every page, so colour isn't all that tells a link", toggle(
                "underline_links", _ease("underline_links")), "colour color blind"),
            Row("Stronger contrast", "Darker words and lines in Seek itself", toggle(
                "strong_contrast", _ease("strong_contrast")), "high contrast low vision grey"),
        ]),
        ("Motion", [
            Row("Less motion", "Nothing slides or springs, and pages are asked to keep still too. Off, Seek does as the desktop does",
                toggle("less_motion", _ease("less_motion")), "reduce animations motion effects dizzy vestibular"),
        ]),
    ]),
    ("Keyboard & Mouse", "input-keyboard-symbolic", [
        ("Keyboard", [
            Row("Keyboard shortcuts", "Every key Seek listens for (Ctrl+?)",
                button("Show", lambda page: page.window.show_shortcuts()), "keys hotkeys bindings"),
        ]),
    ]),
    ("About", "help-about-symbolic", [
        ("Seek", [
            Row(f"Seek {__version__}", "A small browser for Linux, on WebKitGTK",
                button("What's New", lambda page: news.show(page.window)), "version update release"),
            Row("Made from", "Search by Office Commun (MIT), Brave's adblock-rust (MPL 2.0) and the EasyList and "
                "uBlock Origin filter lists", lambda _page: None, "licence license credits open source"),
        ]),
    ]),
]


class SettingsPage(plate.Page):
    def __init__(self, tab):
        super().__init__(tab)
        self.settings = self.app.settings
        part = tab.url.rpartition("/")[2].lower()  # seek://settings/privacy
        self.section = next((i for i, (name, *_) in enumerate(SECTIONS) if self._part(name) == part), 0)
        self.live = []  # [(Row, its widget, its control)] on show now
        self.index = [(i, group, row, row.words(name, group))
                      for i, (name, _icon, groups) in enumerate(SECTIONS) for group, rows in groups for row in rows]
        split = Gtk.Box(vexpand=True)
        split.append(self._rail())
        self.body = plate.vbox("plate-column", 18)
        self.scroller = self.column(self.body, 600)
        split.append(self.scroller)
        self.append(split)
        self.connect("map", lambda *_: self.show_section(self.section) if not self.find.get_text() else self.search())
        self.app.shield.on_status = lambda _t: self.refresh() if self.get_mapped() else None

    @staticmethod
    def _part(name):
        return "".join(c for c in name.lower() if c.isalpha())

    def spot(self):
        return f"seek://settings/{self._part(SECTIONS[self.section][0])}"

    def away(self, page):
        """To one of Seek's other pages, once the press is over: its button goes with this page."""
        GLib.idle_add(lambda: self.tab.native is self and self.window.open_page(page) and False)

    def gone(self):
        self.app.shield.on_status = lambda _t: None
        super().gone()

    # -- the rail ----------------------------------------------------------------

    def _rail(self):
        rail = plate.vbox("plate-rail")
        rail.set_size_request(196, -1)
        self.find = plate.hunt("Find a setting", lambda _t: self.search())
        rail.append(self.find)
        self.chosen = Gtk.Box(valign=Gtk.Align.START, height_request=ROW, margin_top=self.section * (ROW + 2))
        self.chosen.add_css_class("chosen")
        self.buttons, self.counts = [], []
        names = plate.vbox(spacing=2)
        for i, (name, icon, _groups) in enumerate(SECTIONS):
            b = Gtk.Button()
            b.add_css_class("section")
            box = Gtk.Box(spacing=8)
            box.append(Gtk.Image.new_from_icon_name(icon))
            box.append(Gtk.Label(label=name, xalign=0, hexpand=True))
            count = plate.label("", "count")
            box.append(count)
            b.set_child(box)
            b.connect("clicked", lambda _b, i=i: self.go(i))
            names.append(b)
            self.buttons.append(b)
            self.counts.append(count)
        over = Gtk.Overlay(child=self.chosen)
        over.add_overlay(names)
        over.set_measure_overlay(names, True)
        rail.append(over)
        return rail

    def go(self, i):
        self.find.set_text("")
        self._uncount()
        glide = self.chosen.get_visible() and i != self.section
        self.chosen.set_visible(True)
        y = i * (ROW + 2)
        if glide:
            anim = motion.animate(self.chosen, motion.prop(self.chosen, "margin-top"), y, "glide")
            if isinstance(anim, Adw.SpringAnimation):
                anim.set_clamp(y == 0)  # a margin can't go below 0
        else:
            motion.cancel(self.chosen, "margin-top")
            self.chosen.set_margin_top(y)
        self.show_section(i)

    def _uncount(self):
        for b, c in zip(self.buttons, self.counts):
            b.remove_css_class("none")
            c.set_label("")

    # -- the rows ------------------------------------------------------------------

    def _clear(self):
        self.live = []
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)
        self.scroller.get_vadjustment().set_value(0)

    def show_section(self, i):
        self.section = i
        self._clear()
        name, _icon, groups = SECTIONS[i]
        self.body.append(plate.label(name, "plate-heading"))
        for group, rows in groups:
            if rows[0].advanced:
                self._fold(rows)
            else:
                self.body.append(self._group(group, rows))
        self.refresh()

    def _group(self, name, rows):
        box = plate.vbox(spacing=6)
        if name:
            box.append(plate.label(name, "plate-group"))
        card = plate.vbox("plate-card")
        for row in rows:
            card.append(self._line(row))
        box.append(card)
        return box

    def _fold(self, rows):
        shown = Gtk.Revealer(child=self._group("", rows))
        shown.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        arrow = Gtk.Image.new_from_icon_name("pan-end-symbolic")
        inside = Gtk.Box(spacing=4)
        inside.append(arrow)
        inside.append(Gtk.Label(label="Advanced"))
        b = Gtk.Button(child=inside, halign=Gtk.Align.START)
        b.add_css_class("advanced")

        def toggle_fold(_b):
            on = not shown.get_reveal_child()
            shown.set_reveal_child(on)
            arrow.set_from_icon_name("pan-down-symbolic" if on else "pan-end-symbolic")

        b.connect("clicked", toggle_fold)
        box = plate.vbox(spacing=4)
        box.append(b)
        box.append(shown)
        self.body.append(box)

    def _line(self, row):
        control = row.control(self)
        w = plate.line(row.title, " ", (control,) if control else ())
        if control is not None:
            control.update_property([Gtk.AccessibleProperty.LABEL], [row.title])
        self.live.append((row, w, control))
        return w

    def refresh(self):
        """After any change: details that say how things are, and rows that
        depend on another."""
        for row, w, control in self.live:
            detail = row.detail(self) if callable(row.detail) else row.detail
            ok = row.needs is None or row.needs[0](self.settings)
            w.detail.set_label(detail if ok else row.needs[1])
            (w.remove_css_class if ok else w.add_css_class)("dimmed")
            if control is not None:
                control.set_sensitive(ok)

    # -- finding one -------------------------------------------------------------------

    def search(self):
        text = self.find.get_text().strip()
        if not text:
            if not self.chosen.get_visible():  # else a section is on show already: the empty field says so too
                self.go(self.section)
            return
        self.chosen.set_visible(False)
        self._clear()
        self.body.append(plate.label("Settings", "plate-heading"))
        found = {}
        for at in find([words for *_, words in self.index], text):
            i, _group, row, _words = self.index[at]
            found.setdefault(i, []).append(row)
        for i, (name, _icon, _groups) in enumerate(SECTIONS):
            n = len(found.get(i, ()))
            self.counts[i].set_label(str(n) if n else "")
            (self.buttons[i].remove_css_class if n else self.buttons[i].add_css_class)("none")
            if n:
                self.body.append(self._group(name, found[i]))
        if not found:
            self.body.append(plate.label(f"No setting matches “{text}”", "plate-nothing"))
        self.refresh()
