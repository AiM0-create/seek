# Search teardown 2: address field, navigation, history, bookmarks

This was read from Search's source; nothing was run. Paths are in `Sources/Search/`. Much of this area's logic lives in `Browser.swift`:
- `destination` (~:420)
- `submit` (~:10218)
- `guess` (~:9623)
- `placeOffers` (~:9883)

The header comment of Address.swift still says "there is no search here", which is out of date: words that aren't an address now go to the search engine.

## 1. Typed text → address or search (`Browser.destination`, `Address.url`)

**When you press Return**, the first of these that applies wins:
1. If the picked row is an open tab, Seek switches to it.
2. If the picked row (or the top row) is a command, it runs.
3. If the text is another app's address, that app opens it (`Address.otherApp`). This applies only when no row is picked, no grey ending is shown and no site chip is set. The text must be a `scheme://…` address with no spaces, whose scheme isn't one of Search's own, nor `javascript`, `blob` or `search`, and which another installed app handles.
4. Otherwise the page to open is the picked row's address, or the typed text plus the grey ending, or `destination(typed)`.

**`destination` tries, in order:**
1. the site chip;
2. an existing local file (`/…` or `~/…`; the disk is checked only on Return);
3. `Address.url`;
4. a keyword;
5. the default engine.

If nothing fits, the field shakes for 0.5 s and gets a red border at 35% opacity.

**`Address.url` rules:**
- Empty text, or text with any space → not an address.
- Text with `://` is accepted only for the schemes `http`, `https`, `file`, `about`, `data` and `search`.
- `about:` and `data:` are taken as they are.
- The "head" is everything up to the first `/`, `?` or `#`. A head containing `@` is taken as an email and refused.
- A `[::1]` head opens over `http://`.
- **What counts as a host:**
  - `localhost`;
  - an IPv4 address (0–255 four times);
  - otherwise at least 2 labels (letters, digits and `-`, with no `-` at either end) **and a top-level domain of 2+ letters**. So `1.2.3` reads as a version number.
- **http instead of https** for local addresses, because a local server "almost never has a certificate":
  - `localhost` and `*.localhost`;
  - local network names: `.local`, `.lan`, `.home`, `.home.arpa`, `.localdomain`, `.internal`, or a bare word;
  - `127.0.0.1` and `0.0.0.0`;
  - private ranges: 10/8, 192.168/16, 172.16–31.
- `0.0.0.0` is rewritten to `localhost`, because WebKit shows nothing at all for it.

**Showing and copying addresses:**
- `editable(url)` is the text shown while editing. It drops `https://` and a bare trailing `/` only if typing the result back gives the same address.
- Copying the whole shortened text copies the full address.

**Return with modifiers:**
- ⌘Return opens in a background tab; ⇧⌘Return in a tab in front.
- ⇧Return uses a separate "Shift-Return engine", ignoring the picked row, the ending, the chip and keywords.

**→ Linux, S:**
- Port the rules exactly, in pure Python. Test the edge cases, because `urllib.parse` behaves differently from Foundation's URL parser.
- `Gio.AppInfo.get_default_for_uri_scheme` replaces the macOS lookup for other apps' addresses.

## 2. Suggestions (`placeOffers`)

**What goes into the list:**
- **At most 3 places.**
  - Bookmarks come first. Once the list has 2 rows, the top history row (the "front door" the grey ending completes to) takes the third slot.
  - Then come history rows, then bookmarks found only through a typo.
  - Duplicates are removed.
- A search row is added if the text isn't an address.
- **Commands:**
  - an exact command name is put **first**;
  - a near command is put at the end;
  - up to 4 more commands and Settings pages, matched by word prefix, follow at the end.
- A visited row that is a search results page is shown as "searched": the words plus the site.

**The grey ending** (the completion shown as selected text):
- It's drawn in ink at 12% opacity.
- With one typed letter it completes only towards a visited "front door" with no path. So "x" becomes x.com.
- The completed text must turn back into the same address.
- Backspace clears the ending for that one keystroke.

