# Search teardown 4: its own pages, look, media, page tools

Read from Search's source; nothing was run. Paths are in `Sources/Search/`.

## The palette and motion (Design.swift)

Colours are given as light / dark, as greys out of 1.0:

| Token | Light | Dark | Used for |
|---|---|---|---|
| ground | 1.0 | 0.11 | cards and pages |
| ink | 0.09 | 0.93 | text |
| muted | 0.55 | 0.58 | secondary text |
| faint | 0.83 | 0.32 | placeholders, a switch that's off |
| hairline | 0.91 | 0.20 | 1 pt borders and rules |
| wash | 0.937 | 0.175 | fields, the tab you're on |
| hover | 0.965 | 0.15 | under the pointer |
| frame | 0.955 | 0.075 | the window around the page |
| safe | #14803D | #4ADE80 | the only colours that aren't grey |
| unsafe | #B5540A | #FABF24 | |

**Translucent greys:** black at some alpha in light mode, white in dark, so they tint correctly over a space's colour or glass.

**Motion:**
- **glide** is a spring with response 0.34 and damping 0.82; **settle** is 0.30/0.86; **quick** is an ease-out of 0.14 s.
- **Low Power Mode or heat:** all three become an ease-out of 0.16 s ("10 frames, over before a missed one shows").
- **Reduce Motion:** no animation at all.
- **The column fold:** out 0.14/0.86, in 0.13/1.0. Pressing gives a 0.97 scale.

**Sizes:**
- card gap 8, card radius 10;
- tab 186; pinned tab 30;
- column 232 (120–440);
- address field 560.

## Plate: the kit every panel is built from

Settings, History, Downloads, Bookmarks, Passwords, Archive, What's New and Import all use it.

**As a card:**
- 560 wide by default; ground colour, radius 16, a 1 pt hairline border.
- Shadow: black at 16%, radius 34, y +12.
- Title 17 semibold, with a close button; padding 22 at the sides, 18 at the top and 14 at the bottom.

**As a tab** (`search://…`):
- No card, shadow or close cross.
- Title 22 semibold, 44 from the top; content in a centred column with 22 at the sides.

**Parts:**
- **Door** (icon button): 26×26, radius 8, wash when on, the hover grey under the pointer. A long press of 0.35 s opens a menu.
- **Card:** radius 11, hairline border.
- **Rule:** a 1 pt hairline, inset 14 (0 in Settings).
- **Line:** title 13 in ink, detail 11.5 muted (at most 3 lines), padding 14 by 11.
- **Caption:** 11.5 medium, muted.
- **Hunt** (search field): magnifier 11, text 13, padding 12 by 8, wash fill, radius 10.
- **Nothing** (empty state): 13 muted.
- **QuickIcon:** a 24×22 capsule.
- **Quick:** a text capsule, 11.5, padding 8 by 4. It never wraps, because "Resume, Retry and Remove broke in the middle of a word".

**Controls in Settings:**
- **Switch:** a 30×18 capsule, ink when on and faint when off, with a white knob. Deliberately "in ink rather than in blue".
- **Segmented:** a wash track with radius 9; the chosen segment is ground colour, radius 7, and slides between options.
- **Pill:** 11.5 text with a hairline outline; filled with ink when it's the main action.
- **Steps:** a − value + capsule, 24 high. Clicking the value resets it.
- **Group title:** 10.5 semibold capitals, at 62% ink.
- **Setting row:** a 26×26 icon tile (wash, radius 7), title 13, detail 11.5 muted. An (i) button shows the longer explanation.

**→ Linux (S):**
- A `plate.css` with these tokens, plus a few reusable widgets.
- Override libadwaita's blue accent with ink.

## Settings and its search (Settings.swift, SettingsIndex.swift)

**Layout:**
- As a card it's 720×540, radius 16.
- **The rail on the left** is 196 wide, wash at 45%, with a "Find a setting" field (28 high, ⌘F).
- **Sections, in three blocks:**
  1. What's New, General, Appearance, Themes, Tabs, Browsing, Spaces & Pins;
  2. Passwords, Privacy, (AI), Extensions, Keyboard & Mouse;
  3. About.
- **Section rows** are 30 high. **One white pill glides between them**, and it is the same pill, never made again.

**While searching:**
- The pill hides. Each section shows a count of its matches, and sections with none dim to 40%.

**On each page:**
- **An ADVANCED fold at the foot** holds the rare switches.
- **"Your earlier choices"** shows retired switches, but only to people whose stored value differs from the default.
- **A row that depends on another** appears only while its parent applies. In search results it shows dimmed, with a reason such as "Only with the tabs across the top".

**The search itself:**
- **Each row's search text is made once:** its title, detail, longer text, group, page, synonyms and settings keys, lowercased.
- **Every word typed must match.** A word of one letter matches only the first letter of a word ("a lone d was in 175 rows"). Longer words match anywhere.
- **Results** come in the order the settings are declared, 120 ms after typing stops.

**Defaults worth copying:**
- **Look:**
  - the column on the left;
  - the page as a card;
  - the current tab shows its address;
  - the loading line off;
  - fading scroll bars off;
  - smooth wheel scrolling **off** ("each notch cost about four times the CPU").
