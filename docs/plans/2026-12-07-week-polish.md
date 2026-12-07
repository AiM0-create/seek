# Seek: polish week, 7–11 December 2026

> **Revised 7 Dec evening:** Tuesday onwards is replaced by [the revised plan](2026-12-07-polish-v2.md), which adds a day for page fidelity, memory and rough edges, and moves the release to Monday 14 Dec.

The goal for the week: Seek feels like a finished everyday browser, not a port. Each day closes the visible gaps with Search and ends with something you can use, tested in the real window.

## Where Seek stands (1 December)

**Already done:**
- the tab column, with pins, the gliding highlight and resizing
- the page as a card, and folding the column away
- the address field
- Peek
- reading mode, hiding page elements, floating video
- tab sleep, session restore and Brave ad blocking
- private windows, find on the page, zoom
- 78 of 80 checks pass

**What Search has that Seek doesn't** (from Search's README, `Sources/Search/*.swift`, ROADMAP.md):

| Area | Search | Seek today |
|---|---|---|
| Per-site panel | **Site card**: privacy, copy, print, zoom, blocking, permissions, hidden elements | A small menu at the column's foot |
| Settings | A full **Settings tab**: sections, search, one card per group | 4 controls in a popover |
| History / downloads / bookmarks | Own **pages in tabs**, searchable, with removable rows | History only feeds suggestions; downloads only show a toast; no bookmarks |
| New tab | A **wall or home tiles** | A blank page with the field |
| First run | **Welcome**: import, default browser | Nothing |
| Import | Arc, Chrome, Firefox, Safari, Zen | Nothing |
| Many tabs | **Split view**, tab groups, pin folders, spaces | Nothing |
| Switching | **Ctrl+Tab with page pictures**, most recent first | Plain next/previous |
| Links from other apps | **Small window** (Little) | A normal tab |
| Little details | At-rest address, loading line, status line, swipe disc, sleeping-tab picture, keep a site awake | Partial |
| Big systems | Extensions, passwords, sync, AI, dev tools | None. **Not this week** |

**Debt carried over** (ledger in `.superpowers/sdd/`):
- occasional dropped frames, 30–49 ms
- a closed non-last window stays in memory
- Ctrl+R, Alt+arrows and zoom act on the tab under an open Peek
- the TLS dialog can outlive its tab
- restore raises on a window with no tabs
- an IP-address site shows "1" as its letter

## The week

Each day has one theme, a definition of done, and is reviewed and tested before the next starts. The order puts what you'll touch every day first.

### Monday 7 Dec: debt and the site card

1. **Dropped frames.**
   - Profile the glide and the fold with GTK's frame profiler.
   - Move the remaining per-frame Python (row room, ScaleBin, column offset) to properties GTK animates itself, or to transforms.
   - Done when frame timing passes 10 runs in a row.
2. **The rest of the debt** listed above.
3. **Site card**, replacing the foot menu. Clicking the site, or the current tab's title, opens a card in Search's design. It holds:
   - the lock with plain words ("Private connection", or "Not secure")
   - the full address with a copy button
   - zoom − / + / reset
   - block ads and trackers on this site
   - camera, microphone and location permissions, with a "forget" option
   - hidden elements, which you can bring back one by one
   - print

### Tuesday 8 Dec: Seek's own pages (`seek://`)

1. **One shared page design** ("plate"): title, hairline cards, a search field, all in the palette. Each page opens in a tab, as Search does.
2. **Settings** (`seek://settings`):
   - sections: General, Appearance, Tabs, Privacy & blocking, Search, Downloads, Shortcuts, About
   - a search field that finds any setting
   - everything in `settings.json` plus the new options from this week
3. **History** (`seek://history`): grouped by day, searchable, delete a row, a day or everything.
4. **Downloads** (`seek://downloads`):
   - progress, open, show in folder, retry, remove
   - a small downloads indicator in the column while something is downloading

### Wednesday 9 Dec: new tab, bookmarks, import, first run

1. **New tab page:**
   - the field centred on a quiet wall: plain, a soft colour, or your own picture
   - up to 8 home tiles from a "Home" bookmark folder
2. **Bookmarks:**
   - `Ctrl+Shift+D` bookmarks the page
   - `seek://bookmarks`, with folders, search and drag to reorder
   - bookmarks show in the field's suggestions
   - stored as JSON, and exported as Netscape HTML
3. **Import from Firefox and Chromium-family browsers** (Chrome, Brave, Edge): bookmarks, history and open tabs. All of these are readable from SQLite and JSON files.
4. **First-run welcome:** three short screens.
   - what Seek is
   - bring things over (the import above)
   - make Seek the default browser (`xdg-settings`)

### Thursday 10 Dec: working with many tabs

1. **Split view:**
   - drag a tab onto the page, or press `Ctrl+Shift+\`
   - 2 pages side by side, with a draggable divider
   - a split is saved in the session and shows as one paired row in the column
2. **Ctrl+Tab switcher:** pictures of your tabs (WebKit snapshots), most recently used first. Hold Ctrl and press Tab to step; release to switch.
3. **Small window for links from other apps** (Little): a slim window with the site and "Open in Seek", and nothing else.
4. **Keep this site awake:** a site-card toggle that stops it from sleeping.
5. **Tab groups**, only if Thursday has room: named, coloured, collapsible sections in the column. Otherwise this moves to the week after.

### Friday 11 Dec: the finishing touches, then release

1. **Small motion and details:**
   - the at-rest address under the title (dim subdomain, ink domain)
   - the loading line along the top of the page
   - the link status line (optional)
   - a picture of a sleeping tab while it wakes
   - the swipe-back disc in place of WebKit's page slide
   - drag a tab out to make a new window
2. **A full review pass** in light and dark, at 100% and 200% scale, with large fonts and keyboard only. Fix whatever looks unfinished.
3. **Ship:**
   - `install.sh` with a real app icon
   - version 0.2 and a CHANGELOG
   - the README brought up to date
   - all checks green
   - set Seek as the default browser if you want it

## Not this week

These need a design of their own. Each is its own project later.

- **Passwords:** libsecret / GNOME Keyring, with autofill.
- **Chrome extensions:** WebKitGTK's WebExtension support is still limited.
- **Spaces and profiles:** separate cookie stores, in a column you swipe between.
- **Sync across machines.**
- **On-device AI summaries.**
- **Windows and Android apps:** these come after Linux is polished, as agreed.

## How each day runs

- **Before building:** a short spec for the day: what you'll see, and the checks that prove it.
- **Build and review:** one implementer per piece, then a review. After that, the GUI checks plus screenshots you can look at.
- **Usage limits:** this week's run hit the 5-hour usage limit twice. Plan for one big piece per session and keep each piece's work committed, so a limit never loses work.
- **Your review:** each evening, open Seek and try the day's work. Your notes start the next morning.

## Open questions for you

1. ~~Is this order right for you?~~ **Confirmed 1 Dec: the order stands.**
2. Which browser should import read first: Firefox, Chrome, Brave or Edge?
3. Do you want the optional bar above the page (back, forward, reload, address, as in Search's newest layout), or keep the cleaner column-only look?
