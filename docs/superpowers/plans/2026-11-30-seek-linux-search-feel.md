# Seek for Linux: Search's look and feel — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move Seek from GTK 3 to GTK 4 + libadwaita + WebKitGTK 6.0, with Search's layout, colours, sizes and spring motion, keeping every current feature.

**Architecture:** The 1,400-line `seek/app.py` is split into focused modules: web plumbing, tab, column, field, peek, window, app. Motion goes through one module (`motion.py`) that turns Search's spring numbers into `Adw.SpringAnimation`s targeting widget properties, so frames are computed in C. Pure logic gets `unittest` tests. Everything else is checked by the GUI harness (`tests/drive.py`), which drives a real window.

**Tech Stack:** Python 3, PyGObject, GTK 4.22, libadwaita 1.9, WebKitGTK 6.0 (2.52), Brave's adblock-rust via the existing `seek-adblock` tool, stdlib `unittest`. pytest is not installed, so it isn't used.

**Spec:** `docs/superpowers/specs/2026-11-30-seek-linux-search-feel-design.md`. Read it first; the tables of colours, sizes and springs there are the source of every value below.

## Global Constraints

- Points carry over to GTK pixels one to one. No scaling.
- Colours: light/dark grey pairs exactly as in the spec's colour table (ground 1.0/0.11, frame 0.955/0.075, ink 0.09/0.93, muted 0.55/0.58, faint 0.83/0.32, hairline 0.91/0.20, wash 0.937/0.175, hover 0.965/0.15).
- Sizes: column 232 default, 176–440; row 28 high, title 12.5 pt, 2 between rows, radius 9; pin 30×30; card gap 8, radius 10; field 560 wide.
- Springs (mass 1, stiffness = (2π/response)²):
  - glide: 0.34 / 0.82
  - settle: 0.30 / 0.86
  - press: 0.22 / 0.9
  - column out: 0.14 / 0.86
  - column in: 0.13 / 1.0
- Timed animations: quick, ease-out 0.14 s; light, ease-out 0.16 s (replaces springs in power-saver mode).
- No header bar anywhere in the browser window. Dialogs stay standard Adwaita.
- No new dependency except `gir1.2-webkit-6.0`. Until the user installs it, development runs with `GI_TYPELIB_PATH` pointed at the unpacked typelibs in the scratchpad (`$SCRATCH/wk6/root/usr/lib/x86_64-linux-gnu/girepository-1.0`); `tests/run.sh` honours an existing `GI_TYPELIB_PATH`.
- Launch: window shown in ≤ 0.70 s. GTK 3 baseline measured on this machine: 0.66–0.70 s.
- No frame gap over 20 ms during glide or fold.
- Nothing is committed unless the user asks. There are no commit steps; `linux/` is not a git repository.

## Review Focus

1. **A column with many tabs (60+), scrolled.** The highlight must sit exactly on the selected row after scrolling, and selecting an off-screen row scrolls it into view first. *Test: Task 4 `many_tabs_highlight`.*
2. **A session saved by the GTK 3 version.** Its base64 WebKit session state (same engine, WebKit 2.52) must restore. A state that doesn't decode falls back to the URL and never crashes. *Test: Task 3 `test_old_session_record_restores` and Task 9 `restore_from_gtk3_session`.*
3. **Fold during full-screen video or with the field open.** The column must not slide out while the page is full screen. The field stays usable with the column folded. *Test: Task 5 `fold_ignores_edge_in_fullscreen`.*
4. **Power-saver or Reduce animation switched on mid-use.** It is read at the moment each animation starts, so the next movement follows it. *Test: Task 2 `test_params_follow_switches_live`.*
5. **A Peek link that opens a popup, a download or a new window.** A popup becomes a real tab, a download downloads, and the peek stays open in both cases. *Test: Task 7 `peek_popup_becomes_tab`.*

---

## File structure