**History score** = `fit × log(2 + popularity)`:
- **Popularity** is frecency over address "trails": `host`, then `host/a`, then `host/a/b`, then the full address. Each visit counts `count × e^((last−epoch)/30 days)`.
- **Fit:**
  - **4**: the address (without scheme or `www.`) starts with the typed text;
  - **3**: a word in the host starts with it;
  - below 3 typed characters, nothing lower counts;
  - **2**: every typed word starts a word of the title or address;
  - **1**: every typed word appears somewhere.
- 48 well-known sites (Google, GitHub and so on) score `fit × log 1.5` until you have visited them.
- A typo pass runs only when there are too few results and 3 or more characters are typed.
- Ties go to the shorter address.

**Bookmark score:**
- Needs at least 2 characters, and every word must fuzzy-match.
- **3** if the address starts with the text; **2** if the title (or a title word) starts with it; **1** otherwise; **0** if it matched only through a typo.

**Other suggestion lists:**
- **⌘K switcher:** open tabs, most recently used first. It shows 6 with the field empty and 3 while typing, plus a last row that opens or searches. With ⌘ held, pressing K again steps down the list, and releasing ⌘ takes the row.
- **⌘T popup:** up to 3 open tabs and 2 pins.

**Look:**
- The list overlays the page under the field, so the field never moves.
- Each row has a 13 pt title and a 12 pt muted address, with 9 pt corners. The picked row is drawn in `wash`, the hovered one in `hover`.
- Icons come from the cache only, never fetched while typing.
- The field: 22 pt text, 14 pt padding, radius 14, lifted 60 pt above the centre of the page.
- The page behind is covered with the ground colour at 74% opacity.

**→ Linux, M:**
- A `Gtk.ListBox` overlay under the field, with a capture-phase key controller.
- For the ending: `set_text` plus `select_region`, guarding against the change signal firing again.

## 3. Typo forgiveness (`Fuzzy.swift`)

- **Allowed edits:** 0 for words under 4 characters, 1 for 4–7, 2 for 8 or more.
- It uses Damerau distance, where swapping two letters counts as one edit, measured against the start of each word.
- The first letter must match, or the first two letters must be swapped.
- `abbreviates("dwn","downloads")` matches letters in order, anchored at the first. It's used for commands.

**→ Linux:** S, pure Python.

## 4. Keywords and engines

- A keyword is `{keyword, template}`, such as `yt` → `…results?search_query=%s`. The template must contain exactly one `%s`, and not in the host.
- The words are percent-encoded except for `A-Za-z0-9-._~`.
- **Built-in engines:** google, duckduckgo, bing, ecosia, startpage, kagi, brave, qwant, plus a custom one (which may use `{searchTerms}`).

**→ Linux:** S.

## 5. Tab to search a site (`SiteSearch.swift`)

**Built-in sites:** 16, with aliases.
- Google, Reddit, YouTube (`yt`), X, ChatGPT (`gpt`), Claude, Perplexity, Wikipedia (`wiki`, in your language), GitHub (`gh`), Stack Overflow (`so`), MDN, Amazon (by region), Maps, IMDb, Spotify, Figma Community.

**Matching:**
- Needs 2 or more characters and no `/`.
- It matches the start of the site's name, its host or an alias.
- A site named in full wins. Otherwise built-in sites come first, then the shorter name, then the one you've visited more.
- **Override:** a site with **10 or more visits, at least 3× the first's**, takes the top place.

**What you do:**
- **Tab** turns the match into a chip: the site's icon and name, 22 pt high, radius 7.
- Backspace on an empty field, or Esc, removes the chip.
- With a chip set, the list shows a search row plus your past searches on that site (5 with the field empty, 3 while typing). Past searches are read back out of history addresses: at most 50, each 200 characters or fewer.

**Learning new sites from OpenSearch:**
- It looks for `link[rel~=search]` with the OpenSearch type, over https, on the same registrable domain only.
- The fetch sends no cookies and reads at most 64 KB, with a 10 s timeout.
- Learned sites are kept in `search-sites.json`, at most 40.

**→ Linux, M:**
- Run the lookup in Seek's own script world.
- `Soup.tld_get_base_domain` gives the registrable domain.

