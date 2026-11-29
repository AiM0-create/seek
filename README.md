# Seek

A small, quiet web browser for Linux, after the idea of
[Search](https://github.com/driceroland/Search) for the Mac: a column of tabs,
the page, and one field. No toolbar, start page or account.

It runs on **WebKitGTK**, the engine GNOME Web uses and the Linux version of
the engine inside Safari. It's already on your system, so Seek adds no
second copy of Chromium.

## What it does

- **One field.** `Ctrl+L` to go somewhere, `Ctrl+T` for a new tab. Type an
  address and you go there. Type words and you search (Brave Search by
  default). It finishes addresses from your own history and suggests your open
  tabs. Nothing you type leaves the machine until you press Enter.
- **Brave's ad blocking.** Ads, trackers and cookie notices are blocked by the
  same filter lists Brave uses: EasyList, EasyPrivacy, uBlock Origin's lists,
  Brave's own lists and EasyList Cookie. Brave's engine,
  [adblock-rust](https://github.com/brave/adblock-rust), turns them into about
  165,000 WebKit rules. WebKit applies them before a request is even sent, so
  there's nothing for JavaScript to do. The lists refresh every 4 days in the
  background. You can turn blocking off for one site from the shield menu in
  the title bar.
- **Privacy by default.** Third-party cookies are blocked, and WebKit's
  Intelligent Tracking Prevention is on. Private windows (`Ctrl+Shift+N`)
  keep nothing.
- **Tabs that stay out of the way.**
  - Pin tabs (`Ctrl+D`) and they become icons at the top. Closing a pin only
    unloads it, and it returns to its pinned page next time.
  - Drag rows to reorder them.
  - `Ctrl+K` finds an open tab by name.
- **Tabs that sleep.**
  - A tab you haven't looked at for 30 minutes gives its memory back.
  - When you return, it comes back with its back/forward history and scroll
    position.
  - Tabs playing audio and pinned tabs stay awake.
- **Session restore.**
  - Your windows and tabs come back on the next launch.
  - Only the tab in front loads. The rest load when you click them.
- **Reading mode.** `Ctrl+Shift+R` strips the page down to the article.
- **Hide anything, for good.**
  - `Ctrl+Shift+H`, then click a banner or overlay to remove it. Use `↑`/`↓`
    to pick a bigger or smaller part of the page.
  - It stays hidden on that site, before the page draws.
  - Bring hidden elements back from the shield menu.
- **Floating video.** `Ctrl+Shift+P` moves the playing video into a small
  window of its own. It keeps playing while you use other tabs.
- The rest: find on page, zoom, downloads to `~/Downloads`, permission prompts
  for camera, microphone and location, dark mode that follows GNOME, and the
  web inspector (`F12`).

All the shortcuts are under `Ctrl+?`.

## Install

You need Python 3 with GTK 3 and WebKitGTK 4.1 bindings, and Rust (for the
ad blocker's compiler). On Ubuntu:

```bash
sudo apt install python3-gi gir1.2-webkit2-4.1 cargo
```

Then:

```bash
./install.sh            # or ./install.sh --default to make it your browser
seek
```

Or run it straight from this folder with `./seek-browser`. On the first launch
the filter lists are downloaded and compiled in the background, which takes
about a minute. After that it loads instantly.

Optional: install `python3-gi-cairo` to take site icons straight from WebKit.
Without it, Seek downloads each site's icon and caches it.

## Where things are kept

| What | Where |
|---|---|
| Settings | `~/.config/seek/settings.json` |
| Session, history, cookies, hidden elements, filter lists | `~/.local/share/seek/` |
| Web cache, site icons | `~/.cache/seek/` |

`settings.json` also holds:

- `search_engine`: `brave`, `duckduckgo`, `google`, `startpage`, `kagi`, or any
  address with `{}` where the words go
- `sidebar_side`
- `sleep_after_minutes` (0 = never)
- `adblock_refresh_days`
- `block_third_party_cookies`
- `restore_session`

Set `SEEK_PROFILE=/some/folder` to keep everything there instead. The tests use
this, so they never touch your real browser.

## How it's built

| File | What it does |
|---|---|
| `seek/app.py` | Window, tabs (one web view each, put to sleep when idle), the field, keys, session, downloads |
| `seek/shield.py` | Downloads the filter lists, runs the compiler, loads the rules into WebKit, per-site off switch |
| `seek/page.js` | Seek's page script, in its own isolated world the page can't see: element picker, reading mode, floating video, scroll memory |
| `seek/storage.py` | Folders, settings, history (SQLite) |
| `adblock-compiler/` | `seek-adblock`: Rust tool using Brave's `adblock` crate to turn filter lists into WebKit content-blocker JSON |

## Tests

```bash
tests/run.sh
```

Drives a real Seek window through every feature against a local test site,
then relaunches it to check the session came back (38 checks). It uses a
throwaway profile and opens a window on your screen for a couple of minutes.

## Limits

- WebKitGTK has no picture-in-picture. The floating window asks to stay on
  top, but GNOME on Wayland only honours that if you right-click its title
  bar and choose *Always on Top*.
- Brave's scriptlet injections (the uBlock `##+js(...)` rules that fight
  YouTube's in-video ads, for example) can't be expressed as WebKit rules and
  aren't applied. Network and element blocking are.
- No extensions, sync or saved passwords.