| File | Responsibility |
|---|---|
| `seek/storage.py` | unchanged |
| `seek/page.js` | unchanged |
| `seek/shield.py` | modify: `WebKit2` → `WebKit` 6.0 import; nothing else changes |
| `seek/web.py` | create: `address_for`, `host_of`, `bare`, `Profile` (NetworkSession), `Content` (the two UserContentManagers, page script, hidden stylesheets), `web_settings()` |
| `seek/motion.py` | create: spring numbers, `params()`, `animate()`, `reduced()`, `light()` |
| `seek/loadqueue.py` | create: `LoadQueue`, at most 6 out-of-sight loads |
| `seek/tab.py` | create: `Tab` (the view, sleep/wake, signals), ported from app.py |
| `seek/column.py` | create: `Column` widget (pins, rows, moving highlight, press give, drag reorder, width drag, foot) |
| `seek/field.py` | create: `Field`, ported from app.py, with the settle entrance |
| `seek/peek.py` | create: `Peek` panel |
| `seek/window.py` | create: `BrowserWindow` (card layout, fold, find, toasts, site menu, keys) |
| `seek/app.py` | rewrite: `SeekApp` only (startup, windows, session, sleep timer, float, downloads, clearing) |
| `seek/style.css` | rewrite with Search's palette and sizes |
| `tests/unit/*.py` | create: unittest for web, motion, loadqueue, tab records |
| `tests/drive.py`, `tests/run.sh` | port to GTK 4; add the new checks, frame timing and launch time |
| `README.md` | update requirements, layout and shortcuts |

---

### Task 1: Web plumbing on WebKit 6.0

**Files:**
- Create: `seek/web.py`
- Modify: `seek/shield.py` (only `gi.require_version("WebKit2", "4.1")` → `("WebKit", "6.0")` and `WebKit2.` → `WebKit.`)
- Test: `tests/unit/test_web.py`

**Interfaces:**
- Produces:
  - `address_for(text: str, settings) -> tuple[str | None, bool]` (url, is_search)
  - `host_of(url: str) -> str`
  - `bare(url: str) -> str`
  - `Profile(app, private: bool = False)` with `.session: WebKit.NetworkSession`, `.private: bool`
  - `Content(app)` with `.for_host(host) -> WebKit.UserContentManager` and `.apply_hidden(hidden: dict[str, list[str]])`
  - `web_settings() -> WebKit.Settings`
  - `WORLD = "seek"`
  - Script messages arrive through `app.on_script_message(ucm, value: JavaScriptCore.Value)`.

- [ ] **Step 1: Write the failing tests** `tests/unit/test_web.py` (unittest, no display needed for these):
  - `test_domain_gets_https`: `address_for("example.com", s) == ("https://example.com", False)`
  - `test_local_gets_http`: `address_for("127.0.0.1:8765/a", s) == ("http://127.0.0.1:8765/a", False)`
  - `test_words_search`: `address_for("hello world", s) == ("https://search.brave.com/search?q=hello+world", True)` with `search_engine="brave"`
  - `test_scheme_kept`: `address_for("about:blank", s)[0] == "about:blank"`
  - `test_host_of_drops_www`: `host_of("https://www.a.b.com/x") == "a.b.com"`
  - `test_bare`: `bare("https://www.x.org/p") == "x.org/p"`

  `s` is a `storage.Settings()` under a temp `SEEK_PROFILE`, set before `storage` is imported.
- [ ] **Step 2: Run them to see them fail.**
  Run: `GI_TYPELIB_PATH=$WK6 python3 -m unittest tests.unit.test_web -v`
  Expected: `ModuleNotFoundError: No module named 'seek.web'`