## 6. Search-engine suggestions (`EngineSuggest.swift`)

- **Off by default.** Never asked from a private tab, from ⌘K or for a keyword.
- **Timing:** 120 ms debounce, give up after 0.8 s; at most 6 rows; at most 80 typed characters.
- **Nothing is sent** if the text:
  - is an address, or has a scheme or path prefix;
  - is a single token containing `.` or `/`;
  - has an email-like token;
  - looks like a secret: 12+ characters mixing letters and digits, 9+ digits or dashes in a row, or 24+ characters that look like base64.
- An older answer's rows stay while they still match what you're typing.

**→ Linux:** S, with `Soup.Session`.

## 7. Switching to an open tab

- A row of the open-tab kind switches to that tab instead of loading the address again.
- Open tabs are kept out of the ⌘L list on purpose ("⌘K exists for those"). They are mixed in only for the empty half of a split, the ⌘T popup and the launcher.

## 8. History (`History.swift`)

**Storage:**
- One file per profile, `history.json`: a list of `{url, key, title, count, last}`.
- An unreadable file is moved aside, never lost.
- The identity of a page: lowercase scheme and host, no user name, password or fragment, and an empty path becomes `/`. Only http(s) pages are kept.

**What's counted:**
- **A visit to a deep page also counts for its home page**, because "nobody types a domain meaning to land halfway down it".
- **Cap:** 2,000 entries, ranked by `count × e^(−days/30)`. Up to 250 more are held in memory before pruning.
- **Saving:** writes are delayed 1.5 s after a change, and made off the main thread.
- **Importing:** counts take the larger value instead of being added, so importing twice doesn't double them.
- The History window (Recall) filters as you type, deletes rows and clears "since…". Downloads are remembered in `downloads.json`.

**→ Linux:** M. Seek uses SQLite today, which is fine to keep; adopt the scoring.

## 9. Bookmarks and the Home grid

**Storage:**
- `bookmarks.json` holds a tree of `{id, title, url|null, children|null}`. A missing url means a folder; an empty title means "show the icon only".
- **Import and export use Netscape HTML.** Reading is forgiving, and only http(s) links are kept. Merging goes folder by folder, by title, and skips an address already at the same level. "Replace Bookmarks…" swaps the whole tree.

**Home grid** (the top-level folder named "Home"):
- Up to 16 sites, 4 per row. Tiles are 50 pt tall with an 8 pt gap and radius 14.
- It shows only on a blank tab with an empty field.

**Home tiles** (opt-in):
- Up to 12 chips, 28 pt high. You can add, edit, delete and drag to reorder them, and every action works from the keyboard.
- Addresses must be http(s), with no credentials, and 2,048 bytes or fewer. Names are cleaned of text-direction control characters and cut to 60 characters.

**Bookmarks bar:** 30 pt high; what doesn't fit goes into a » menu.

**→ Linux:** M. `html.parser`, `Gtk.FlowBox`, and drag-and-drop for reordering.

## 10. The address at rest (`AtRest`, `AtRestLine`)

**Layout:**
- The subdomain is dim, and is cut from the left when space is short.
- **The registrable domain is in ink, medium weight, and never cut.**
- The port is a dim tail.
- `www.` is dropped only when the host has more than 2 labels.

**Warnings:**
- Plain http to a host that isn't this machine shows "Not secure" before the name.

**Look-alike protection for international names:**
- Unicode is shown only if every label is safe; otherwise the whole name is shown as punycode.
- **Allowed scripts:** Latin with accents, CJK, Hangul, Arabic, Hebrew, Thai, Devanagari.
- **Refused:**
  - Cyrillic and Greek;
  - the confusable letters `ı ĸ þ ð ŀ ŉ ſ`;
  - CJK strokes (`ー ノ 一 …`) next to Latin;
  - two non-Latin scripts mixed together.

**Other kinds of page:**
- A local file shows its file name.
- An extension page shows "Extension page"; anything else that isn't a website shows "Not a website".

