# Seek, measured

Beside Brave, Chrome and Firefox on the same computer, the way
[Search measures itself](https://searchbrowser.app/measured).

25 December 2026 · Ryzen 7 3750H, 32 GB, Ubuntu 26.04.1 · Seek after 0.2 (WebKitGTK 2.52.6),
Brave 1.101.68, Chrome 159, Firefox 162 · a fresh profile each run, medians of three.

| Memory | Seek | Chrome | Brave | Firefox |
|---|---|---|---|---|
| No site open | **101 MB** | 519 MB | 578 MB | 917 MB |
| Five sites, all loaded | 1,275 MB | **762 MB** | 881 MB | 1,454 MB |
| The same five, the four behind asleep | **620 MB** | – | – | – |
| Processes, no site open | 1 | 17 | 12 | 10 |
| Size on disk | 0.8 MB, and 3.3 MB for the filter compiler | 460 MB | 494 MB | 761 MB |

**What this says.** With nothing open Seek holds about a fifth of what the others do. With five pages loaded it holds
*more* than Chrome and Brave: WebKit gives a page more room than Chromium does, and no setting of the engine's changes that
by more than a few percent. What Seek does about it is sleep: a tab not looked at for 10 minutes gives its page
back, and open pages together are kept to a quarter of the computer's memory.

**What to know about it.**

- Memory is PSS, each process's own pages and its share of the shared ones, summed over every process of the browser.
- Weighed 30 s after launch with no site, 60 s with five, and 150 s for the row with tabs asleep (set to sleep after
  a minute for the test; it is 10 as shipped).
- The five: Wikipedia's *Web browser*, apple.com, github.com, developer.mozilla.org and youtube.com. Seek shows each as it
  opens; the others load four of them unseen, which favours them a little.
- Pages differ from one visit to the next. Seek's five ran from 1,064 to 1,343 MB, asleep from 587 to 629.
- Chrome and Brave can put tabs to sleep too, on their own clock. That wasn't measured.
- Seek's engine isn't in its size: WebKitGTK is part of the system (about 125 MB), and shared with other apps.
- Seek and Brave had their ad blockers on, as they come. Seek's filter lists were there already.

To run it again: `python3 tests/compare.py out.json`.