- [ ] **Step 3: Write `seek/web.py`**, moving `address_for`, `host_of`, `bare`, `Profile` and `Content` out of today's `app.py`, and port them to WebKit 6.0:
  - `Profile` builds `WebKit.NetworkSession.new(DATA/"web", CACHE/"web")`, or `NetworkSession.new_ephemeral()` when private.
  - Cookies: `session.get_cookie_manager().set_persistent_storage(DATA/"cookies.sqlite", SQLITE)`, plus `set_accept_policy(NO_THIRD_PARTY)` when the setting is on.
  - `session.set_itp_enabled(True)`.
  - Favicons: `session.get_website_data_manager().set_favicons_enabled(True)`.
  - Downloads: `session.connect("download-started", app.on_download)`.
  - Spell checking and cache model go on `WebKit.WebContext.get_default()`.
  - `Content`: `register_script_message_handler("seek", WORLD)`; the signal `script-message-received::seek` hands over a `JavaScriptCore.Value`.
  - Stylesheets and scripts use the same constructors as 4.1.
  - `web_settings()` carries today's settings, minus the deprecated DNS prefetch.
- [ ] **Step 4: Run the tests again.** Expected: 6 tests OK.
- [ ] **Step 5: Smoke-check the shield on WebKit 6.**
  Run: `GI_TYPELIB_PATH=$WK6 SEEK_PROFILE=$(mktemp -d) python3 -c "from seek.shield import Shield; print('ok')"`
  Expected: `ok`

### Task 2: Motion

**Files:**
- Create: `seek/motion.py`
- Test: `tests/unit/test_motion.py`

**Interfaces:**
- Produces:
  - `SPRINGS: dict[str, tuple[float, float]]` = `{"glide": (0.34, 0.82), "settle": (0.30, 0.86), "press": (0.22, 0.9), "out": (0.14, 0.86), "in": (0.13, 1.0)}`
  - `stiffness(response: float) -> float`
  - `reduced() -> bool`: true when `Gtk.Settings.get_default().props.gtk_enable_animations` is False, or `SEEK_REDUCE_MOTION=1`
  - `light() -> bool`: true when `Gio.PowerProfileMonitor.dup_default().props.power_saver_enabled`, or `SEEK_LIGHT_MOTION=1`
  - `animate(widget: Gtk.Widget, target: Adw.AnimationTarget, to: float, kind: str, start: float | None = None, done: Callable | None = None) -> Adw.Animation | None`
    - `kind` is a key of `SPRINGS`, or `"quick"`.
    - It jumps straight to `to` (calls `done`, returns None) when `reduced()`.
    - It uses `Adw.TimedAnimation` (160 ms, `EASE_OUT_CUBIC`) when `light()` and the kind is a spring.
    - `"quick"` is always a 140 ms `EASE_OUT_CUBIC` timed animation.
  - `prop(widget, name: str) -> Adw.PropertyAnimationTarget`

- [ ] **Step 1: Write the failing tests:**
  - `test_stiffness_matches_spec`:
    - `round(stiffness(0.34)) == 342`
    - `round(stiffness(0.30)) == 439`
    - `round(stiffness(0.22)) == 816`
    - `round(stiffness(0.14)) == 2014`
    - `round(stiffness(0.13)) == 2336`
  - `test_reduced_is_instant`: with `SEEK_REDUCE_MOTION=1`, `animate(w, prop(w, "opacity"), 0.3, "glide")` returns None and `w.get_opacity() == 0.3`.
  - `test_light_uses_timed`: with `SEEK_LIGHT_MOTION=1`, it returns an `Adw.TimedAnimation` whose `get_duration() == 160`.
  - `test_spring_params`: otherwise it returns an `Adw.SpringAnimation` whose `get_spring_params().get_damping_ratio() == 0.82` for "glide".
  - `test_params_follow_switches_live`: flip `SEEK_LIGHT_MOTION` between two calls on one widget; the kinds of animation returned follow.

  Widget tests need `Gtk.init()`. Run with `GDK_BACKEND=x11`.
- [ ] **Step 2: Run them to see them fail.**
  Run: `GI_TYPELIB_PATH=$WK6 GDK_BACKEND=x11 python3 -m unittest tests.unit.test_motion -v`
  Expected: ImportError.
- [ ] **Step 3: Write `seek/motion.py`** to the interface. Read the environment variables and settings inside each call, not at import time.
- [ ] **Step 4: Run the tests again.** Expected: 5 OK.

### Task 3: Tab and load queue

