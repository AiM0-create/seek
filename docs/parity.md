# Rust and Python, side by side

The Rust Seek is made on the branch `rust`, in `rust/`, and replaces the Python one only when every box here is ticked and it is decided so: ticked boxes alone don't merge it.

- `[x]` in Rust and checked against the Python one by `tests/rust_parity.py`, which asks both the same questions, ordinary and nonsense.
- `[ ]` not yet.

What changes on `main` meanwhile comes in by merging it; a change to a ticked part shows as a difference in that test. Last merged: `1a321fe` (27 Dec 2026).

To try it: `cd rust && cargo run --release`. It keeps to a folder of its own (`~/.local/share/seek-rust`) and leaves the Seek in use alone.

## Done

- [x] `address` (197 lines): What was typed: an address, words for a site, or a search. Same answers
- [x] `history` (292 lines): Every page visited, for the field's completions and seek://history. Same answers
- [x] `names` (79 lines): Host names as they're safe to show (pure Python). Same answers
- [x] `session` (139 lines): The session file: what each window had open, read back without trusting it. Same answers
- [x] `storage` (305 lines): Where everything Seek keeps is kept. Same answers; `Settings` is told of changes by the app, still to come

- [x] `loadqueue` (70 lines): Whose turn it is to load. Same answers; who starts the page and keeps the time is `sleeper.rs`
- [x] `memory` (91 lines): What Seek and its pages hold, and giving memory back

- [x] `archive` (41 lines): The tabs Seek closed by itself, kept for a while (archive.json), and their page, seek://closed. Same answers; the page is `history_page.rs`
- [x] `settings_index` (58 lines): Finding a setting by a word: its text and synonyms, no GTK. Same answers
- [x] `folders` (82 lines): Which folder a download goes in: its site's, else its kind's inside the Downloads folder, else that folder itself. Same answers

## Written, still to pass `tests/drive.py`

- [ ] `ask` (35 lines): The one question dialog: something to agree to, and a way to leave it. Written, and tried by hand.
- [ ] `downloads` (223 lines): What was downloaded and what is on its way. Written, and tried by hand. No profiles yet
- [ ] `downloads_page` (113 lines): seek://downloads: what is on its way, and what came. Written, and tried by hand.
- [ ] `ease` (119 lines): Seek made easier to see and to follow: colours moved apart for those who don't tell some of them from others, larger letters, lines under links, stronger greys, less motion. Written, and tried by hand. Not looked at with each colour setting yet
- [ ] `findbar` (108 lines): Ctrl+F: a word looked for in the page in front, the Peek's while one is open. Written, and tried by hand. No Peek yet
- [ ] `folders_card` (86 lines): Choosing folders for downloads: a dialog with one for each site. Written, and opened by hand; choosing a folder not tried.
- [ ] `history_page` (149 lines): seek://history, and seek://closed: the pages you visited, and the tabs that closed themselves. Written, and tried by hand. seek://closed not tried
- [ ] `memory_page` (146 lines): seek://memory: what each tab holds, the heaviest first. Written, and tried by hand.
- [ ] `menu` (36 lines): A menu whose items are functions: the main one, a space's, a page's Clear. Written, and tried by hand.
- [ ] `pages` (85 lines): Seek's own pages, at seek:// addresses, each in a file of its own. Written, and tried by hand. Six more pages to come
- [ ] `permissions` (66 lines): When a site asks for something: your place, the camera, a notification. Written, and tried by hand. The camera, microphone and place not tried
- [ ] `plate` (325 lines): The parts Seek's own pages are built from, with Search's measurements (plate.css has the rest): cards of lines, pills, a stepper, a search field. Written, and tried by hand.
- [ ] `scalebin` (123 lines): A one-child container that draws its child scaled about its centre. Written, and tried by hand.
- [ ] `settings_page` (552 lines): seek://settings: a rail of sections with one pill that glides between them, a field that finds a setting by any word, and rows made from SECTIONS. Written, and tried by hand. The rows of what isn't in Rust yet are missing
- [ ] `shortcuts` (81 lines): The list of keyboard shortcuts (Ctrl+?). Written, and tried by hand.
- [ ] `sitecard` (651 lines): The site card: what belongs to the page you are on, in one place. Written, and tried by hand. The same words
- [ ] `timer` (32 lines): One thing to do in a while. Written, and tried by hand.
- [ ] `weigh` (79 lines): What each tab's page holds in memory. Written, and tried by hand.

