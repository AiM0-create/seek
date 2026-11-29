# Seek for Linux: Search's look and feel — design

Date: 30 November 2026
Status: draft, waiting for approval

## Intent

Seek already does what Search does on Linux: it blocks ads with Brave's
engine, puts idle tabs to sleep, restores the session, and has reading mode,
hide-elements and floating video. What it doesn't have is how Search *feels*.
You liked two things about Search:

- **Fluidity.** Things move, quickly and softly, instead of jumping.
- **Size.** The app is tiny because it uses the system's own engine, and the
  interface is compact and light.

This work rebuilds Seek's interface so that it looks and moves like Search,
using Search's own numbers (from `Sources/Search/Design.swift`, `Side.swift`,
`Fold.swift` and `Prefs.swift`, MIT-licensed). It's the first of three native
apps (Linux, then Android, then Windows), so it also sets the design spec the
other two will follow.

## Goals

1. **Search's layout.**
   - No title bar.
   - The window buttons sit in the tab column's top corner.
   - The page is a rounded white card on a slightly off-white ground.
2. **Search's motion**, with Search's timings, on Linux's own animation tools:
   - the selected tab's highlight glides between rows
   - a tab gives slightly under a press
   - the column folds away and slides back out from the edge
   - the field and panels settle in on a spring
3. **Search's restraint under strain:**
   - springs become a short ease when the system is in power-saver mode
   - nothing animates when GNOME's "Reduce animation" is on
   - pages loading out of sight queue so the window never stutters
4. **Peek** (Shift+click a link): its page opens in a panel over the one
   you're reading, and you can close it or keep it as a tab.
5. **Keep everything Seek does now.** Every one of the 38 existing checks
   still passes.
6. **Stay small.** No new dependencies beyond what Ubuntu already ships (see
   Constraints). No bundled engine.

## Non-goals

- Android and Windows. They're the next two projects; this one only writes
  down the spec they'll share.
- Search's other features not in Seek yet: Spaces, Split View, Little window,
  bookmarks bar, extensions, iCloud sync, password manager, AI, dev tools.
- A tabs-across-the-top layout. Search offers it; Seek keeps the column only.
- Glass and Liquid Glass window effects (macOS-only looks).

## Anti-goals (would make this a failure even if it works)

- **Motion that costs frames.** An animation that stutters is worse than
  none. Springs must run on GTK's frame clock in C, not in a Python callback
  each frame.
- **Looking like a GNOME app with a browser in it.** No header bar, no
  toolbar, no Adwaita blue accents on the chrome. The look is Search's
  neutral greys.
- **Slower to open.** Launch must not get slower than Seek is today.

## Constraints

- **Needs one package** for Python's GTK 4 WebKit bindings (the engine itself
  is already installed). You'd run:
  `sudo apt install gir1.2-webkit-6.0`.
  GTK 4.22 and libadwaita 1.9 are already on this machine.
- **WebKitGTK 6.0's API differs from 4.1** in places: downloads, session
  state, script worlds and the content-filter store are all still there under
  new names. All current features carry over.
- **Points become pixels one to one.** GTK's logical pixels are the same size
  as macOS points, so Search's numbers carry over unchanged.
- **Python stays.** Animation runs inside libadwaita, and pages inside
  WebKit's own processes. Python only decides *what* moves.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A — chosen** | **GTK 4 + libadwaita, Python** | Built-in spring animations (`Adw.SpringAnimation`) that animate widget properties on the frame clock, with no Python per frame. Lets the app put window buttons anywhere (`Gtk.WindowControls`) and drag the window from any area (`Gtk.WindowHandle`). Costs one `apt install` and porting to WebKit's GTK 4 API. |
| B | Stay on GTK 3, write the animations by hand | No new package. But each frame would run in Python (risking stutter), and GTK 3 is in maintenance. |
| C | Rewrite in Rust (gtk4-rs) | Fastest launch, strongest typing. But it means rewriting 2,700 working lines for a feel that A already delivers; worth revisiting only if launch time turns out to matter. |

## The design

### Colours

Every colour is a light/dark pair taken from Search's `NS` palette (grey
levels 0–1), and follows GNOME's light/dark setting.

| Name | Light | Dark | Used for |
|---|---|---|---|
| ground | 1.0 | 0.11 | the page card, field, panels |
| frame | 0.955 | 0.075 | around the card: column and window ground |
| ink | 0.09 | 0.93 | titles |
| muted | 0.55 | 0.58 | the site beside a title, hints |
| faint | 0.83 | 0.32 | sleeping tabs, the "+ New tab" row |
| hairline | 0.91 | 0.20 | the card's edge and separators |
| wash | 0.937 | 0.175 | the selected tab's highlight |
| hover | 0.965 | 0.15 | the row under the pointer |
| safe / unsafe | green-700 / amber-700 | green-400 / amber-400 | lock: secure / plain http |

### Sizes

| Item | Value |
|---|---|
| Column width | 232 by default; drag its edge between 176 and 440; remembered |
| Tab row | 28 high, 12.5 pt title, 2 between rows, 9 corner radius |
| Pinned tab | a 30 × 30 square with the site's letter or icon, in a row at the top |
| Page card | 8 gap around it, 10 corner radius, hairline edge |
| Field | 560 wide, centred over the page |
| Window buttons | GNOME's own close/minimise/maximise, in the column's top-left corner (top-right when the column is on the right) |

### Layout