**Files:**
- Create: `seek/loadqueue.py`, `seek/tab.py`
- Test: `tests/unit/test_loadqueue.py`, `tests/unit/test_tab_record.py`

**Interfaces:**
- Consumes: `web.Content.for_host`, `web.WORLD`, `web.host_of`, `web.bare`.
- Produces:
  - `LoadQueue(at: int = 6)`:
    - `.ask(key, start: Callable[[], None], visible: bool) -> None`: starts at once if visible or fewer than `at` are running, otherwise queues FIFO.
    - `.done(key) -> None`
    - `.shown(key) -> None`: starts a queued key at once.
    - `.running: set`
  - `Tab(window, url="", title="", pinned=False, state=None, home=None)`, with the same attributes and methods as today's `Tab` in `app.py`:
    - `load`, `wake`, `sleep`, `run`, `session_record`, `rebuild_view`
    - `display_title`, `asleep`, `favicon: Gdk.Paintable | None`
  - The Tab calls back into its window through:
    - `window.tab_changed(tab)`, `window.update_row(tab)`, `window.update_progress(tab)`
    - `window.open_tab(...)`, `window.close_tab(tab, really)`, `window.select(tab)`
    - `window.show_link(uri)`, `window.toast(text)`, `window.on_permission(view, req)`
    - `window.page_fullscreen(on)`, `window.on_find_count(fc, n)`
    - `window.peek(uri, from_tab)` (new, Task 7)
    - `window.app.load_queue`

- [ ] **Step 1: Write the failing tests:**
  - `test_six_at_once`: asking 10 hidden keys starts exactly 6; `done` on one starts the 7th, in FIFO order.
  - `test_visible_never_waits`: with 6 running, `ask(k, visible=True)` starts at once (`len(running) == 7`).
  - `test_shown_jumps_queue`: `shown(k9)` starts k9 before k7.
  - `test_old_session_record_restores`: decoding `{"url": u, "state": "not-base64!"}` through `Tab.decode_state(record) -> GLib.Bytes | None` returns None, without raising.
- [ ] **Step 2: Run them to see them fail.** Expected: ImportError.
- [ ] **Step 3: Write `seek/loadqueue.py`** to the interface.
- [ ] **Step 4: Write `seek/tab.py`.**
  - Port `Tab` from `app.py` to WebKit 6.0:
    - `WebKit.WebView(network_session=…, user_content_manager=…, settings=…)`, or `related_view=…` for a popup.
    - `page` is a `Gtk.Box`; the view is added with `append`.
    - The favicon is `view.get_favicon()`, a `Gdk.Texture`, so the `Icons` class and cairo code go.
    - `download.set_destination(path)` takes a filesystem path, not a URI.
    - Mouse back/forward buttons use a `Gtk.GestureClick` with button 0, reading `get_current_button()` for 8 and 9.
  - Add `@staticmethod decode_state(record) -> GLib.Bytes | None`.
  - `load`/`wake` for a tab that isn't the window's active one go through `app.load_queue.ask(id(tab), start, visible=False)`.
  - `load-changed` FINISHED and `load-failed` call `load_queue.done(id(tab))`.
  - Selecting a queued tab calls `shown`.
  - Shift+click on a link calls `window.peek(uri, self)`; middle-click and Ctrl+click still open a background tab.
- [ ] **Step 5: Run the tests again.** Expected: 4 OK.

### Task 4: The column

**Files:**
- Create: `seek/column.py`
- Modify: `seek/style.css` (rewrite: palette and sizes from Global Constraints, as CSS variables via `@define-color`, with a dark set under `.dark`)
- Test: GUI checks in `tests/drive.py` (Task 9) — `column_sizes`, `highlight_glides`, `press_gives`, `many_tabs_highlight`, `width_drag_limits`

