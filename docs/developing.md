# Working on Seek

## Where things are kept

| What | Where |
|---|---|
| Settings | `~/.config/seek/settings.json` |
| Session, history, cookies, hidden elements, filter lists | `~/.local/share/seek/` |
| Web cache, site icons | `~/.cache/seek/` |

`settings.json` also holds:

- `search_engine`: `brave`, `duckduckgo`, `google`, `startpage`, `kagi`, or any
  address with `{}` where the words go
- `sidebar_side`: `left`, `right`, `top` or `bottom`
- `sleep_after_minutes` (0 = never)
- `pages_recent_mb` (0 = no early sleep)
- `adblock_refresh_days`
- `block_third_party_cookies`
- `restore_session`

Set `SEEK_PROFILE=/some/folder` to keep everything there instead. The tests use
this, so they never touch your real browser.

## Running it from here

`./seek-browser` runs Seek from this folder, once `install.sh` has built the
two Rust parts. Without `gir1.2-webkit-6.0` installed system-wide, set
`GI_TYPELIB_PATH=$PWD/.dev-typelibs` (a git-ignored copy of the typelibs).

## How it's built

| File | What it does |
|---|---|
| `seek/app.py` | The application: windows, the session, the floating video, downloads, clearing what sites keep |
| `seek/window.py` | A browser window: the tab column, the page on a rounded card; no title bar |
| `seek/window_rows.py`, `seek/window_page.py` | The window's parts: spaces, groups and side by side; what is done with the page in front |
| `seek/keys.py`, `seek/shortcuts.py` | What each key does, and the list of them (Ctrl+?) |
| `seek/findbar.py` | Finding in the page |
| `seek/permissions.py` | When a site asks for your place, camera, microphone or notifications |
| `seek/sitecard.py` | The site card: its connection, zoom, blocking, permissions, what's hidden |
| `seek/sleeper.py` | Which tabs left alone sleep or close, and when |
| `seek/covers.py` | The picture over a tab that is waking |
| `seek/ask.py`, `seek/menu.py`, `seek/timer.py` | The one question dialog, menu and one-shot timer everything uses |
| `seek/column.py` | The tab column: window buttons, pins, tabs and the site at the foot, with the gliding highlight; or the same in a strip at the top or bottom |
| `seek/field.py` | The one field: an address, a search, or an open tab's name; completes only from history and open tabs |
| `seek/peek.py` | Peek: a link opened in a panel over the page, which "Open as Tab" moves into the column |
| `seek/tab.py` | One tab: a web view kept alive while it's worth what it costs |
| `seek/loadqueue.py` | Keeps a restored window from loading all at once: the visible tab now, the rest in turns (half the cores, 2 to 8) |
| `seek/motion.py` | Springs and timed animations that move like Search |
| `seek/scalebin.py` | A container that draws its child scaled about its centre |
| `seek/session.py` | The session file, read back without trusting it (pure Python, no GTK) |
| `seek/web.py` | Everything between Seek and WebKit 6.0: addresses, network sessions, user content, shared web settings |
| `seek/shield.py` | Downloads the filter lists, runs the compiler, loads the rules into WebKit, per-site off switch |
| `seek/compile.py` | Compiles the rules in a process of its own, so the window never pays for it |
| `seek/youtube.js`, `seek/youtube-mute.js` | YouTube's own ads, which no filter list can stop (from Search, MIT) |
| `seek/reader.js` | Reading mode: finds the article and sets it (from Search, MIT) |
| `seek/jar.py` | Session cookies, kept from one run to the next |
| `seek/groups.py`, `seek/group_edit.py` | Tab groups, pin folders and the order of tabs (pure Python), and the dialog that names one |
| `seek/spaces.py`, `seek/spaces_page.py` | Spaces and the profile each uses, and `seek://spaces` |
| `seek/dusk.py`, `seek/dusk.js` | Dark pages for sites that have none (the script is from Search, MIT) |
| `seek/passwords.py`, `seek/forms.js` | Passwords in the desktop's keyring, and the script that finds sign-in forms (from Search, MIT) |
| `seek/signin.py`, `seek/passwords_page.py` | The accounts under a sign-in box, the offer to save, and `seek://passwords` |
| `seek/memory.py` | Measures memory and hands back what a big job left |
| `seek/storage.py` | Folders and settings; `SEEK_PROFILE` redirects all of it |
| `seek/history.py` | Pages visited (SQLite), ranked for the address field |
| `seek/downloads.py` | What was downloaded and what is on its way |
| `seek/folders.py`, `seek/folders_card.py` | Which folder a download goes in, by site and by type, and the dialog to choose them |
| `seek/boards.py`, `seek/grab.py`, `seek/boards_page.py`, `seek/board_looks.py`, `seek/pin.py` | Boards: what is kept, titles and pictures fetched for links, `seek://boards`, and the card that saves to one |
| `seek/llm.py`, `seek/aside.py`, `seek/models_page.py` | Language models people connect: what each kind of service is sent, the panel beside the page, and `seek://models` |
| `seek/syncing.py`, `seek/sync.py`, `seek/sync_page.py` | What wins between two computers, the encrypted files in the shared folder, and `seek://sync` |
| `seek/pages.py` | Which `seek://` addresses there are, and the file each page is in |
| `seek/history_page.py`, `seek/downloads_page.py`, `seek/settings_page.py` | `seek://history` and `seek://closed`, `seek://downloads`, `seek://settings` |
| `seek/plate.py`, `seek/plate.css` | The parts those pages are built from |
| `seek/address.py` | What was typed: an address, words for a site, slips of the finger (pure Python) |
| `seek/bar.py` | The optional row above the page: back, forward, reload, the address |
| `seek/bookmarks.py`, `seek/bookmarks_page.py` | Bookmarks, their HTML file, and `seek://bookmarks` |
| `seek/marks.py` | The card that keeps a page, the bookmarks bar, folders as groups |
| `seek/importer.py`, `seek/import_page.py` | Bringing bookmarks, history and tabs from Brave, Chrome, Edge or Chromium |
| `seek/welcome.py` | The first run |
| `seek/split.py` | Two tabs side by side, and the divider |
| `seek/switcher.py`, `seek/preview.py`, `seek/pictures.py` | The `Ctrl+Tab` cards, a pin's preview, and their pictures |
| `seek/little.py` | The small window for links from other apps |
| `seek/archive.py` | The tabs that closed themselves |
| `seek/covers.py` | The picture over a waking tab |
| `seek/names.py` | Host names as they're safe to show (pure Python) |
| `seek/news.py` | What's new, shown once after an update |
| `seek/early.py` | What Seek does first: sets up GTK and libadwaita and starts loading the icon theme on a thread; opens only the desktop GPU's drivers |
| `seek/page.js` | Seek's page script, in its own isolated world the page can't see: element picker, reading mode, floating video, scroll memory |
| `seek/style.css` | The look: Search's greys, sizes and corners |
| `seek/scriptlets.js` | The lists' scripts by name (`set`, `json-prune`…), written for Seek; only the sites a list names get them |
| `page-helper/` | Loaded into each page's process: weighs it, and runs the lists' scripts before the page's own |
| `adblock-compiler/` | `seek-adblock`: Rust tool using Brave's `adblock` crate to turn filter lists into WebKit content-blocker JSON, and a table of which site gets which script |