**→ Linux, S–M:**
- `Soup.tld_get_base_domain` for the registrable domain.
- GLib's hostname functions for punycode.
- Pango markup, with `EllipsizeMode.START` on the subdomain.

## 11. Copy Clean Link

**What it removes:**
- On any site: `utm_*`, `fbclid`, `gclid`, `dclid`, `gbraid`, `wbraid`, `msclkid`, `yclid`, `twclid`, `ttclid`, `mc_eid`, `igshid`, `igsh`, `_hsenc`, `_hsmi`, `mkt_tok`.
- On YouTube and Spotify only: `si`.

**What it never touches:** addresses with `x-amz-signature`, `x-goog-signature`, `signature` or `sig`, because changing them would break the signature.

**What it keeps:** the order of the remaining parameters, their encoding, and the fragment.

**→ Linux:** S, and easier than on macOS. WebKitGTK's `context-menu` signal gives the link's address directly, so no clipboard polling is needed.

## 12. The link status line

- **Off by default.**
- **Look:**
  - A capsule 26 pt tall with 12 pt text, cut in the middle.
  - At most `min(60% of the width, 640)` wide, 10 pt from the bottom-left corner.
  - It hides 0.12 s after the pointer leaves a link.
  - It moves to the right if the pointer gets close to it.

**→ Linux:** S, and simpler than Search's script. Use WebKitGTK's `mouse-target-changed` signal, with no JS.

## 13. The field from any app (Launcher, HotKey)

**On macOS:**
- A global hotkey, suggested ⇧Space.
- It opens a panel that takes keys without bringing Search forward. Return opens the page or switches to the tab that has it; Esc gives focus back to the app you were in.
- The text you were typing is kept for next time.

**→ Linux, L:**
- **No global hotkey on Wayland.** Use the GlobalShortcuts portal (GNOME 48+, KDE), or have the user bind a key to `seek --launcher` in their desktop settings.
- **No floating over other apps.** Use a small undecorated window instead.

## 14. Smaller features

| Feature | What it does | → Linux |
|---|---|---|
| AddressCommands | Command names run on Return: settings, new tab, private tab, bookmarks, history, downloads… Near matches are only offered. | S, through `Gio.Action` |
| Links | Seek as the default browser, with links held until the window is ready | S: `.desktop` file with `x-scheme-handler/http(s)` |
| Webmail | `mailto:` opens Gmail, Outlook, Fastmail or Proton | S, in `decide-policy` |
| AppSites | "Always let site X open app Y" | S |
| GoToSelection | Right-click a selected address: "Go to example.com" | S |
| PageFind | Find on page in Search's own script world, up to 1,000 matches | S: `WebKit.FindController` |
| DataPages | XML and JSON shown as a folding tree | M |
| LocalText | A local file shown as text if it's UTF-8, has no NUL bytes and is ≤ 5 MB | S |
| ImageBackdrop / ImageMenu | A lone image on dark grey; Download and Copy Image (max 50 MB) | S |
| Swipe | Two-finger back and forward, with a disc at the edge | Built into WebKit; the disc is M |
| AutoScroll | Middle-click scrolling: 12 px dead zone, speed `min(60, ((d−12)/10)^1.4)` | S, same JS |
| CompositionReturn | Ignores Return while typing Chinese or Japanese is unfinished (keyCode 229) | S, same JS |
| ShortcutsPage | Change any shortcut | M |
| Substitutions, Handoff | macOS text replacements; handing a page to Apple devices | n/a |

## What to port first

1. **The address rules plus keywords and engines.** Everything else in this area depends on them, and they're pure, testable code. S.
2. **History ranking with trails, and the home-page credit.** M.
3. **The grey ending.** M.
4. **Typo forgiveness.** S.
5. **Bookmarks, with Netscape import and export.** M.
6. **Tab to search a site**, with past searches. M.
7. **Switching to an open tab, and the ⌘K switcher.** S–M.
8. **The status line**, through `mouse-target-changed`. S.
9. **The address at rest, with look-alike protection.** S–M.
10. **Copy Clean Link and the Home tiles.** S + M.

The launcher waits until Seek has a single-instance command-line entry point.