**Interfaces:**
- Consumes: `motion.animate`, `motion.prop`, `Tab`.
- Produces: `Column(window)`, a `Gtk.Box`, with:
  - `.set_tabs(tabs: list[Tab], active: Tab | None) -> None`: rebuilds the rows and positions the highlight with no animation
  - `.select(tab) -> None`: scrolls the row into view, then glides the highlight there
  - `.update(tab) -> None`
  - `.controls: Gtk.WindowControls`
  - `.width: int`, kept in settings key `sidebar_width`, clamped to 176–440
  - `.site_button: Gtk.MenuButton` (at the foot)
  - `.menu_button: Gtk.MenuButton`
  - signals `tab-activated(tab)`, `tab-closed(tab)`, `tab-moved(tab, index)`, `new-tab()`

- [ ] **Step 1: Write the column.**
  - Top: a `Gtk.WindowHandle` containing `Gtk.WindowControls(side=START)` and the pins row (a `Gtk.FlowBox` of 30×30 buttons showing the favicon, or the site's first letter in `muted`).
  - Middle: a `Gtk.ScrolledWindow` holding a `Gtk.Overlay`.
    - The overlay's child is a vertical `Gtk.Box` of rows: 28 high, 2 apart, radius 9, 16 px icon, 12.5 pt title, a × shown on hover.
    - The last row is "+ New tab" in `faint`.
    - The overlay's overlay is the highlight: one `Gtk.Box` in `wash`, radius 9.
    - The highlight is moved by animating its `margin-top` with `motion.animate(…, "glide")`.
    - Rows reflow on glide by animating `margin-top` the same way.
  - Press give: a `Gtk.GestureClick` on each row scales it to 0.97 on press and back on release, using `"press"`. Scale is applied as a CSS `transform` through a per-row provider, or through `Gtk.Widget.allocate` with a `Gsk.Transform` in a small `Gtk.Widget` subclass. Builder's choice.
  - Drag to reorder: `Gtk.DragSource` and `Gtk.DropTarget` on rows, emitting `tab-moved`.
  - Width: a 6 px `Gtk.GestureDrag` handle on the column's inner edge.
  - Foot: the site button showing the lock (`safe`/`unsafe`) and the host in `muted`, then the menu button.
- [ ] **Step 2: Check it by eye.** Run a scratch script that shows a `Column` with 8 fake tabs in an `Adw.ApplicationWindow`, take a screenshot with `import -window`, and compare it against Search's `.github/screenshot.png`: row rhythm, pin squares, greys. GUI assertions come in Task 9.

### Task 5: The window, card and fold

**Files:**
- Create: `seek/window.py`
- Test: GUI checks (Task 9) — `no_header_bar`, `controls_in_column`, `card_gap_radius`, `fold_hides_and_edge_reveals`, `fold_ignores_edge_in_fullscreen`, plus all of today's window checks

**Interfaces:**
- Consumes: `Column`, `Tab`, `Field` (Task 6), `Peek` (Task 7), `motion`.
- Produces: `BrowserWindow(app, profile)`, an `Adw.ApplicationWindow`, with every public method today's window has:
  - `open_tab`, `select`, `close_tab`, `reopen_closed`, `toggle_pin`, `cycle`, `move_active`
  - `find`, `toast`, `zoom`, `toggle_reader`, `start_hiding`, `copy_url`, `set_blocking`
  - `page_fullscreen`, `on_permission`
  - plus `fold(folded: bool)`, `.folded: bool` and `peek(uri, from_tab)`
  - The key handler is a `Gtk.EventControllerKey` in the CAPTURE phase, keeping today's key map. `Ctrl+S` becomes fold; `Ctrl+Shift+S` is removed.

- [ ] **Step 1: Write the layout.**
  - Content is a horizontal box: `Column`, then a card area.
  - The card is a `Gtk.Overlay` with css class `card`: ground colour, 10 radius, hairline border, `overflow: hidden`, 8 px margin on its three outer sides and 8 on the column side.
  - The card's child is a `Gtk.Stack` of tab pages.
  - Its overlays are the loading line, link status, toast, find bar, `Field` and `Peek`.
  - The window has no titlebar: `Adw.ApplicationWindow` with content only.
  - `self.set_title(page title)`.
- [ ] **Step 2: Write fold.**
  - `fold(True)` removes the column from the box and re-parents it as an overlay of the whole window content (`Gtk.Overlay` at the root), placed off-screen at `margin-start = -width`.
  - A 4 px hot edge (`Gtk.EventControllerMotion` on the root) animates `margin-start` to 0 with `"out"`.
  - Leaving the column starts a 300 ms grace timer, then animates back to `-width` with `"in"`.
  - The hot edge is ignored while `self.is_fullscreen()`.
  - `fold(False)` puts the column back in the box.
  - The window controls go with the column; folded and hidden, the card has no controls.
- [ ] **Step 3: Port everything else from today's `BrowserWindow`.**
  - The site menu popover is attached to `column.site_button`; the main menu to `column.menu_button`.
  - The find bar is a `Gtk.SearchEntry` in an overlay box.
  - Toasts stay a label (not `Adw.Toast`) so their style matches the palette.

### Task 6: The field

**Files:**
- Create: `seek/field.py`
- Test: GUI checks (Task 9) — today's field checks, plus `field_settles_in`

**Interfaces:**
- Consumes: `motion`, `web.address_for`, `app.history`.
- Produces: `Field(window)`, a `Gtk.Box`, with `.open(mode: str)` (`"go" | "new" | "tabs"`), `.close()`, `.entry: Gtk.Entry` and `.list: Gtk.ListBox`, behaving as today.

- [ ] **Step 1: Port `Field`** from `app.py`.
  - It is 560 wide, `halign CENTER`, `valign START`, 48 from the top.
  - `open` starts it at opacity 0, scaled 0.96, and animates opacity and scale to 1 with `"settle"`. Scale goes through the same transform mechanism Task 4 chose.
  - Keys move to `Gtk.EventControllerKey`.
  - Focus loss moves to `Gtk.EventControllerFocus`, keeping today's rule: close only if the window is still active.

### Task 7: Peek

**Files:**
- Create: `seek/peek.py`
- Test: GUI checks (Task 9) — `peek_opens_over_page`, `peek_escape_closes`, `peek_keep_becomes_tab_without_reload`, `peek_popup_becomes_tab`

**Interfaces:**
- Consumes: `Tab`, `motion`.
- Produces: `Peek(window)`, a `Gtk.Box` overlay, with `.open(uri, from_tab)`, `.close()`, `.keep() -> Tab` and `.tab: Tab | None`.

- [ ] **Step 1: Write `Peek`.**
  - It is a `Tab` not listed in the column, shown in a panel inset 24 px inside the card, radius 10, with a shadow.
  - Its bar holds the host, "Open as Tab" and ×.
  - It arrives on `"settle"`.
  - `Esc` or a click outside it closes it.
  - `keep()` moves the same `Tab` object (and its loaded view) into `window.tabs` after `from_tab` and selects it. A test asserts that `load-changed` STARTED is not emitted again.
  - A popup from inside the peek becomes a normal tab through the Tab's existing `create` handler; the peek stays open.

### Task 8: App, session, float, downloads

**Files:**
- Rewrite: `seek/app.py`
- Modify: `seek-browser` (unchanged command), `install.sh` (`StartupWMClass` unchanged)
- Test: GUI checks (Task 9) — today's session, private, float, download checks, plus `restore_from_gtk3_session`

**Interfaces:**
- Consumes: everything above.
- Produces: `SeekApp(Adw.Application)` with `application_id="io.github.seek.Browser"` and the same public methods as today: `new_window`, `save_soon`, `save_session`, `quit_all`, `toggle_float`, `unfloat`, `unhide`, `on_download`, `on_script_message`, `clear_history`, `clear_site_data`. It also has `.load_queue = LoadQueue(6)`.

- [ ] **Step 1: Write `app.py`.**
  - Dark mode: `Adw.StyleManager.get_default()` follows the system. Its `dark` property toggles a `.dark` class on each window, for the palette.
  - Float: the window is a `Gtk.Window` holding the moved view. Keep-above isn't available in GTK 4, so the README's note about GNOME's *Always on Top* stays.
  - Session file format is unchanged.
  - Downloads: `decide-destination` → `download.set_destination(path)`, where `path` is a plain path.

### Task 9: The harness, timing and launch

**Files:**
- Modify: `tests/drive.py`, `tests/run.sh`
- Create: `tests/frames.py` (a frame-gap recorder)

**Interfaces:**
- Consumes: everything.
- Produces:
  - `FrameLog(widget)`, with `.start()` and `.stop() -> list[float]` (gaps in ms), from `widget.get_frame_clock()` `after-paint` timestamps.
  - `tests/run.sh` runs the unit tests, then both GUI phases, then the launch timing.

- [ ] **Step 1: Port the 38 existing checks to the GTK 4 API.**
  - Key events go through the window's key controller (call its handler with keyval and state).
  - Screenshots use `import -window` under `GDK_BACKEND=x11`.
  - Each check keeps its current name.
- [ ] **Step 2: Add the new checks.** Each asserts a measured value.
  - `no_header_bar`: `window.get_titlebar() is None`.
  - `controls_in_column`: `column.controls.compute_bounds(window)` lies inside the column's bounds.
  - `card_gap_radius`: the card's allocation is inset 8 from the window's edges; the CSS class `card` is set.
  - `column_sizes`: column width 232, row height 28, pin 30×30.
  - `width_drag_limits`: dragging to 100 gives 176; dragging to 600 gives 440.
  - `highlight_glides`: right after `select`, the highlight's `margin-top` is not yet the target. After 600 ms it equals the selected row's y.
  - `many_tabs_highlight`: open 60 tabs, select the last; the highlight's y matches the row's y within 1 px, and the row is inside the scrolled viewport.
  - `press_gives`: during a press, the row's scale is < 1. After release and 400 ms it is 1.
  - `fold_hides_and_edge_reveals`: `Ctrl+S` → the column isn't in the box. A motion event at x=1 → after 300 ms the column's margin-start is 0. Leaving → after 800 ms it is `-width`.
  - `fold_ignores_edge_in_fullscreen`: in full screen, an edge motion leaves margin-start at `-width`.
  - `field_settles_in`: right after `open`, opacity < 1; after 500 ms, opacity is 1.
  - Peek: `peek_opens_over_page`, `peek_escape_closes`, `peek_keep_becomes_tab_without_reload`, `peek_popup_becomes_tab` (using a new `site/popup.html` whose link uses `target=_blank`).
  - `load_queue_caps_at_six`: open 12 background tabs at once; `len(app.load_queue.running) <= 6` at every 50 ms sample until all have loaded.
  - `reduced_motion_instant`: with `SEEK_REDUCE_MOTION=1`, the highlight is at its target right after `select`.
  - `restore_from_gtk3_session`: copy a `session.json` written by the GTK 3 build (kept as `tests/site/gtk3-session.json`) into the profile and launch. Its tabs come back, and the front one loads.
- [ ] **Step 3: Frame timing.**
  - Record during 10 selection glides between distant rows and 3 fold slides out and in.
  - Pass when the longest gap is ≤ 20 ms.
  - Report the 95th percentile and the longest gap.
- [ ] **Step 4: Launch timing.** Run the "window shown" measure from the planning notes (time to `map`) 3 times; pass when the median is ≤ 0.70 s.
- [ ] **Step 5: Run the whole suite.**
  Run: `GI_TYPELIB_PATH=$WK6 tests/run.sh`
  Expected: every unit test OK, every GUI check `PASS`, `frames: longest ≤ 20 ms`, `launch ≤ 0.70 s`.
- [ ] **Step 6: Screenshots.** Light and dark; column shown and folded; field open; Peek open. Look at each next to Search's screenshot.

### Task 10: README

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Update the README.**
  - Requirements: GTK 4, libadwaita, `gir1.2-webkit-6.0`.
  - Layout and motion: a short paragraph.
  - Shortcuts: `Ctrl+S` fold; Shift+click Peek.
  - Remove the cairo note.
  - Tests: the new count.
