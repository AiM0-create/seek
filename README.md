<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/mark-white.svg">
    <img src="docs/pictures/mark-black.svg" width="88" alt="">
  </picture>
</p>
<h1 align="center">Seek</h1>
<p align="center">A small, quiet web browser for Linux.<br>A column of tabs, the page, and one field.</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/pictures/hero-dark.webp">
    <img src="docs/pictures/hero.webp" width="860" alt="Seek: tabs in a column on the left, a Wikipedia article on the right">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/AiM0-create/seek/raw/main/docs/pictures/seek.mp4"><img src="docs/pictures/seek-video.webp" width="860" alt="Seek in 47 seconds: someone opens it on a laptop, then the field, tabs, ad blocking, boards, dark mode, the rest of its features, memory and size"></a><br>
  <a href="https://github.com/AiM0-create/seek/raw/main/docs/pictures/seek.mp4">Download it with sound</a> (47 seconds, 7.9 MB)<br>
  <sub>The laptop scene at the start is an AI-generated video, with Seek placed on its screen, and the music is AI-generated too. The ad-blocking scene is a drawing.</sub>
</p>

Seek blocks ads with the filter lists Brave uses, and puts tabs you aren't
using to sleep so they stop costing memory. There is no account, and nothing
you type in its field leaves your computer until you press Enter.

It runs on WebKitGTK, the Linux version of the engine inside Safari. Many
desktops have it already, so Seek itself takes about 10 MB. Open with no
page, it holds 60 MB of memory: 21 MB of its own, the rest code it shares with
the system.

