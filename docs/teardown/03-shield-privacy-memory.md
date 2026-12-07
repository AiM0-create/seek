# Search teardown 3: ad blocking, privacy, permissions, memory

Read from Search's source; nothing was run. Paths are in `Sources/Search/`; line numbers are approximate.

## The big finding: Search doesn't ship EasyList

- **Search's built-in Shield list is written by hand and is under 100 rules** (`Shield.swift:161-266`):
  - about 50 third-party domains;
  - about 25 cosmetic selectors, all whole class names only ("a generous cosmetic list is how a blocker starts eating the page");
  - a few rules for particular sites;
  - the YouTube, SoundCloud and Reddit rules.
- **Converting public filter lists** (`FilterRules.swift`) **runs only for custom filters you opt into**: your own text, plus HTTPS subscriptions.
- That is a big part of why Search stays small and fast. Seek compiles about 165,000 Brave/uBlock rules: 82 MB of profile data, plus a compile spike in the window process.

## How Search avoids the `redtube.com#@#svg` bug

- **Every cosmetic exception line is dropped and counted as "skipped".** That covers `#@#`, `#?#`, `#$#`, `#%#`, `#@?#`, `#@$#` and `#@%#` (`isUnsupportedCosmetic`, `FilterRules.swift:110`).
- **Site-specific `##` rules** are scoped with `if-domain:["*site"]`.
- **Generic `##` rules** stay unconditional, joined 1,000 selectors per rule.
- **A domain list that mixes includes and `~excludes` is skipped.** WebKit can't put `if-domain` and `unless-domain` on one trigger (`:140`).
- **The price:** a generic selector that EasyList excepts on some site still hides there. Search accepts over-hiding rather than inventing a global rule.

## FilterRules: converting a list to WebKit rules