## Begun

- [ ] `shield` (359 lines) and `compile` (48): The ad blocker. The same lists give the same rules, in the same folders; the second Seek that compiles them is `seek --compile-rules`. Off for a site or altogether, while Seek runs
- [ ] `sleeper` (192 lines): By the clock, by the pages' share of memory, by the pages used lately, when memory runs short; in turn. Tabs left alone for hours close (not tried)
- [ ] `motion` (115 lines): Knowing whether something moves, and the springs; the column's own to come
- [ ] `groups` (164 lines): Groups: named runs of tabs in the column, under a heading that folds. Reading a stored row; moving tabs still to come
- [ ] `app` (711 lines): Windows, the session kept and restored, theme, files and addresses opened. To come: private windows, first run, everything Seek's own pages need
- [ ] `bar` (138 lines): Everything but the page's menu and the floating video
- [ ] `column` (1296 lines): On the left only: rows, pins, highlight, the site at the foot. To come: the other sides, dragging, groups, spaces, players, width, a menu on a tab, the column over the page when folded
- [ ] `field` (432 lines): Addresses, searches, sites by keyword, open tabs, history, the ending filled in. To come: bookmarks, Seek's own commands, the Home tiles, opening beside
- [ ] `keys` (172 lines): Those of what is there so far
- [ ] `tab` (1148 lines): A page, its row, its back/forward history kept, a page that failed. https first and a certificate that isn't valid are written, not tried. To come: other apps' links, a picture over a waking page, a page that hangs, floating video, the page's menu
- [ ] `web` (400 lines): Session, scripts, settings, addresses at rest. Hidden parts. To come: private sessions, profiles. Its answers aren't in `tests/rust_parity.py` yet
- [ ] `window` (1214 lines): Tabs opened, closed, reopened and switched, links in new tabs, downloads to the Downloads folder, folding the tabs, zoom

## Still to come, no window needed

- [ ] `__main__` (40 lines): 
- [ ] `boards` (174 lines): Boards: links, videos, pictures and notes kept for a project
- [ ] `bookmarks` (286 lines): Bookmarks: a tree of folders in bookmarks.json, and the HTML file every browser reads and writes
- [ ] `spaces` (118 lines): Spaces: rows of tabs that take turns in a window (spaces.json), and which profile each uses
- [ ] `syncing` (194 lines): What two computers agree on: bookmarks, passwords and settings as a flat map of items, history beside it

## Still to come, needs GTK or WebKit

