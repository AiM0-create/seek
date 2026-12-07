# Search teardown 1: windows, the column, tabs

Read from Search's source; nothing was run. Paths are in `Sources/Search/`; line numbers are approximate.

How deeply each file was read:
- **In depth:** Tab, Sleep, LoadTurns, Session, Pins, PinFolders, Split, TabGroup, Closing, Archive, TabSwitcher, Little, PinPreview, Player and Design.
- **Doc comments and constants only:** the large view files (Side, TabBar, Fold, SpaceSwipe, Stage, PaneStage, SpacesSpread).

## Files on disk

Everything lives in `~/Library/Application Support/Search/`.
- **Every reader is forgiving.** An unknown or bad field falls back to its default.
- **A file that won't read is moved aside**, and the newest backup that does read is restored (`Store.recover`).

### Tab (`Tab.swift:359`)

- **The web view, and even its configuration, are made only when the tab is first used.** Configurations "were most of what a tab cost".
- **Fields:**
  - pages: `title`, `address`, `committed`, `painted`;
  - pins: `pin` (its letter), `pinID`, `home`, `pinTitle`, `listed`, `pinFolder`, `everywhere`;
  - grouping: `groupID`, `name`, `twinID`;
  - time: `touched`, `letGo`, with `leftSince = max(touched, letGo)`;
  - sleeping: `pending` (restored or asleep, with no view), `memory` (WebKit's interaction state), `picture`, `cover`;
  - sound: `noisy`, `lastHeard`, `stilled`, `muted`;
  - other: `opener`, `shy` (private), `draft` (blank-tab text, kept in memory only).
- **A tab is kept from auto-closing three ways:** pinned, grouped or named.

### session.json

`session.json` holds the first space, and `session-<SPACEUUID>.json` each other space:

```json
{"tabs":[{"url","title","pin?","name?","home?","groupID?","pinID?","touched?","letGo?","listed?","muted","twinID?","lifted?","unseen?"}],
 "active": <index or -1>,
 "groups":[{"id","name","collapsed","colour?"}],
 "splits":[{"tabs":[idx,…],"axis":"horizontal|vertical","sizes":[…],"focused?":idx}]}
```

- **Splits point at tabs by their index in the list.**
- **WebKit's interaction state is never written**, because it can hold typed text.
- **Writes** wait 1.2 s after a change, happen off the main thread, and are immediate on quit.
- **"Start fresh"** keeps only pins, named tabs, grouped tabs, and splits whose pages all survive.

### pins.json

`{ "<space>": [PinDef], "shared": [...], "shared:<profile>": [...] }`, where `PinDef` is `{id, letter, home, title, name?, listed?, folder?, pair?, titled?}`.
- Optional keys are written only when used, so older versions can still read the file.
- **Every window shows the same pins.** Each window has its own tab for a pin; only the definition is shared.

### pin-folders.json

`{ "<space>": [{id, name, parent?, collapsed, feed?, items?}] }`.
- A pin records its folder, not the other way round.
- At most 3 levels deep. `sanitized()` repairs missing parents, loops and nesting that's too deep.
- **Live folders** are filled from a web feed.

### Tab groups

`{id, name, collapsed, colour?}`, stored in each space's session.
- **Closing a grouped tab puts it away** instead: it sleeps, stays in the group and shows dimmed.

### Splits

`TabSplit {id, tabs, axis, sizes, focused}`:
- **2 to 4 pages.**
- **Each page gets at least** 0.2 of the space with two pages, 0.1 with three or four. Two pages stay between 0.2 and 0.8.
- **Shares:**
  - a page that is too small is raised, and the difference is taken from the others in proportion;
  - a page added makes the shares even;
  - a page removed gives its share to the rest in proportion.

### Spaces

`spaces.json` holds `[{id, name, colour, icon?, sharesSignIns?, downloads?, profile?, gradient?, strength?}]`.
- **Sign-ins:** each space except the first has its own data store, unless it shares sign-ins.
- **Switching spaces:**
  1. write the session;
  2. park the current row in memory, its tabs still alive and playing;
  3. swap in the target row;
  4. wake its visible tabs;
  5. reuse the row widgets instead of rebuilding them, since at 200 tabs a rebuild cost about 0.5 s;
  6. close tabs left alone (see "Closing and the archive").
- **Other spaces are preloaded** one per run-loop turn, nearest first.
- **Colour wash:** 0.07 opacity in light mode, 0.11 in dark; gradients are mixed in OKLab.
- **Keys:** ⌃1–9 pick a space; ⌥⌘K and ⌥⌘J step through them.

### windows.json, the archive, recently closed

- **`windows.json`:** each window's frame, space, rows, and whether it is folded. Closed windows are kept for ⇧⌘T.
- **`archive.json`:** only tabs Search closed by itself, never private ones. At most 500, for 30 days.
- **⇧⌘T** remembers 12 closed tabs.
  - Closing several at once comes back with one ⇧⌘T.
  - The interaction state brings back Back/Forward and the scroll position.
  - A page of a split comes back beside its partner.

## Sleep

**Timings:**
- **Waits:** Later 2 h, Normal 30 min, Sooner 10 min. Low Power Mode caps it at 10 min.
- **The check** runs every `min(60, max(5, wait/4))` s.
- **Memory pressure:** a warning cuts the wait to 5 min; critical cuts it to 0.
- **A tab that played sound** waits at least 2 h after it was last heard, so a paused podcast keeps its place (#1906).

**Tabs that never sleep:**
- the tab on screen;
- pins in the space on screen (pins in other spaces do sleep, unless the site may send notifications);
- tabs that are loading;
- a dev tool is open;
- the site is kept awake;
- sound is playing, or the video is floating or in picture-in-picture;
- the camera, microphone or screen recording is on;
- something is downloading;
- a dialog or question is waiting;
- it opened the page on screen, since sign-in pop-ups hand their result back to it;
- it holds unsent typed text. Google Docs, Sheets and Slides may sleep anyway, as a setting, because they save themselves. Sleeping one of these by hand asks first.

**Putting a tab to sleep:**
- Each step checks again that nothing changed, and stops if it did:
  1. Is there typed text?
  2. Take a picture: a JPEG at quality 0.55, at screen pixels.
  3. Save sessionStorage, up to 512 KB.
  4. Save the largest scrolled inner element (a CSS path plus scroll offsets, up to 16 KB).
  5. Check for typed text again.
  6. Drop the view.
- **Several idle tabs sleep one at a time, oldest first**, with 3 s at most for each.
- **Pictures** are about 350 KB for an article and 2 MB for a photo page, kept on disk in a temporary folder that is wiped at launch.

**Waking a tab:**
1. Show the picture as a cover. It is removed after 4 s at most.
2. Wait until the view is in a window (up to 1 s). x.com loaded off-window "sits on its placeholder for good".
3. Take a loading turn.
4. Restore the interaction state.
5. After 1.5 s, if the page is still blank or its process died, reload.

- **The cover comes off** at the first painted frame, at commit + 0.45 s, when loading finishes, or on failure.
- **sessionStorage and the inner scroll position are put back** by scripts injected only into the woken page.
  - The scroll is retried every 100 ms for up to 8 s.
  - It stops at any real input, and once the position has held for 1.5 s.

**Closing the last window** puts every tab that may sleep to sleep at once, pauses audio, and checks loading tabs again after 15 s.

**→ Linux (M):**
- **WebKitGTK's `get_session_state().serialize()` is better than macOS's:** a sleeping tab can even survive a restart with its back/forward list.
- **The picture:** `get_snapshot`, shown in a `Gtk.Picture` over the page. There's no first-frame signal, so remove it at COMMITTED + 0.45 s or when loading finishes.
- **Busy checks:** `is-playing-audio`, the camera and microphone capture states, and downloads.
- **Memory warnings:** `Gio.MemoryMonitor`.
- **Low Power Mode:** `Gio.PowerProfileMonitor`.

## Loading turns (LoadTurns)

**Why they exist:** twenty off-screen tabs loading at once meant "a step of 35 ms of work took 280 ms… a swipe between spaces stopped for up to 700 ms".

**The rules:**
- **At most `clamp(cores/2, 2…8)` loads at once.**
- **A page in sight loads at once;** off-screen loads wait in line.
- **A turn ends** when loading finishes, or after 2 s if it never started, or after 20 s whatever is happening.
- **A page coming into sight** gives up its turn and loads at once.

**→ Linux (S):** Seek's load queue already works this way (6 at a time). Switch it to the cores/2 rule and the 2 s and 20 s limits.

## Closing and the archive

**The setting:** never (the default), 12 h, 1 day, 1 week or 1 month. The clock counts from when you last left the tab, and keeps counting while the app is quit.

**Tabs that are never closed:**
- on screen in any window;
- pinned, named or grouped;
- private;
- blank;
- busy, by the same list as sleep.

**How tabs close:**
- **A split closes only as a whole.**
- **If any page of it holds typed text, nothing closes.**
- **Closed tabs go to the archive.** A tab you close yourself never does.

**→ Linux:** S.

## The Ctrl+Tab switcher

**What you see:**
- **Hold ⌃ and press Tab.** After 0.15 s, or at once on the second press, a grid appears:
  - up to 10 cards in 5 columns, each at most 176 pt wide, over a 12% black dim;
  - each card's picture is `(w−16)×0.62` high, plus 39 pt for the label.
- **Small windows appear as "moons"** beside the grid: at most 9, sized by the page's length.

**Choosing a card:**
- **Order:** the current tab, then the last tab you left, then recently used tabs, then the rest of the row. **The order is fixed for one whole press.**
- **A quick ⌃Tab** goes back to the previous tab, and the next one returns.
- **Moving:** ⇧ walks backwards; arrow keys move ±1 or ±5.
- **The mouse** picks a card only after it has moved more than 2 px.
- **Letting go of ⌃ takes the card.** A click outside cancels.

**Pictures:**
- A tab is pictured 0.4 s after you leave it. Pictures are kept for the last 10 tabs, in memory only.
- When the switcher opens, missing pictures are asked for one every 40 ms.
- A sleeping tab uses its kept JPEG.
- No picture for a pin put down or a tab never opened since launch.

**→ Linux (M):** a capture-phase key controller, taking the card on the Control key's release. Wayland delivers releases while the window has focus.

## Split view

**Making one:**
- drag a tab to the edge of the page;
- drop it onto the middle of another row;
- ⌥⌘N;
- ⌥-click a link.

**In the column:** a split is one item, with each page on its own line joined by hairlines.

**Layout:**
- 7 pt gutter; each page at least 250 pt wide. When there isn't room, only the focused page shows, and the pages stay a split.
- **The divider snaps to even within 15 pt, and lets go past 20 pt.**
- **Drag zones:** the edge band is 120 pt or 40% of the width; the "onto" zone is 25% of a row.

**→ Linux (M):** `Gtk.Paned` for two pages; a custom widget for three or four.

## The little window for links from other apps

**What you see:**
- A link from another app opens in a small window in front of that app; the browser window doesn't come forward.
- **Size:** 900×640, at least 420×320.
- **Placement:** where it was last, if at least 60% of that is still on a screen. Otherwise right-aligned on the screen with the pointer, 24 pt in from the edge. Further windows cascade.
- It holds the page plus a thin bar: the site, "Open in Search", and a menu of other spaces.

**Keep:**
- **Keep moves the same live page into the main window**, so nothing loads twice.
- Keeping it in a space with different sign-ins reloads the page, and asks first if it has unsent typing.
- Swiping back from the first page closes the window.

**→ Linux (M):** moving a WebView between windows works. On Wayland, keep only the size, because windows can't be placed.

## Hover previews

**On pins (PinPreview):**
- After resting on a pin for 0.6 s, a 260 pt card appears with a picture (260×161), the title, and "host · N unread" or "· Asleep".
- Moving on to the next tab takes 0.08 s, with 0.12 s of grace so the card hands over instead of hiding first.
- **Nothing is loaded or woken to make a card.**
- On for pins; off by default for other tabs.

**On folders (FolderPeek):** a 0.5 s delay, 240 pt wide, 12 items at most.

**Unread counts:** a "(3)" at the front of a title, or webmail's own mailbox count.

**→ Linux (S–M):** a `Gtk.Popover` that can't take focus, pointed at the row.

## Player (what's playing elsewhere)

**What you see:**
- One row per tab playing sound out of sight, at the foot of the column, newest first: icon, title, and play/pause.
- Clicking a row goes to the tab.

**How it works:**
- **Pause** runs JS that pauses every playing `audio` and `video` and remembers them. Then `setAllMediaPlaybackSuspended` catches the rest.
- **Play** replays the remembered elements.

**→ Linux (M):**
- `is-playing-audio` gives the list.
- There's no suspend-all API, so pausing is JS only, or `set_is_muted` as a last resort.

## Other parts

**Folding the column (Fold):**
- ⌘S folds it; pushing against the edge slides it out.
- Edge zone 6 pt, with 0.065 s of grace before it goes and a 48 pt overshoot.
- Springs: out 0.14/0.86, in 0.13/1.0.
- **→ Linux:** Seek already has this.

**Swiping between spaces:**
- A two-finger sideways swipe of 50 pt commits. A mouse wheel moves one space per notch.
- Swiping past the last space makes a new one.
- **→ Linux (S–M):** `Adw.Carousel` gives this almost for free.

**Pins:**
- **⌘W on a pin "puts it down":** the view is dropped and the pin stays.
- **A pin that has wandered from its page** shows a back arrow that takes it home.
- **Unread badge:** a red count on the icon.
- **Picking several tabs:** ⌘- or ⇧-click, then move them into a folder or group as one undoable step.

**Same tabs in every window (Twins):** off by default.

**Profiles in one window (OneWindow):** each profile's window is swapped in place.

**Routing links to spaces (SpaceRoutes):** like Arc's Air Traffic Control.

**Peek:** Seek already has this.

**Camera and microphone sign on a tab (CaptureSign):** the mark pauses the device without releasing it. **→ Linux (S):** WebKitGTK's `set_camera_capture_state(MUTED)` does the same.

**Sizes and motion:**
- **Sizes:** column 232 pt (120–440), card gap 8, card radius 10, top tabs 186 pt, pins 30 pt.
- **Springs:** glide 0.34/0.82, settle 0.30/0.86, quick ease-out 0.14 s. All become 0.16 s in Low Power Mode, since "0.16 s is 10 frames". Pressing gives a 0.97 scale.

## PERF-NOTES

- **At rest the app runs one web process.** The blank tab's view is built only at the first key typed.
- **At 400 tabs the cost was SwiftUI redrawing rows.** The fix was a windowed column that builds only the rows near what's visible. A space switch went from 1,491 to 466 ms, scrolling from 556 to about 25 ms.
- **→ For GTK:** use `Gtk.ListView`, which recycles rows, from the start.

## What to port first

1. **Sleep with a picture and the serialized session state.** M.
2. **Lazy restore plus loading turns (cores/2).** S.
3. **The same session file shapes:** `session-<space>.json`, `pins.json`, `spaces.json`, `windows.json`, with the forgiving reads and backup recovery. S.
4. **Spaces:** separate NetworkSessions, parked rows, and `Adw.Carousel` swiping. M.
5. **The Ctrl+Tab switcher.** M.
6. **Pins: home, put-down on ⌘W, the unread badge.** S–M.
7. **Auto-close with the archive.** S.
8. **Split view, 2–4 pages.** M.
9. **The little window, with Keep.** M.
10. **The Player row and hover previews.** S–M.

**What stays impossible or awkward on Linux:**
- placing windows exactly, and cascading them (Wayland);
- custom corner radii under server-side decorations;
- suspending all media at once;
- a first-frame signal;
- moving windows between workspaces.