**Limits:**
- 150,000 rules per list (WebKit's cap), at most 8 lists.
- 1,000 generic selectors joined into one rule.

**Order** (the `Kind` enum): generic, generic exceptions, site cosmetics, cosmetic exceptions, network blocks, network exceptions.
- **Every exception is `ignore-previous-rules`**, so where it sits decides what it undoes:
  - `$generichide` undoes generic cosmetics only;
  - `$elemhide` undoes all cosmetics;
  - `$document` and plain `@@` rules undo everything for that address.
- **Exceptions are copied into every list**, because `ignore-previous-rules` only works inside its own list. Space for them is reserved in each one.

**Network rules:**
- **Options kept:**
  - `third-party` / `1p`;
  - `match-case`;
  - `domain=` (lists that mix includes and excludes are rejected);
  - resource types: `xmlhttprequest` becomes `raw,fetch`, `subdocument` becomes `child-document`.
- **Options dropped:** `$redirect`, `$removeparam`, `$csp`, `$badfilter`, `$header` and so on.
- **`||host^` gets a short prefix**, `^[a-z]+://([^/?#]*[.@])?host[/:]`, because with about a million of them "WebKit compiles and matches the long one far slower".
- **Exceptions keep a strict, longer pattern**, so `allowed:x@tracker` can't slip through.
- **A trailing `^` becomes two rules**, a separator or the end of the address, because WebKit has no "or".
- **Regex rules are allowed only in a safe subset:** 512 bytes or fewer, no groups or `|`, and never matching an empty string.
- **No scriptlets and no procedural filters at all**, such as `:has-text(` or `:xpath(`. Plain `:has()` passes, because WebKit supports it.

**Compiling and caching:**
- Conversion runs off the main thread.
- Each list's name is `office-shield-custom-<sha256 of the JSON>-<n>`, so an unchanged list is found in the store instead of compiled again.
- A manifest fingerprint skips conversion at launch altogether: the format version, a hash of your text, and each cached file's modified time, size and inode.
- Only one compile runs at a time. The old lists stay in place until every new one is ready.

**Subscriptions:**
- HTTPS only, with every redirect checked again.
- Sent without cookies; 15 s timeout per request.
- At most 50 MB, and the file must be UTF-8.
- Each list is refreshed every 24 h. The cached copy is compiled first, so "a slow subscription never holds up the rules already available".

**→ Linux (S/M):**
- **The same JSON works directly** with `WebKit.UserContentFilterStore`.
- **Port FilterRules** as a pure Python function, about 280 lines.
- **Or, to keep adblock-rust:** strip `#@#` lines from the input before conversion, and copy the exceptions into both of Seek's groups (ads and cookies).

## Shield in each tab

- **Pausing on a site removes the filters from that tab's content manager.** It isn't an allow rule. The check happens in `decidePolicyFor` on main-frame navigations.
- **Pause matching:** the exact host, or a suffix only if the paused site contains a dot.
- **A race at launch:** the restored front tab "started loading 50–150 ms before the list was ready". So the first loads wait until the list is ready, or has failed, or **1 s** has passed.

**→ Linux (S):** `UserContentManager.add_filter` / `remove_filter` in `decide-policy`, and hold the first `load_uri` until the filters have loaded.

## YouTube, SoundCloud, ad-blocker walls

**YouTube network rules:**
- Blocked on YouTube's own hosts:
  - `/api/stats/ads`, `/pagead/`, `/ptracking`, `/get_midroll_info`;
  - `/youtubei/v1/player/ad_break`, `/pcs/activeview`, `qoe?…adformat=`.
- `imasdk.googleapis.com` and `google.com/pagead/` are blocked only on YouTube, because "other sites' players may need the SDK".
- **`ignore-previous-rules` for `static.doubleclick.net/instream/ad_status.js`, placed after the doubleclick block in the same list.** This passes YouTube's blocker check.

**YouTube page-world script:**
- It wraps `JSON.parse`, `Response.json`, and `ytInitialPlayerResponse` / `ytInitialData`.
- It deletes `adPlacements`, `adSlots`, `playerAds` and `adBreakHeartbeatParams`, but only in objects shaped like YouTube's. Any other shape passes through unchanged.
- It fakes a 200 response for ad-report addresses, because "YouTube counts a failure as a blocker".
- It keeps the anti-adblock wall dormant.
- It restarts playback when the video is stuck at 0:00 (at most once a minute, retried after 2.5 s). Never for playlists, Music or Shorts, and never for a video you paused.

**YouTube skipper (isolated world):** while `.ad-showing` is set, it mutes the video. It never speeds ads up, because "pre-roll… plays in under 40% of its length [counts as] a blocker". It never seeks either.

**SoundCloud:**
- Blocks `api-v2.soundcloud.com/audio-ads` everywhere.
- Blocks `adswizz.com` and `htlbid.com` only on SoundCloud, because podcast players elsewhere use them.
- Hides `.bannerAd`.

**Ad-blocker walls (AdWalls):** on a few listed sites, a page script answers the ad bidders with an empty 200 and sets up `googletag` and `adsbygoogle` stand-ins.

**→ Linux (S):**
- Copy the JS into `WebKit.UserScript` objects: the page world for the main script, a named world for the skipper.
- The ad_status exception must be in the same filter list as the doubleclick block.

## Hide Elements (Curtain, Hidden)

**What you see:** hidden elements are remembered per host (without `www.`) in `hidden.json`. Hovering a row in the list outlines the element; ⌘Z undoes.

**How it works:**
- The rules go in through `adoptedStyleSheets`, from a script at document start. A `<style>` element would be refused by a strict content security policy (#1270).
- Each rule is `:is(sel):not(#office-veiled)×3{display:none!important}`:
  - the triple `:not` beats the page's own `!important` rules;
  - `:is()` makes a bad selector match nothing instead of breaking the whole rule.
- A fingerprint check (MutationObserver) makes sure a positional selector still points at the same thing on a later visit.

**→ Linux (M):**
- `WebKit.UserStyleSheet` is already immune to content security policies, and is what Seek uses.
- Add the `:is(...)` wrapping and the fingerprint check.

## Privacy

**Global Privacy Control and click-ID stripping:**
- macOS uses a WebKit feature flag for each (`FilterLinkDecorationByDefaultEnabled` for click IDs). Both are on by default.
- **→ Linux:**
  - GPC: inject `navigator.globalPrivacyControl`. The `Sec-GPC` header would need a C web extension (M).
  - Click IDs: look for the same feature flag in `Settings.get_all_features()`, or strip the parameters in `decide-policy` (S).

**Session cookies** (cookies with no expiry) are lost at every relaunch in WebKit:
- Search saves them to `session-cookies-<key>.json`, readable by the user only and kept out of backups. A file older than 14 days is ignored.
- They are restored before the first load, skipping any cookie the jar already has (#1953, Google's SIDCC).
- **→ Linux (S/M):** libsoup's jar drops them too. `CookieManager.get_all_cookies` / `add_cookie`.

**Profiles:** one data store per profile. **→ Linux:** one `NetworkSession` per profile.

**Proxy:** HTTP CONNECT or SOCKS5, for pages and Search's own downloads, with local names going direct. **→ Linux (S):** `NetworkSession.set_proxy_settings`.

**Smart tab titles (TidyTitles):** use Apple's on-device model. **→ Linux:** impossible.

## Permissions

**Storage:**
- Kept as `capture.<origin>|<kind>`, where the origin is `scheme://host[:port]`.
- **A refusal wins any conflict.**
- **Kept until "Forget choices"**, never stored for private tabs, and always refused for an agent's tab.

**Rules:**
- Only **one question at a time**; a second page asking is refused, not queued.
- **The card ignores clicks for its first 0.5 s**, against clickjacking.
- A background tab's question waits until you switch to it.
- **`navigator.permissions.query` returns "prompt" even for allowed sites**, because "WebKit names no device before the page has one". Meet is the exception.

**Location:** front tab only, and only when the page's origin is the asking frame's. It can be allowed **once** (not kept) or always.

**Notifications:** need a non-private tab and the page's own origin. A pinned tab whose site may send notifications never sleeps.

**Screen sharing** is never remembered. **Pointer lock** is front tab only, right after real input, with a "Press Esc" pill.

**→ Linux (M):**
- The `permission-request` signal covers them all: user media, location, notifications, pointer lock, website data access.
- `query-permission-state` (2.40+) is the equivalent of `queryPermission`.
- `WebContext.initialize_notification_permissions` persists notification answers.
- Client certificates come through `authenticate`; HTTP sign-in too.

## Pop-ups, dialogs, network trouble

**Pop-ups (BlockedPopups, PopupGesture):**
- A window opens only after a recent real click or key.
- Refused windows are listed on the tab and can be opened by hand.
- "Always allow" is per registrable domain, same-site frames only, never stored for private tabs.
- Only http(s) addresses can be opened from that list.
- **→ Linux (S/M):** the `create` signal plus `NavigationAction.is_user_gesture()`.

**Dialogs:**
- Alerts, confirms, prompts and file pickers appear as sheets on the tab's own window. A background tab's dialog waits.
- Each is answered exactly once.
- **→ Linux (S):** the `script-dialog` signal.

**DNSRetry** (when a site's name can't be looked up):
- Retries after 1 s, 3 s and 8 s while the tab is visible, and again when the network changes.
- Never for POST requests, form submissions, names without a dot, or typed guesses you've never visited.
- **→ Linux (S):** `load-failed` plus `Gio.NetworkMonitor`.

**Captive portal:** off by default.
- **→ Linux (S):** `Gio.NetworkMonitor.get_connectivity() == PORTAL`, since NetworkManager already checks.

**Developer mode:** turns on by itself for localhost, 127/8, `[::1]`, `.localhost` and `.test`.
- **→ Linux (S):** `get_inspector().show()` and `reload_bypass_cache()`.

## Memory

**Sleep:**
- **Waits:** Later 2 h, Normal 30 min, Sooner 10 min. Low Power Mode caps it at 10 min.
- **The check** runs every `min(60, max(5, wait/4))` s.
- **Memory pressure:** a warning cuts the wait to 5 min; critical cuts it to 0.
- **Tabs sleep one at a time, oldest first, at most 3 s each.** "Every idle tab pictured together asked for most memory in the very moment there was least."
- **Sleeping a tab:** check for typed text, take a picture, save sessionStorage and the inner scroll position, then drop the view.
- **Tabs that never sleep:** see teardown 1.
- **→ Linux (M):** `Gio.MemoryMonitor` `low-memory-warning`, and `get_session_state().serialize()`.

**Trim:**
- When the app goes to the background, or 2 s after an extension's rules are built: if memory grew by more than **64 MB** since the last look, ask the allocator to give freed memory back.
- **PERF-NOTES:** on idle, macOS frees 0 bytes this way. It only helps after a big compile spike.
- **→ Linux (S, the best value for the effort):** `ctypes.CDLL("libc.so.6").malloc_trim(0)` after compiling filters and when the window loses focus, gated on growth measured from `/proc/self/smaps_rollup`. Unlike macOS, glibc really does give memory back.

**Tab memory (TabMemory, WebProcess):**
- Shows "183 MB" in place of the tab's title after the pointer rests on it for 1 s. Sleeping tabs are never woken to measure them.
- **→ Linux (M):** WebKitGTK has no public way to get a page's process id. Options:
  - scan `/proc` for `WebKitWebProcess` children of Seek;
  - a small C web extension that reports `getpid()`.

  Then read Pss.
- **Also:** WebKitGTK has `WebKit.MemoryPressureSettings` (a memory limit plus thresholds), which macOS doesn't expose. Use it.

**Stuck (a page process that won't let go):**
- 10 s after a view is dropped, if its process used **8 s of CPU or more in those 10 s**, Search checks three things, then kills it (`SIGKILL`):
  - the program is still WebKit's web content process;
  - no other view of Search uses that process;
  - its start time is unchanged.
- **→ Linux (S/M):** call `terminate_web_process()` before dropping a busy view, or do the same check with `/proc/<pid>/stat`.

**PERF-NOTES:**
- Quote the phys_footprint figure, not RSS.
- About 110 KB per extra lazy tab.
- **What helped:**
  - turning off AppKit's snapshot restoration (−16 MB);
  - not starting the GPU or network process at launch;
  - starting the network process on the first input instead, which hides about 110 ms.
- **The result:** 40.8 MB at rest, with one process.

## What to port first

1. **Drop cosmetic exceptions before converting, and never write a hide-everywhere-except rule.** S.
2. **`malloc_trim(0)` after compiling filters and when the window loses focus, gated on 64 MB of growth.** S.
3. **YouTube's page script, plus the ad_status exception in the same list.** S.
4. **Per-tab filter swap for paused sites, plus the 1 s first-load hold.** S.
5. **Sleep driven by `Gio.MemoryMonitor`**, with the full list of reasons a tab stays awake. M.
6. **`MemoryPressureSettings`, plus a check for page processes that won't let go.** S/M.
7. **A permission store** keyed by origin and kind, refusal wins, 0.5 s click guard, one card at a time, nothing kept for private tabs. M.
8. **Exceptions copied into every list, and a fingerprint so filters don't recompile at launch.** S.
9. **Session cookies kept across restarts.** S/M.
10. **Captive portals and retrying failed name lookups.** S.