- **Memory:**
  - tabs sleep after **30 min**;
  - tabs that close themselves: never.
- **Search and pages:**
  - engine suggestions off;
  - Peek **on**, with shift-click;
  - floating video **on** when you leave the tab.
- **Privacy:**
  - Shield, GPC, click-ID stripping and **HTTPS first** all on;
  - sites may ask for notifications: on.
- **Passwords:** offer to save, and fill in, both on.
- **Developer mode for local sites:** on.

**→ Linux (M, mostly entering data):**
- Port the index table as a Python list.
- A `Gtk.Stack` for the sections, beside a ListBox rail.

## Welcome (first run)

**The frame:**
- It covers the window; content at most 520 wide.
- **Pages slide** ±40 pt with a fade, on the glide spring.
- **Foot:** page dots, Back/Skip, and an ink capsule button, "Continue" or "Start browsing".

**The pages:**
1. **The logo, "Search", one line about what it is, and the sync switches.** "Nothing starts until you leave this welcome."
2. **Bring things over:** choose an installed browser, see what it can bring, switch passwords, bookmarks and history on or off, then "Bring them in". The result reads like "N passwords · N bookmarks · N places".
3. **Two ways to hold it:** a sidebar or a tab strip, each shown as a small drawn window. Tabs show letters or icons. "Coming from Arc?" offers Set Up Like Arc.
4. **Links from other apps:** "Make Search the default", plus a few keys worth knowing.
5. **(Optional) email** for news. Seek doesn't need this.

People who used an older version never see it.

**→ Linux (S–M):** `Adw.Carousel`, or a `Gtk.Stack` with a slide transition; `xdg-settings` for the default browser.

## Dark pages for sites that have none (Dusk)

**When:** only when the setting is on and the window is dark.

**How it decides a page is light:** it measures and never trusts what the site declares.
- A 48 px wide snapshot is taken just before the first paint, and again when the theme changes.
- Each pixel's luminance is worked out in linear sRGB; a pixel above 0.35 is lit.
- The page counts as dark if fewer than half its pixels are lit.

**What is remembered:**
- The results are kept in memory only ("kept, it would be a list of every site visited").
- ⇧⌘D flips a site by hand, and is stored only when it disagrees with the measurement.

**The preferred way: "twins"** (needs CSS relative colours):
- For every CSS rule that sets a colour, a twin rule is added: the same selector inside the same @media/@layer wrappers, in a style sheet that comes later. So the cascade resolves exactly as the site's did.
- The browser does the colour maths with `oklch(from <orig> L' c h / alpha)`, keeping hue and chroma:
  - text: `L' = max(0.25+0.75l, 0.87−0.5l)`;
  - backgrounds: `L' = min(l, min(0.8l, 0.6−0.4l) + 1.2c)`;
  - borders: `min(0.9l, 0.75−0.45l)`.
- Gradients have each colour stop rewritten. Multiply blend modes are undone.
- Style sheets from other origins are read from computed styles, never fetched again.
- **There's a budget:** at most 2,000 twin sheets and 8 M characters. Past that it uses the fallback.

**The fallback:**
- `html{filter:invert(1) hue-rotate(180deg) contrast(.85)}`.
- Pictures get exactly the reverse.
- Google Docs, Sheets and Slides never get the fallback.

**→ Linux (M, very visible):** `get_snapshot` plus the same JS, in Seek's own script world. WebKitGTK 2.44+ supports relative colours and `adoptedStyleSheets`.

## Reading mode (Reader.swift)