## Tests

```bash
tests/run.sh
```

`python3 tests/fidelity.py` compares everyday sites with blocking on and off
(needs the internet).

The suite runs the unit tests, then the checks against the real app in phases (`first`,
`restore`, `gtk3`, `pages`, `field`, `tabs`, `touches`, `memory`, `frames`, `launch`), then checks the runs' stderr. The
first three drive a real Seek window through every feature, relaunch it to
check the session came back, and load a GTK 3 session file. Those phases run
on X11 so screenshots work; frame timing and launch timing run on native
Wayland, so it needs a Wayland session. It uses throwaway profiles and opens
windows on your screen for a few minutes.

Among them, `first` checks that closed, slept and Peek pages are freed and
stop running (`views_are_freed`, `closed_page_stops`); that the field, toasts
and the find bar stay above a Peek and that Ctrl+W, Ctrl+F and the field act
on it (`field_above_peek`, `find_in_peek`, `ctrl_w_closes_peek`); popups and
modified clicks on `target=_blank` links (`peek_popup_becomes_tab`,
`blank_link_modifiers`, `peek_opener_popup_keeps_opener`); a floating video
when its tab is closed or rebuilt (`ctrl_w_floating_pin`,
`set_blocking_floating`); permission dialogs and keys under a dialog
(`permission_dialog_goes_with_tab`); the grey accent (`accent_is_grey`); and
loads put off for tabs closed meanwhile (`deferred_skips_closed_tabs`); and
an opener and its popup, which share a web process, being slept, put down,
rebuilt and closed with their window (`shared_tab_sleeps_not_closes`,
`shared_pin_put_down`, `set_blocking_shared_tab`, `window_close_no_reentry`).
A phase whose process crashes or aborts fails, even after its summary.
`launch` also times restoring a 100-tab session (`restore_100_tabs`, 0.90 s at
most). `drive.py lifecycle PORT` runs just the first set on its own.

`tests/exit_stress.py` checks that Seek and a second, link-forwarding instance
exit cleanly.

## Limits

- WebKitGTK has no picture-in-picture. The floating window asks to stay on
  top, but GNOME on Wayland only honours that if you right-click its title
  bar and choose *Always on Top*.
- Of the lists' scriptlets (the uBlock `##+js(...)` rules), Seek runs the 24
  commonest kinds. It leaves out the rarer ones, those of the cookie lists
  (some press "accept" for you) and rules whose site is written as a pattern.
- Saved passwords aren't filled inside a frame from
  another site.
