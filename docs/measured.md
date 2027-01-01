# Seek, measured

Beside Brave, Chrome and Firefox on the same computer, the way
[Search measures itself](https://searchbrowser.app/measured).

25 December 2026 · Ryzen 7 3750H, 32 GB, Ubuntu 26.04.1 · Seek after 0.2 (WebKitGTK 2.52.6),
Brave 1.101.68, Chrome 159, Firefox 162 · a fresh profile each run, every browser set as it comes.

| Memory | Seek | Chrome | Brave | Firefox |
|---|---|---|---|---|
| No site open (2 January 2027) | **60 MB** | 519 MB | 578 MB | 917 MB |
| Five sites, a minute after opening them | 1,063 MB | **775 MB** | 877 MB | 1,454 MB |
| The same five, four minutes after | **683 MB** | 733 MB | 819 MB | 1,390 MB (one run) |
| Fifteen sites, two minutes after opening them | **1,053 MB** | 1,582 MB | 1,475 MB | not measured |
| The same fifteen, five minutes after | **716 MB** | 1,559 MB | 1,428 MB | not measured |
| Size on disk | 10 MB (2 January 2027): Seek 3.8, calls 3.9, the filter compiler 2.6 | 460 MB | 494 MB | 761 MB |

**What this says.** A page costs more in WebKit than in Chromium, and none of the engine settings tried changes that: with every
page loaded, Seek holds more than Chrome and Brave. What Seek does is keep fewer pages loaded. The one in front and the
one before it stay ready, more while they fit in 300 MB, and the others sleep once left for 2 minutes. So it settles below
both, and by more the more tabs there are.

**What it costs.** A tab that slept loads its page again when you come back to it, behind a picture of how it was. Chrome and Brave
had all of theirs ready. Settings, Tabs, "Keep recent pages ready, up to" sets how many stay.

With fifteen sites opened at once, Chrome and Brave had loaded all fifteen. Seek had loaded five, the one in front and the
first four behind it; the other ten load when you go to them. Before that rule (earlier the same day) Seek loaded them all: it peaked at
3,254 MB, now at 1,398 MB.

**What to know about it.**

- Memory is PSS, each process's own pages and its share of the shared ones, summed over every process of the browser.
- Medians of three runs for Seek, and for the others with no site open and for Firefox. Chrome and Brave with five sites:
  the mean of two. Fifteen sites: one run each.
- The five: Wikipedia's *Web browser*, apple.com, github.com, developer.mozilla.org and youtube.com, which is in front. The
  other ten are news sites, shops and references.
- Nobody touched the pages. Chrome's own Memory Saver acts after hours, not minutes.
- Plain WebKitGTK with none of Seek's code held 1,372 MB with the same five: the ad blocker saves memory too.
- Seek's engine isn't in its size: WebKitGTK is part of the system (about 125 MB), and shared with other apps.
- Seek and Brave had their ad blockers on, as they come. Seek's filter lists were there already.

The rows with sites are the Python Seek's figures; the Rust one takes about 40 MB less (`tests/rust_compare.py`).

**No site open**, 2 January 2027: one process, 12 seconds after the start, filter lists ready, on a hidden screen drawn by the
same graphics chip (Weston). It was 104 MB the day before, of which 51 were Seek's own; now 60 and 21. Where it had gone, from
a sample of every allocation: 28 MB to a second graphics context WebKit opens with its first object, 9 MB to GTK's list of
every icon in the desktop's theme, 4.5 MB to the spelling dictionary. The graphics and the
dictionary now wait for the first page, and Seek uses a small icon theme.
To run it again: `python3 tests/compare.py out.json` on the branch `python`.

## Loading pages

2 January 2027, Seek 0.3 and 0.4, the same computer and connection, a hidden screen drawn by the graphics chip. Each page was
opened three times in a new tab; the table has the quickest and the slowest.

| First thing on the screen | 0.3 | 0.4 |
|---|---|---|
| BBC News | 1.0 to 1.1 s | 0.4 to 0.5 s |
| A GitHub repository | 2.2 to 2.6 s | 0.7 to 1.8 s |
| A long Wikipedia article | 4 to 5 s | 0.4 to 2.6 s |
| A YouTube video begins to play | not in 11 s without a click | 3.7 to 6.7 s, once YouTube may start with sound |

Chrome, without anything in its profile, was still quicker where it was tried: GitHub 0.3 to 0.6 s, BBC 0.2 s, and the video 1.3 to
1.8 s. Much of what is left on YouTube is the time its own scripts take in WebKit.

What one request costs the page's main thread, with the ad blocker on: 3 ms before and 0.8 now, or 7 and 1.6 for an address a
thousand letters long. Without the ad blocker it is 0.1 to 0.3.

## Where the comparison in the README is from

Memory and size are the measurements above; Vivaldi and Zen weren't measured. The rest was read in December 2026:

- **Chrome:** [its ad blocker](https://support.google.com/chrome/answer/7632919) removes ads on sites that break the Better Ads
  Standards; [side tabs](https://support.google.com/chrome/answer/2391819) and
  [split view](https://support.google.com/chrome/answer/16971124). Whether usage reports are on in a new Linux install wasn't checked.
- **Brave:** [side tabs and split view](https://brave.com/whats-new/); its [product analytics](https://support.brave.app/hc/en-us/articles/9140465918093-What-is-P3A-in-Brave)
  can be turned off, and are on by default according to [Brave's own issue](https://github.com/brave/brave-browser/issues/21275) of 2022.
- **Firefox:** [split view](https://support.mozilla.org/en-US/kb/split-view-firefox),
  [usage data](https://support.mozilla.org/en-US/kb/technical-and-interaction-data), and
  [tracking protection, which isn't an ad blocker](https://blog.mozilla.org/futurereleases/2018/10/23/the-path-to-enhanced-tracking-protection/).
- **Vivaldi:** [its ad blocker starts on "light"](https://vivaldi.com/features/ad-blocker/);
  [every installation reports an ID once a day](https://vivaldi.com/privacy/browser/), to count users.
- **Zen:** [its features](https://zen-browser.app/), [no telemetry](https://zen-browser.app/privacy-policy/),
  [no phone version](https://docs.zen-browser.app/faq), and [tracking protection](https://docs.zen-browser.app/security) as in Firefox.