```
┌─────────────────────────────────────────────────────────────┐
│ ● ● ●                 ╭─────────────────────────────────────╮│
│ [X][N][F][S]   pins   │                                     ││
│ ▌Office Commun   ×    │                                     ││
│  Mac Studio — Apple   │           the page (card)           ││
│  GitHub               │                                     ││
│  + New tab            │                                     ││
│                       │                                     ││
│ ⚙  shield · site      ╰─────────────────────────────────────╯│
└─────────────────────────────────────────────────────────────┘
```

- **Top of the column:** the window buttons, then the pins. The empty area
  around them drags the window.
- **Middle of the column:** tabs, with "+ New tab" as the last row, as in
  Search's screenshot.
- **Foot of the column:** the settings button, and the current site's lock and
  shield. Clicking the site opens the site menu that today lives in the title
  bar.
- **The window title** (what the dock and Alt+Tab show) is the page's title.

### Motion

Search's SwiftUI springs are given as *response* and *damping*. libadwaita
takes damping ratio, mass and stiffness, so each is converted with mass 1 and
stiffness = (2π / response)².

| Movement | Search | libadwaita | Where it's used |
|---|---|---|---|
| glide | response 0.34, damping 0.82 | ratio 0.82, stiffness 341 | selection highlight moving between rows; rows making room after a close, a drag or a new tab |
| settle | 0.30, 0.86 | ratio 0.86, stiffness 439 | the field and panels arriving |
| press | 0.22, 0.9 | ratio 0.9, stiffness 816 | a tab scaling to 0.97 under a press and back |
| column out | 0.14, 0.86 | ratio 0.86, stiffness 2014 | folded column sliding out over the page |
| column in | 0.13, 1.0 | ratio 1.0, stiffness 2336 | sliding back in |
| quick | ease-out 0.14 s | timed animation | hover highlight, close button appearing |
| light | ease-out 0.16 s | timed animation | replaces every spring in power-saver mode (`Gio.PowerProfileMonitor`) |

- **Reduced motion.** When GNOME's "Reduce animation" is on
  (`gtk-enable-animations` false), everything happens at once.
- **Frame budget.** Every animation targets a widget property through
  `Adw.PropertyAnimationTarget`, so frames are computed in C. The selection
  highlight is one widget that moves; rows are not redrawn to move it.

### Behaviours

1. **Fold** (`Ctrl+S`, also the column button):
   - The column hides and the page card takes the whole window.
   - Pushing the pointer against that edge slides the column out *over* the
     page, with the same rows.
   - It slides back once the pointer leaves, after a short grace (Search
     uses 0.3 s) so a hand that overshoots doesn't lose it.
   - The window buttons go with it.
2. **Press give:** pressing a row shrinks it to 0.97, and it springs back on
   release.
3. **Selection glide:** switching tabs by click, key or `Ctrl+K` moves the
   highlight along the glide spring. A row that isn't visible is scrolled to
   first.
4. **Rows making room:** opening, closing and dragging tabs animate the
   affected rows on glide rather than reflowing instantly.
5. **Field:** `Ctrl+L`/`Ctrl+T` bring it in on the settle spring (a slight
   scale and fade, 0.96 → 1), with the same behaviour as today.
6. **Peek:**
   - `Shift`+click on a link opens a panel over the page, inset by the card
     gap, with the linked page in it.
   - `Esc`, a click outside it, or its × closes it. Its "Open as tab" button
     moves it into the column as a real tab, already loaded, without loading
     it twice.
   - Shift+click no longer opens a background tab; middle-click and
     Ctrl+click still do.
7. **Background loading queue:** pages out of sight start loading at most six
   at a time, in the order asked. A page that comes into sight starts at once.
   This matters at session restore and when opening many links.
8. **Wheel:** WebKitGTK's own smooth scrolling already eases wheel notches, so
   it stays on and nothing extra is built.
9. **Swipe back** stays WebKit's built-in two-finger swipe for now. Search's
   "disc" swipe is a possible later step.

### Carried over unchanged

The ad blocker and its two Brave rule lists, per-site off switch, tab sleep,
session restore, reading mode, hide elements, floating video, find, zoom,
downloads, permissions, private windows, keyboard shortcuts, settings file,
and `SEEK_PROFILE`.

### How it will be checked

- **All 38 existing checks**, ported to the GTK 4 harness.
- **New checks:**
  - no header bar
  - the window buttons are inside the column
  - the card has its gap and radius
  - fold hides the column and an edge push brings it out
  - Peek opens, closes and keeps
  - the background queue never runs more than six loads
  - Reduce animation makes changes immediate
- **Frame timing:** during a selection glide and a fold slide, frames are
  logged from the frame clock, and no gap over 20 ms is accepted on this
  machine.
- **Launch time:** measured before and after, and must not get worse.
- **Screenshots** of light and dark, column shown and folded, the field, and
  Peek, compared against Search's screenshot.

## Calls made by the designer (check these)

- Python stays; GTK 4 + libadwaita replaces GTK 3 (approach A).
- The site menu moves from the title bar to the column's foot, because there
  is no title bar any more.
- Shift+click becomes Peek, as in Search; background tabs stay on
  middle-click and Ctrl+click.
- Search's disc swipe, Spaces and Split View are left for later.
- Search's neutral greys replace Adwaita's accent colour in the browser's
  chrome. Dialogs stay standard Adwaita.

## Left to the builder

- How rows are laid out so they can move individually (a `Gtk.ListBox`
  inside a `Gtk.Overlay` with a moving highlight, or a custom container).
- The exact grace and edge-trigger width for fold, within Search's numbers.
- How the frame-timing log is collected.