- [ ] `aside` (391 lines): The panel at the page's side: questions about the page, answered by the model somebody connected (llm.py)
- [ ] `board_looks` (258 lines): How boards look: columns of cards, pictures that know their shape before they are read, and a board's folder
- [ ] `boards_page` (522 lines): seek://boards: every board, and seek://boards/ID: one of them, its links, videos, pictures and notes in columns
- [ ] `bookmarks_page` (170 lines): seek://bookmarks: every folder and what is in it, found by a word, and changed in place
- [ ] `calls` (94 lines): Video calls: WebKitGTK as distributions build it can't make them (it has no WebRTC), so a call's link is offered to another browser on the computer
- [ ] `covers` (94 lines): The picture over a tab that is waking, so its page doesn't come back as a blank
- [ ] `dock` (59 lines): Ubuntu's dock, and Dash to Dock: where it is and how high, when it hides and comes out over the windows
- [ ] `dots` (51 lines): The window's buttons grow as the pointer comes near, the nearest one most, like the icons in a Mac's dock
- [ ] `dusk` (124 lines): Dark pages for sites that have none (dusk.js, from Search)
- [ ] `early` (142 lines): What Seek does first, before the rest of it is even imported
- [ ] `glass` (185 lines): The frosted look, for those who want it: the frame round the page is glass, with the desktop's wallpaper soft behind it
- [ ] `grab` (221 lines): What a board keeps of an address: its title and a picture, fetched once with no cookies, and the files its pictures are kept in
- [ ] `group_edit` (34 lines): The dialog that names a group or a folder, and gives it a colour
- [ ] `import_page` (172 lines): Bringing things over from another browser: the panel, in its own page (seek://import) and in the welcome
- [ ] `importer` (338 lines): Bringing things over from Brave, and from Chrome, Edge and Chromium, which keep theirs the same way
- [ ] `jar` (212 lines): Session cookies, kept from one run to the next
- [ ] `little` (99 lines): The little window: a link from another app, in a window of its own
- [ ] `llm` (497 lines): Language models people bring themselves: one on their own computer (Ollama) or a service they have a key for
- [ ] `marks` (384 lines): Bookmarks in the window: the card that keeps a page, a folder opened as a group, every tab kept in one, and the bar above the page (off until it is asked for)
- [ ] `models_page` (162 lines): seek://models: which language models are connected, and which one answers
- [ ] `news` (56 lines): What's new, shown once after an update
- [ ] `passwords` (490 lines): Passwords: kept in the desktop's keyring (libsecret), offered under a sign-in's boxes, and saved when a sign-in took (forms.js, from Search)
- [ ] `passwords_page` (200 lines): seek://passwords: every account kept, by site
- [ ] `peek` (160 lines): Peek: Shift+click a link and its page opens in a panel over the one you are reading
- [ ] `pictures` (74 lines): Small pictures of pages, for the Ctrl+Tab cards and a pin's preview
- [ ] `pin` (159 lines): Saving to a board from a page: the page itself, or a picture or link of it
- [ ] `preview` (95 lines): The card beside a pin the pointer rests on: a picture, the title, the site
- [ ] `screen` (54 lines): Keeps the screen from dimming while a video plays with sound
- [ ] `signin` (209 lines): What a sign-in shows in the window: the accounts under its box, and the offer to keep a password
- [ ] `skins` (131 lines): What a board's folder wears: a colour and a pattern, chosen for each
- [ ] `spaces_page` (148 lines): seek://spaces: every space, in order, and the dialog that makes or changes one
- [ ] `split` (142 lines): Two tabs side by side in the card, with a divider between them
- [ ] `switcher` (162 lines): Ctrl+Tab: the tabs as cards, the last used first, for as long as Ctrl is held
- [ ] `sync` (671 lines): Sync, through a folder that something else already carries between your computers (Drive, Dropbox, Nextcloud, Syncthing, a stick)
- [ ] `sync_page` (162 lines): seek://sync: starting it, joining it from another computer, and what goes
- [ ] `welcome` (141 lines): The first run: what Seek is, bringing things over, how it looks, and opening links from other apps
- [ ] `window_page` (155 lines): What a window does with the page in front: reading mode, bookmarks, boards, the panel for questions, zoom, printing
- [ ] `window_rows` (442 lines): What a window does with its tabs as a row: the spaces each with a row of its own, the groups and folders in one, and two tabs side by side

## Beside the modules

- [ ] The page scripts and style sheets in `seek/`, to be used as they are
- [ ] `adblock-compiler` and `page-helper`: Rust already, used by both; to join the workspace
- [ ] `install.sh`, the launcher and updates
- [ ] Every check of `tests/drive.py`, run on the Rust Seek
- [ ] Memory and speed, measured against the Python one. So far, 27 Dec, the same one page in each: Seek itself 71 MB, against 109 in Python; with the ad blocker and two sites full of ads, 66; the pages' own processes are WebKit's in both. Fair only when the rest is in
- [ ] A person's test of every feature

## Where it stands (27 Dec 2026)

The commit after e16eeca is work in progress and **does not build**; e16eeca is the last that does. Written, never
compiled or tried: the tab column with groups, spaces and dragging, split view, Peek, previews, the Ctrl+Tab cards, the
floating video, the little window, the bookmarks bar and card, private windows, the new window/tab/app wiring.
`aside.rs`, `signin.rs`, `dusk.rs`, `glass.rs` and `pin.rs` are empty stand-ins. Not begun: passwords, importing, the
sync page, boards and bookmarks pages, AI models, welcome, news, skins. Next: `cargo build --release --offline` until it compiles.