[Install](#install) · [Compare](#seek-beside-other-browsers) · [Everything it does](docs/features.md) · [What's new](CHANGELOG.md) · [Measurements](docs/measured.md)

## Seek beside other browsers

| | Seek | Chrome | Brave | Firefox | Vivaldi | Zen |
|---|---|---|---|---|---|---|
| Engine | WebKit | Chromium | Chromium | Gecko | Chromium | Gecko |
| Memory, no site open | **60 MB** | 519 MB | 578 MB | 917 MB | – | – |
| Memory, fifteen sites | **716 MB** | 1,559 MB | 1,428 MB | – | – | – |
| Size on disk | **10 MB** and the system's WebKit | 460 MB | 494 MB | 761 MB | – | – |
| Blocks ads from the start | ✅ | Only the worst | ✅ | Trackers only | Some (its light level) | Trackers only |
| Tabs down the side | ✅ any side | Optional | Optional | Optional | Optional | ✅ |
| Named spaces for tabs | ✅ | Tab groups | Tab groups | Tab groups | ✅ | ✅ |
| Two pages side by side | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Sends no usage reports, as it comes | ✅ | – | ❌ | ❌ | ❌ | ✅ |
| Extensions | ❌ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Sync | Bookmarks, history, settings | ✅ | ✅ | ✅ | ✅ | ✅ |
| Windows and Mac | ❌ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Phone app | ❌ | ✅ | ✅ | ✅ | ✅ | ❌ |

– means not measured or not checked. December 2026, every browser as it
comes. Seek's first memory row and its size are from 2 January 2027, the other
memory rows from the version before; [how it was measured, and where the rest is from](docs/measured.md).

## Light on memory

| | Seek | Chrome | Brave | Firefox |
|---|---|---|---|---|
| No site open | **60 MB** | 519 MB | 578 MB | 917 MB |
| Five sites, just opened | 1,063 MB | **775 MB** | 877 MB | 1,454 MB |
| The same five, four minutes after opening | **683 MB** | 733 MB | 819 MB | 1,390 MB |
| Fifteen sites, five minutes after opening | **716 MB** | 1,559 MB | 1,428 MB | – |

A loaded page costs more in WebKit than in Chrome, as the second row shows.
Seek makes up for it by keeping fewer pages loaded: the ones you use stay
ready, the rest sleep and come back where you left them. Fifteen sites is one
run on one computer; [how it was measured](docs/measured.md).

Nothing is started before it is needed, as in
[Search](https://github.com/driceroland/Search), the Mac browser Seek began
from: the web engine and its graphics come with the first letter you type, the
dictionary after the first page.

You can see what each tab costs, and put it to sleep or close it:

<img src="docs/pictures/memory.webp" width="760" alt="The Tab Memory page: open tabs, the heaviest first">

## Ads and trackers, blocked from the start

- EasyList, EasyPrivacy, uBlock Origin's lists and Brave's own, read by Brave's
  engine and refreshed every 4 days.
- Small scripts for the ads a site serves itself, YouTube's among them. Only
  the sites a list names get them.
- Third-party cookies are blocked too. You can turn blocking off for a site
  that misbehaves.

## Quick to show a page

Blocking ads costs a page time too: every picture and script is looked up in
the lists. Since 0.4 that takes about a millisecond each instead of 3 to 7, and
a page with many fonts no longer waits up to two seconds for them.
[What was measured](docs/measured.md#loading-pages)

## One field

`Ctrl+L`, then an address, a search, or a few letters of somewhere you have
been.

<img src="docs/pictures/field.webp" width="760" alt="The field open over a page, finding an article in the history">

## Tabs that stay out of the way

Pin them, group them, give work and home a space each with its own sign-ins, or
put two pages side by side. The column goes on any side of the window and
folds to icons with `Ctrl+S`. Hide the address bar and its buttons move in with
the tabs. Shift+click a link to peek at it without leaving the
page.

## Boards

Links, videos, pictures and notes for a project, side by side, on your own
computer.

<img src="docs/pictures/board.webp" width="760" alt="A board with a note and paintings saved from Wikipedia">

## Collect Data

`Ctrl+Shift+X` turns what a page lists into a table: products, search results,
posts, the rows of a real table. Choose the columns, let it go on to the next
pages, then copy it or save it as a spreadsheet, JSON or Markdown.

## And the rest

- **Passwords** in your desktop's keyring, offered in sign-in forms.
- **Translation** of whole pages between nearly 60 languages, done on your computer:
  no page is sent to anyone.
- **Reading mode**, dark pages, and *hide anything* for the banner you never
  want to see again.
- **A floating video** when you ask for one, and a small music player for songs
  and podcasts. Otherwise what plays goes on in its tab, with its controls in the
  column.
- **Video calls** in Seek itself. They are new, so meeting links go to your
  other browser until you say otherwise in Settings.
- **Downloads** sorted into folders by site or by type.
- **Sync** of bookmarks, history and settings through a folder you already
  share (Nextcloud, Syncthing, Dropbox, Google Drive), encrypted with a phrase
  only you have.
- **Your own AI model**, if you want one: Ollama on your computer, or a service
  you have a key for. Nothing is sent until you ask.
- **Updates by itself.** Once a day Seek asks GitHub for a newer version, and
  sends nothing about you. It takes only what is signed with Seek's key, and
  goes back to the last one that worked if a new one doesn't start.

[Everything it does](docs/features.md)

## Install

Seek is written in Rust, and built and tested on Ubuntu 26.04 with GNOME.
Elsewhere it needs GTK 4, libadwaita, WebKitGTK 6.0, libsecret and Rust.

```bash
sudo apt install cargo libgtk-4-dev libadwaita-1-dev libwebkitgtk-6.0-dev libsecret-1-dev gstreamer1.0-plugins-bad
```

The last one lets videos play on the graphics chip. Without it they still play,
with far more work for the processor.

Then:

```bash
git clone https://github.com/AiM0-create/seek.git
cd seek
./install.sh
```

Open Seek from your apps, or run `seek`. Add `--default` to make it your
default browser. The first launch downloads the filter lists and gets them
ready in the background, which takes about a minute.

The earlier version, in Python, is on the branch
[`python`](https://github.com/AiM0-create/seek/tree/python).

Keep the folder: Seek runs from it. It updates itself from there; to have what
isn't released yet, pull and run `./install.sh` again. To remove it, delete the folder,
`~/.local/bin/seek` and `~/.local/share/applications/seek.desktop`; what you
did in it is in `~/.local/share/seek`, `~/.config/seek` and `~/.cache/seek`.

## Not there yet

- No extensions.
- Tabs, pins, spaces and boards don't sync.
- No package for the app store or `apt` yet: you build it once yourself, and it
  keeps itself up to date after that.
- Linux only for now. Windows is next, then Mac and Android.

[More on the ad blocker's limits](docs/developing.md#limits)

## Thanks

Seek follows [Search](https://github.com/driceroland/Search) for the Mac, by
Office Commun, in its look and its ideas, and carries some of its code. The ad
blocker is built on Brave's [adblock-rust](https://github.com/brave/adblock-rust).
Their licences are in [THIRD_PARTY.md](THIRD_PARTY.md). The pictures show
Wikipedia articles (text CC BY-SA 4.0) and paintings in the public domain.

Copyright (c) 2026 AiM0-create. Seek is free software: use it, change it and
share it under the [GNU General Public License](LICENSE), version 3 or later. If
you share a version of your own, its code has to stay open under the same
licence. Seek comes with no warranty. The logo isn't part of it: who drew it
isn't known, and it comes down if they ask.

[Working on Seek](docs/developing.md): how it is built, and its tests.