**Finding the article:**
- **Candidates:** `article, main, [role=main], .post, .entry, .article, .content, #content, div, section`.
- **Score:** 0 unless the element has at least 2 paragraphs and 400 letters of paragraph text. Otherwise `letters × (1 − link text / all text)`. An earlier per-link penalty "punished every article with citations" (#757).
- **Nesting:** an inner element replaces its outer one if `score × 1.25 > outer`. The outer one wins only if it is more than 1.25× the inner, because "the box around an article and its comments scores a little above the article".

**Cleaning up:**
- The lead image is looked for up to 4 levels out.
- Images use their `currentSrc`; 1 px placeholders are dropped.
- Anything that was hidden on the page is removed.
- Newsletter boxes with fewer than 3 paragraphs are dropped.
- Only video, chart and map frames are kept.

**Look:**
- At most 38em wide; body 18px with line height 1.72 in `ui-serif`; h1 30/600 in sans.
- Light #fff / #171717; dark #1c1c1c / #e0e0e0, with images at 0.92 brightness.

**A Markdown version** (`rel=alternate type=text/markdown`, or `url + ".md"`) is used when it exists. It's off by default.

**→ Linux (S–M):** all of it is JS and CSS.

## Downloads

**The panel:**
- A Plate card, 560 wide: "Current downloads" and "Completed".
- **The list** fades 24 pt at the top and bottom when there's more to scroll, and is at most 420 high.
- **States:** Downloading, Stalled (no bytes for 10 s), Paused, Failed, shown as "x of y".
- **Actions:** pause and resume only for requests that can be replayed. Retry for failures. Drag a finished row out as a file.
- **Remembered:** 50 per profile, in `downloads.json`.

**The pop-up by the button (DownloadsFloat):**
- The same content, growing from the button's corner on the settle spring.
- It never takes keyboard focus.

**The fly-in (DownloadFlight), off by default:**
- **What flies:** the file's icon (32 pt), from where you clicked (only if that was under 2 s ago) to the downloads button.
- **Path:** a 0.6 s curve whose highest point is the higher end minus 180 pt, never closer than 6 pt to the top of the window.
- **Timing:** ease-in-out cubic.
- **Scale:** `(1−0.5t)·(1+0.55·sin(π·min(1,1.15t)))`.
- **Fades:** in over the first 20%, out over the last 12%.
- **Landing:** the button pulses to 1.35× over 0.12 s and back over 0.18 s.
- **With the column folded:** a 24 pt tab slides in from the corner instead, shows a ring and then a check, and leaves after 1.06 s.

**→ Linux (M):** `WebKit.Download` signals; the fly-in drawn over the window with a tick callback.

## Themes for the new tab

- **Families:** Off, Solid colour, Gradient, Image.
- **Solid colours:** #E8DFD0 (the default), #F3D9CF, #D9E4D3, #D3DFEA, #E4D8EC, #2B2B2E.
- **Gradients:**
  - Dusk #E9B8A0→#8E86B8 at 150°;
  - Sea #BFE0DC→#5E8FA8 at 160°;
  - Peach #FBE0C8→#F0A58F at 135°;
  - Mint #DDF0DC→#8FC7AA at 140°;
  - Mono #F1EFEB→#B9B5AE at 90°.
- **Sliders:** angle and intensity.
- **In dark mode** the colours are multiplied by 0.42.
- **A live preview**, 480×300.

**→ Linux:** S.

## Glass

- The window becomes translucent and blurred, tinted by the space's colour.
- The blur is drawn only around the page card, never under it, because blur made "WindowServer the top user of the GPU".
- **→ Linux: impossible** on Wayland without a compositor protocol for blur. Skip it, and offer a flat tint with grain instead.

## Media

**Floating video:**
- **The whole page view moves into a small floating window**, and everything except the video is hidden with CSS.
- **Size:** 440×247, at least 260×146, radius 14.
- **Moving it:** a two-finger flick sends it to a corner; it docks to a screen edge, leaving a 10 pt sliver.
- **→ Linux (M–L):** Seek already moves the view. GTK can't keep a window on top under Wayland; on X11 it can.

**Picture in picture, and Meet's own little window:** impossible in WebKitGTK.

**Media keys:**
- 10 s after a tab goes quiet, its paused media is muted so the system's media keys go back to another app.
- **→ Linux:** portable. GStreamer's MPRIS support varies.

**Video keys:** Space and ←/→ (±5 s) on a focused video with native controls. **→ Linux:** S.

**LiveRate:** avoids playback-rate steps that cross exactly 1.0. **→ Linux:** probably not needed with GStreamer; test first.

## Page tools

**Find bar:**
- A capsule in the top-right corner. Matches are counted in Search's own script world, up to 1,000.
- **→ Linux (S):** `WebKit.FindController`.

**Capture (Snap):**
- Drag a region, click an element, or take the whole page.
- Limits: 30,000 px tall, 64 M pixels.
- Saved to the clipboard and as a PNG in Downloads.
- **→ Linux (M):** `get_snapshot` plus a crop.

**Export as PDF (PDFUnclip):** a box that scrolls inside the page is expanded first. **→ Linux (S):** the same JS before `WebKit.PrintOperation`.

**Translate:** Apple's on-device framework. **→ Linux (L):** the JS ports, but needs an offline model such as Bergamot.

**Your own CSS per site (SiteStyles, like Arc's Boosts):** kept in `styles.json`, injected before the first paint. **→ Linux (S):** `UserStyleSheet`.

**User scripts:** off by default; never in private tabs. **→ Linux:** S.

**Web Inspector:** **→ Linux (S):** the public API.

## Search's own pages

**Addresses:** `search://settings|history|downloads|bookmarks|passwords|archive|import|release-notes`.
- One tab of each kind per window, with no web view behind it.
- **→ Linux (S–M):** a `Gtk.Stack` page shown in place of the WebView.

**What's New:**
- After an update, one calm card (420 wide) with counts of features and fixes.
- It never comes back for that version.

**Updater:** Linux packages handle updates.

## What to port first

1. **The Plate kit and the palette CSS.** S.
2. **Settings, with its search.** M.
3. **Dark pages (Dusk).** M.
4. **Reading mode.** S–M.
5. **The find bar.** S.
6. **The downloads panel, then the fly-in.** M.
7. **Welcome.** S–M.
8. **Themes.** S.
9. **Your own CSS per site, and user scripts.** S.
10. **Floating video, video keys and media keys.** M.

**Skip:**
- Glass;
- picture in picture, including Meet's;
- the full-screen fixes;
- the updater;
- Translate, until an offline model is available.
